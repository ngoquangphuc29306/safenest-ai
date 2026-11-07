# AI × Backend — Phase III-A: BKAI retirement audit & Gemini provenance (Python only)

Ngày: 2026-11-04. Nền: merge checkpoint `9908543e04862c5d1d1d2f89abae5d12da4a8efe` (HEAD xác minh trước khi sửa). Chưa commit/push.
Không SQL, không `0017`, không Supabase/Gemini, không sửa AI core, không bật flag, không nối Real AI Adapter.
**Real AI worker CHƯA sẵn sàng**: SQL `0014` vẫn từ chối danh tính Gemini (xem D).

## A. Kiểm toán phụ thuộc BKAI
Phương pháp: `git grep` toàn `app`, `scripts`, `.env.example` + đồ thị import (không chạy runtime). Tham chiếu BKAI thực tế chỉ ở 9 tệp; còn lại là `model_revision`/`segmenter`/`preprocessing` — **danh tính pipeline của registry**, không phải chỉ riêng BKAI.

| File | Symbol | Caller (non-test) | Dependency | Phân loại | Khuyến nghị | Rủi ro nếu xóa |
|---|---|---|---|---|---|---|
| `.env.example:85` | `EMBEDDING_MODEL=bkai-…` | **không có caller** (grep: không đọc ở `app`/`scripts`; chỉ tài liệu nhắc) | không | REMOVE_CANDIDATE | Có thể xóa dòng sau khi owner duyệt; chưa xóa ở lượt này | Thấp (cấu hình mồ côi); script/hướng dẫn ngoài repo không kiểm chứng được |
| `services/legal_embedding_segments.py` (`BKAI_MODEL_ID`, `BKAI_MODEL_REVISION`, `BKAI_MAX_INPUT_TOKENS`, tách đoạn) | planner đoạn nhúng BKAI | `legal_corpus_pipeline.py`; `scripts/legal_chunk_quality_report.py` | test: `test_legal_corpus_pipeline`, `test_legal_chunker` | REMOVE_CANDIDATE (sau khi thay) | Giữ. Chỉ xóa cùng `legal_corpus_pipeline.py` + script + test khi owner khai tử pipeline BKAI | Mất công cụ chất lượng chunk BKAI; test AI/legal_parser hỏng |
| `services/legal_corpus_pipeline.py` | pipeline xuất/ingest BKAI offline | không có importer non-test | `test_legal_corpus_pipeline` | REMOVE_CANDIDATE | Giữ, đánh dấu ứng viên | Mất pipeline offline BKAI, không ảnh hưởng runtime review |
| `scripts/legal_chunk_quality_report.py` | import `BKAI_*` | CLI | `legal_embedding_segments` | REMOVE_CANDIDATE | Giữ | Mất báo cáo chất lượng |
| `schemas/legal_chunker.py:97` | `target_model_id` mặc định BKAI | `legal_embedding_segments.py:300`; schema dùng bởi AI parser/ingestion (`legal_ingestion`, `mvp_contract_review`, `legal_retrieval`) | **AI core import module này** | KEEP_COMPATIBILITY | **Không đụng** (AI core) | Gãy schema AI |
| `repositories/legal_corpus.py` (`MODEL`, `PIPELINE`, truy vấn `legal_retrieval_embeddings`) | repository của Trusted Resolver | `services/legal_registry.py`, `legal_resolver.py`, `review_citations.py` | `review_reports` → resolver (đường worker) | **KEEP_SECURITY** | Giữ | Mất xác minh citation tin cậy |
| `schemas/legal_resolution.py:49`, `schemas/legal_registry.py:36` | `embedding_model: Literal[BKAI]`, `model_revision`, `segmenter_*` | `citation_evidence`, `review_bridge`, `legal_registry`, `legal_resolver`, `review_reports` | hợp đồng dữ liệu của registry đã duyệt | **KEEP_SECURITY / DEFER_OWNER_DECISION** | Giữ. Đổi sang Gemini cần đổi mô hình dữ liệu + chính sách xác minh pháp lý — thuộc owner | Phá hợp đồng citation/schema của nhóm |
| `services/review_citations.py:73` | ràng buộc ledger theo `corpus_version, model_revision, preprocessing_version, segmenter_*` | `citation_ledger`, `legal_registry` | bằng chứng nguồn của citation | KEEP_SECURITY | Giữ | Mất chống giả mạo nguồn trích dẫn |
| `services/legal_resolver.py`, `legal_registry.py` | tra cứu từ khóa → citation đã duyệt | `review_reports.py`, scripts local | worker | KEEP_SECURITY | Giữ; **Resolver ≠ BKAI embedding**: logic xác minh độc lập với việc BKAI có chạy hay không | — |
| `integrations/ai/provenance.py` (nhánh `embedding` legacy) | yêu cầu revision/segmenter | `repositories/legal_corpus.py:72,117` (provider BKAI/`retrieval`) | SQL `0014` | KEEP_COMPATIBILITY | Giữ nhánh legacy; đánh dấu compatibility-only (bên dưới) | Resolver ngừng ghi provenance |
| `migrations/0014_review_provenance.sql` | hard-code BKAI | worker | — | DEFER_OWNER_DECISION | **Không sửa lượt này** (0017 tương lai) | — |
| `migrations/drafts/*` (vector corpus, ledger, registry) | schema BKAI/ledger | không tải tự động | docs | DEFER_OWNER_DECISION | Giữ | Mất thiết kế đã duyệt |
| `services/legal_corpus_activation.py`, `legal_embedding_input.py`, `legal_ingestion.py` | ingestion Gemini | AI core | — | (AI core) | Không đụng | — |
| `config.py` `GeminiEmbeddingSettings` | `model`, `output_dimensionality`, `input_policy_version` | AI core | — | REFACTOR_FOR_GEMINI (nguồn giá trị) | Dùng làm nguồn cho provenance | — |

Kết luận audit: **không xóa gì**. Hard-stop liên quan: `legal_resolver`/`review_citations`/schemas đang giữ vai trò xác minh citation tin cậy và dùng danh tính BKAI như nhãn dữ liệu registry; chưa có replacement ⇒ giữ nguyên. Chỉ `EMBEDDING_MODEL` (không caller) là ứng viên xóa gần.

## B. Thay đổi provenance Gemini (Python-only)
Files: `backend/app/integrations/ai/provenance.py` (+22/−1), `backend/app/tests/test_gemini_provenance.py` (mới, 50 ca). Không đổi tệp nào khác.

Trường thêm vào `ComponentMetadata`:
- `input_policy_version: Identifier | None`
- `embedding_namespace_id: str(pattern ^[0-9a-f]{64}$) | None`

Validator (nhánh theo `provider`, không nới cho nhà cung cấp khác):
1. `provider != "gemini"` mà có `input_policy_version`/`embedding_namespace_id` ⇒ từ chối.
2. `provider == "gemini"` và (`stage=="embedding"` hoặc có `embedding_model`): bắt buộc `dimension`, `corpus_version`, `input_policy_version`, `embedding_namespace_id` và `requested_model` (embedding) hoặc `embedding_model` (retrieval); **cấm** `requested_revision`, `embedding_revision`, `preprocessing_version`, `segmenter_id`, `segmenter_version`.
3. Provider khác ở `stage=="embedding"`: nhánh legacy giữ nguyên chữ (yêu cầu revision, preprocessing, segmenter…).
4. `dimension` vẫn `Literal[768]`; kiểm tra credential-shaped, `extra="forbid"`, `Identifier` giữ nguyên.
`MetadataEvent` **không đổi**: Gemini finish có `reported_revision=None`, `revision_status="not_reported"` (suy ra sẵn khi có `requested_model`). Lifecycle start/finish/reuse và ACK không đổi.

Quyết định cần owner: Gemini bị **cấm** `requested_revision` (kể cả khi `GEMINI_EMBEDDING_MODEL_REVISION` được cấu hình). Lý do: không bịa/không ghi revision khi provider không báo; nhưng nếu owner muốn ghi revision *đã yêu cầu*, cần nới có kiểm soát.

### RED / GREEN / REGRESSION
- **RED** (trước khi sửa `provenance.py`): `6 failed, 42 passed`. 6 ca dương tính/lifecycle thất bại (`Extra inputs are not permitted` cho 2 trường mới). 42 ca từ chối "qua" vì field lạ bị `extra="forbid"` chặn — **lý do sai**, nên không coi là bằng chứng.
- **GREEN**: `50 passed`.
- **Mutation check** (vô hiệu hóa nhánh Gemini tạm thời rồi khôi phục): `11 failed, 39 passed` ⇒ các ca từ chối bắt đúng validator; sau khôi phục `50 passed`, file khớp bản tốt.
- Phủ 12 ca yêu cầu: hợp lệ; thiếu namespace; namespace sai (hoa, 63/65 ký tự, không hex, tiền tố, khoảng trắng, xuống dòng); thiếu input policy; dimension sai (512/1536/3072/0); segmenter/revision/preprocessing bị cấm; provider lạ không hưởng nhánh Gemini; credential-shaped; `MetadataEvent` không revision; retrieval của backend không có danh tính embedding; ACK bị từ chối ⇒ thân operation không chạy và không có `finish` giả; legacy BKAI vẫn hợp lệ.
- Test dùng namespace giả `"a"*64`, không dùng namespace môi trường.
- **Regression** (Python 3.12, offline): Ruff sạch; compile sạch; `pip check` sạch; `git diff --check` sạch. Toàn bộ: **144 failed, 2541 passed, 20 skipped** (trước 144/2491; +50 test mới). 144 lỗi = 141 lỗi môi trường backend có sẵn (gồm 9 trong `test_review_provenance`, ACL Windows/workspace) + 3 legacy AI; **không lỗi mới**. Không sửa 141 lỗi đó.

## C. Quyết định kiến trúc
- Legal RAG chỉ dùng Gemini `gemini-embedding-2`/768; không phát triển thêm pipeline BKAI.
- Ứng viên gỡ BKAI (chưa thực hiện): `EMBEDDING_MODEL`, `legal_embedding_segments.py`, `legal_corpus_pipeline.py`, `legal_chunk_quality_report.py` và test tương ứng — cần owner duyệt phạm vi, vì `legal_chunker` (AI) vẫn mang mặc định BKAI.
- Giữ (bảo mật): Trusted Legal Resolver, registry/ledger, `review_citations`, schemas resolution/registry. Source Checking của AI **không** thay thế bằng chứng hiệu lực văn bản.
- Legacy compatibility chưa quyết: nhánh `embedding` legacy trong `provenance.py` (đang được repository resolver phát `retrieval` + BKAI); schema registry Literal BKAI; SQL 0014.

## D. Sẵn sàng cho migration 0017 (chưa viết)
Hợp đồng Python ↔ SQL (khóa metadata trong event `start`):
| Trường Python | Khóa JSON | Quy tắc SQL (đề xuất) |
|---|---|---|
| `input_policy_version` | `input_policy_version` | thêm vào whitelist; khớp `Identifier`; chỉ khi `provider='gemini'` |
| `embedding_namespace_id` | `embedding_namespace_id` | thêm vào whitelist; `~ '^[0-9a-f]{64}$'` |
Quy tắc thay thế trong `record_review_component_event` (CREATE OR REPLACE, cùng chữ ký):
- `stage='embedding' AND provider='gemini'`: bắt buộc `dimension='768'`, `requested_model`, `corpus_version`, `input_policy_version`, `embedding_namespace_id`; cấm `requested_revision`, `preprocessing_version`, `segmenter_*`, `embedding_revision`.
- `embedding_model` không null ở `retrieval` và `provider='gemini'`: tương tự.
- nhánh BKAI (không phải gemini): giữ nguyên điều kiện của 0014; **cần thêm** `provider<>'gemini'` để hai nhánh không chồng.
- `input_policy_version`/`embedding_namespace_id` với provider khác gemini ⇒ từ chối (khớp Python).
Tương thích: giữ ACK, fencing, 8 KB, whitelist chặt (+2 khóa), chặn credential, `Wrong corpus`, `candidate_call_id` chỉ `backend_validation`; `provider` hiện là trường bắt buộc trong SQL (đã kiểm `m->>'provider' IS NULL`). Cần kiểm lại ACL của hàm sau khi thay.
Smoke SQL cần có: Gemini hợp lệ; thiếu từng trường; namespace sai; có segmenter/revision; provider khác nhận trường Gemini; BKAI legacy còn qua; retrieval resolver backend không có danh tính embedding còn qua; ACK/lease/fencing không đổi; smoke 0014 hiện có vẫn qua; ACL của hàm không đổi.

## E. Blocker còn lại
1. **Trước SQL 0017:** owner xác nhận cấm `requested_revision` cho Gemini; DB owner cấp tên/số `0017` và xác nhận 0014 đã áp dụng ở đâu (thêm migration hay sửa 0014); lịch sử thực thi DB (`DEVELOPMENT RAG`) vẫn UNVERIFIED.
2. **Trước Real AI Adapter:** `0017` + smoke; quyền DB của child (không service-role); truyền cấu hình tường minh vào child; bridge báo cáo (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề); `REVIEW_CORPUS_VERSION` ↔ namespace; adapter ghi provenance Gemini (`embedding` + `retrieval`) thật sự dùng `ComponentMetadata` mới.
3. **Trước live E2E:** môi trường chạy được test worker/child (141 lỗi ACL Windows); phê duyệt riêng cho Gemini/Supabase live với ngân sách; deadline 60 s so với 23–64 s của RAG (chưa tính OCR), lease 180 s.
4. **Trước production/legal:** rate limit dùng chung, retention dữ liệu phái sinh, xác minh hiệu lực văn bản (không thể dựa vào Source Checking AI), quyết định khai tử BKAI/Resolver, rà soát pháp lý báo cáo.

## F. Đề xuất Phase III-B (chưa làm)
Viết `0017_review_provenance_gemini_identity.sql` + smoke (theo D) trên Postgres dùng-một-lần cục bộ, sau khi DB owner xác nhận số và phạm vi; không apply lên DevelopmentRAG. Song song (độc lập) cho phép: phiên bản Python của adapter embedding/retrieval gọi `operation(ComponentMetadata(...))` với giá trị lấy từ `GeminiEmbeddingSettings` và `VectorNamespace`, test bằng provider giả.

## G. Giới hạn
- Audit dựa trên grep tĩnh + đồ thị import; không chạy runtime, không kiểm script ngoài repo cho `EMBEDDING_MODEL`.
- Python validator chưa được kiểm cùng SQL (0017 chưa tồn tại); metadata Gemini hợp lệ ở Python vẫn **bị SQL 0014 từ chối**.
- Chưa có caller thật tạo metadata Gemini; hiện chỉ test bằng giá trị giả.
