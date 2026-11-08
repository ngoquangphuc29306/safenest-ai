# AI × Backend — Phase III-B: SQL 0017 (Gemini provenance) & MVP resolver boundary

Ngày: 2026-11-04. Nền: `9908543e04862c5d1d1d2f89abae5d12da4a8efe` + thay đổi chưa commit của Phase III-A. Chưa commit/push.
Không truy cập DevelopmentRAG/Supabase, không apply SQL, không gọi Gemini, không sửa AI core/worker/API/resolver, không sửa 0014/0015/0016.

## 1. Files changed (tất cả chưa commit)
| File | Thay đổi |
|---|---|
| `backend/migrations/0017_review_provenance_gemini_identity.sql` | **mới** (157 dòng) |
| `backend/migrations/tests/0017_review_provenance_gemini_identity_smoke.sql` | **mới**, smoke SQL — **NOT EXECUTED** |
| `backend/app/integrations/ai/provenance.py` | Phase III-A (+22/−1) + siết parity theo stage (≈ +8) |
| `backend/app/tests/test_gemini_provenance.py` | mới, 54 ca |
| `backend/app/tests/test_gemini_provenance_sql_contract.py` | mới, 9 ca tĩnh (không chạy SQL) |
| `docs/backend/AI_INTEGRATION_PHASE3A_*.md`, `..._PHASE3B_*.md` | báo cáo |
Không đổi: 0014/0015/0016, worker, API, resolver, AI core (so băm blob với HEAD: giống hệt).
`git add -N` được dùng cho tệp mới (intent-to-add) để `git diff` nhìn thấy; chưa stage nội dung.

## 2. Thiết kế migration 0017
Chỉ `CREATE OR REPLACE FUNCTION public.record_review_component_event(p_job_id uuid,p_lease_token uuid,p_event jsonb) RETURNS boolean`, `SECURITY DEFINER SET search_path=''` — cùng chữ ký/thuộc tính với 0014. Không bảng/ràng buộc/trigger/dữ liệu. Thân hàm được **sinh từ chính văn bản 0014** (không viết lại tay); khác 0014 đúng 4 dòng gốc bị thay + khối thêm:
1. Whitelist khóa metadata + `input_policy_version`, `embedding_namespace_id` (đúng 2 khóa).
2. Kiểm định dạng: `embedding_namespace_id ~ '^[0-9a-f]{64}$'`; hai trường mới chỉ hợp lệ khi `provider='gemini'` và `stage IN ('embedding','retrieval')`.
3. Khối Gemini (`provider='gemini'` và (`stage='embedding'` hoặc có `embedding_model`)): bắt buộc `dimension=768`, `corpus_version`, `input_policy_version`, `embedding_namespace_id`, và `requested_model` (embedding) hoặc `embedding_model` (retrieval); **cấm** `requested_revision`, `embedding_revision`, `preprocessing_version`, `segmenter_id`, `segmenter_version`; embedding không được mang `embedding_model`; `embedding_model` chỉ ở stage `retrieval`.
4. Hai khối legacy BKAI của 0014 giờ chỉ áp cho `provider IS DISTINCT FROM 'gemini'`; nội dung điều kiện giữ nguyên chữ (vẫn hard-code BKAI + 40 hex).
5. Guard đầu file: yêu cầu đối tượng 0014 tồn tại; `lock_timeout`; transaction.
6. Cuối file tái khẳng định `REVOKE ALL … FROM PUBLIC,anon,authenticated,service_role; GRANT EXECUTE … TO service_role` (giống 0014) và `NOTIFY pgrst`.
Không hard-code namespace, model Gemini hay giá trị môi trường trong SQL.

Bảo toàn (nguyên văn từ 0014, kiểm bằng test tĩnh): trần 8192 byte; whitelist chặt; lọc credential (`eyJ|sk-|sb_secret_|sb_publishable_`) cho mọi định danh; `Wrong corpus` (23514); fencing (`review_execution_is_current`, lease token, `lease_expires_at`); idempotency start/finish (payload trùng ⇒ true, khác ⇒ 23514); `provider_attempt`/`UNIQUE(run_id,operation_id,provider_attempt)`; `candidate_call_id` chỉ cho `backend_validation`; xác nhận validation (`finish_review_job`) không đổi.

Backout: chạy lại văn bản hàm từ 0014 (ghi trong header). Rủi ro khi áp dụng: replace hàm trong khi worker đang chạy — nên áp khi worker dừng (header khuyến nghị; không cần khóa bảng).

## 3. Python ↔ SQL parity
| Quy tắc | Python (`provenance.py`) | SQL (0017) |
|---|---|---|
| 2 trường mới | `input_policy_version: Identifier`, `embedding_namespace_id: ^[0-9a-f]{64}$` | whitelist + regex 64 hex |
| Chỉ gemini + embedding/retrieval | có | có |
| Gemini embedding bắt buộc | model, dim=768, corpus, policy, namespace | tương tự |
| Cấm revision/segmenter/preprocessing | có (cả `requested_revision`) | có |
| `embedding_model` chỉ ở retrieval | có | có |
| Dimension | `Literal[768]` | `dimension ∈ {null,768}` + =768 cho Gemini |
| Credential | validator | regex mọi giá trị chuỗi |
| Whitelist khóa | `extra="forbid"` | mảng khóa — **test khẳng định bằng đúng `ComponentMetadata.model_fields`** |
Khác biệt có chủ ý: SQL không kiểm định dạng riêng cho `corpus_version` trừ khi bằng `review_runs.corpus_version`; Python không biết corpus của run (đây là việc của SQL).

## 4. Kết quả kiểm thử SQL
**NOT EXECUTED.** Máy này không có `psql`/`postgres`/`docker`/Python driver (đã kiểm). Không dùng Supabase. **Không tuyên bố smoke passed.**
Smoke viết sẵn (`tests/0017_…_smoke.sql`, chạy sau 0001–0014 + 0017 trên DB local dùng-một-lần, có guard `safenest.test_environment`/tên DB, ROLLBACK cuối + kiểm đọc-chỉ) phủ: (1) Gemini hợp lệ + idempotent start/finish + `not_reported`; (2) thiếu từng trường, namespace sai (hoa, 63/65, không hex, tiền tố), dimension 512/1536/3072, revision/segmenter/preprocessing/embedding_model/khóa lạ; (3) retrieval Gemini; (4) provider khác mang trường Gemini, stage `ocr`, provider lạ; (5) BKAI legacy còn hiệu lực; (6) retrieval backend không có danh tính embedding & OCR Gemini vẫn hợp lệ; (7) credential, wrong corpus, vượt 8 KB; (8) token sai, lease hết hạn (không lưu gì); (9) ACL; provider-attempt (trùng ⇒ 23505, lần 2 ⇒ hợp lệ).
Chưa kiểm chứng: cú pháp/hành vi của smoke (chưa chạy lần nào); khả năng trigger `review_jobs` chặn `UPDATE lease_expires_at` trong bước (8) — nếu có, sửa fixture, không sửa hàm.
Thay thế đã chạy: 9 test tĩnh `test_gemini_provenance_sql_contract.py` (chỉ đọc tệp: chữ ký, diff với 0014 đúng 4 dòng, whitelist = field Python, regex namespace, cấm revision, legacy chỉ non-Gemini, không DDL/dữ liệu ngoài hàm, REVOKE/GRANT, guard). Có mutation check (bỏ `embedding_namespace_id` khỏi whitelist ⇒ test fail, khôi phục ⇒ pass). Đây là bằng chứng **văn bản**, không phải hành vi DB.
ACK trước provider I/O: không kiểm được ở SQL; kiểm ở Python (`test_rejected_ack_stops_a_gemini_operation_before_provider_io`, `test_operation_derives_not_reported_…`).

## 5. ACL của hàm
Thiết kế: `CREATE OR REPLACE` giữ owner/ACL hiện có; 0017 vẫn REVOKE rồi GRANT `service_role` như 0014. Smoke (chưa chạy) kiểm: `prosecdef`, `proconfig=search_path=""`, owner bằng owner của `finish_review_job`, không grantee PUBLIC, `anon/authenticated` không EXECUTE, `service_role` có EXECUTE, tập ACL bằng ACL của `finish_review_job`. **Chưa xác minh trên DB thật.**

## 6. Đồ thị phụ thuộc resolver (đọc-chỉ, bằng chứng)
```
ContractWorker.__init__ (workers/contracts.py:48,59)
   resolve_references = resolve_references or self._no_references    # mặc định: trả []
        └─ truyền vào generate_validated_report → _assemble_report (services/review_reports.py:66)
              ├─ nếu finding có cited_law_keywords: operation(ComponentMetadata(stage="retrieval", provider="backend",
              │      pipeline_version="resolver-dispatch-v1", corpus_version)) → resolve_references(...)
              ├─ rỗng ⇒ finding.limitations += UNVERIFIED_BASIS; report.limitations += UNVERIFIED_BASIS
              ├─ verify_quote(...)          (review_quotes.py — chỉ import re/unicodedata/bisect + schemas.reviews)
              └─ validate_candidate_policy  (review_policy.py — độc lập)
review_reports.py import: schemas.legal_resolution.ResolutionResult, services.legal_resolver.UNVERIFIED_BASIS   # chỉ import
services.legal_resolver → repositories.legal_corpus (BKAI) ; legal_registry → review_citations → citation_ledger
```
Nơi tạo `ContractWorker` (4 script + test): **không script nào truyền `resolve_references`**; resolver thật chỉ được lắp trong test (`test_legal_resolver_worker`, `test_review_trust_worker`…) và `scripts/local_registry_b2.py`/`test_citation_fullstack.py`.

Trả lời 8 câu:
1. **Worker gọi resolver ở đâu?** Chỉ qua `resolve_references` trong `_assemble_report` (review_reports.py:66), sau khi LLM trả `cited_law_keywords`. Worker không import resolver trực tiếp.
2. **Bắt buộc hay tách được?** **Không bắt buộc; đã là dependency injection.** Mặc định `_no_references`. Phụ thuộc còn lại là *import-time*: `review_reports` import `UNVERIFIED_BASIS` (hằng chuỗi) từ `legal_resolver` và `ResolutionResult` từ `legal_resolution`, kéo module `legal_corpus` (BKAI) vào bộ nhớ nhưng **không chạy BKAI**.
3. **Chỉ phục vụ prototype BKAI:** `legal_resolver`, `legal_registry`, `repositories/legal_corpus.py`, `legal_registry` repo, `review_citations`/`citation_ledger` (đường ledger), schemas `legal_resolution`/`legal_registry`/`citation_evidence`/`review_bridge`, drafts SQL, `legal_embedding_segments`, `legal_corpus_pipeline`.
4. **Thực thi quote/source/authorization:** quote = `review_quotes.verify_quote` (độc lập); chính sách ngôn từ = `review_policy`; schema = `schemas/reviews` (StrictModel, giới hạn trường); ownership/lease/fencing/corpus = RPC SQL (0005–0014, `finish_review_job`, `record_review_component_event`); xác nhận validation = `ParentValidationReceipt` + digest. **Không cái nào nằm trong resolver.** Resolver chỉ cung cấp `legal_references` đã xác minh (UUID tài liệu, URL nguồn, corpus).
5. **Giữ kiểm chứng mà không dùng resolver:** dùng mặc định `_no_references`; mọi finding mang `UNVERIFIED_BASIS`; quote/policy/schema/SQL chạy như cũ.
6. **Hiển thị citation chưa xác minh:** hiện tại **không hiển thị citation nào**; chỉ có cờ giới hạn `UNVERIFIED_BASIS`. `LegalReference` bắt buộc `legal_document_id: UUID`, `source_url`, `corpus_version` — kết quả Gemini Legal RAG (document_id dạng text của `legal_rag_*`) **không điền được** mà không bịa. Mọi cách đưa citation AI vào báo cáo là thay đổi hợp đồng.
7. **Cần đổi report contract/policy không?** *Để chạy MVP resolver-free: không* (đường hiện tại đã hợp lệ). *Để hiển thị nguồn RAG cho người dùng: có* — cần quyết định owner (mục 7, phương án B). Không tự đổi.
8. **Test phụ thuộc resolver:** nếu bỏ resolver sẽ hỏng: `test_legal_resolver.py`, `test_legal_registry.py`, `test_legal_resolver_worker.py`, `test_citation_evidence.py`, `test_review_citation_bridge.py`; dùng `LegalReference`/resolver giả trong `test_review_trust_worker.py`, `test_worker_ack.py`, `test_contract_worker.py`, `test_review_models.py`. Phần lớn đang nằm trong 144 lỗi nền (ACL Windows) nên khó xác minh cục bộ. Không xóa lượt này.

## 7. Đề xuất kiến trúc MVP không resolver
- **A (không đổi contract, khuyến nghị cho MVP):** Real adapter trả `LLMCandidateReport` với `cited_law_keywords` rỗng hoặc bỏ qua; worker giữ `_no_references`; mọi finding có `UNVERIFIED_BASIS`. Dùng RAG chỉ để *suy luận*, không công bố nguồn như đã xác minh. Cần: bridge không tự sinh `legal_references`, không ghi "đã xác minh".
- **B (cần owner):** thêm trường riêng, ví dụ `retrieved_legal_context[]` với `verification_status="unverified_retrieval"`, chỉ chứa định danh nguồn do backend lấy từ RAG (không văn bản do LLM viết), kèm cập nhật API contract, OpenAPI/schema export, frontend. Không chế `LegalReference`.
- **C (sau MVP):** khôi phục resolver tin cậy trên Gemini namespace với mô hình dữ liệu/chính sách xác minh hiệu lực pháp lý mới (thuộc owner pháp lý).
- Việc nhỏ không thay đổi hành vi (Phase sau, có test): chuyển hằng `UNVERIFIED_BASIS` và kiểu `ResolutionResult` ra module trung lập để `review_reports` không import `legal_resolver`.

## 8. Bất biến bảo mật
Giữ nguyên: ACK cha trước I/O; child isolation; lease/execution fencing; ownership; rate limit; retry/budget; toàn vẹn sự kiện; verify quote; schema báo cáo; credential filtering (Python và SQL); idempotency; corpus identity; không service-role trong child; không bật flag review; không đổi worker/API. Siết thêm: Gemini không thể khai revision/segmenter/preprocessing; trường danh tính chỉ cho provider `gemini`.

## 9. Kết quả regression
Python 3.12 offline: Ruff sạch; compile sạch; `pip check` sạch; `git diff --check` sạch. Toàn bộ: **144 failed, 2554 passed, 20 skipped** (trước Phase III-B: 144/2541; +13 test). 144 = 141 lỗi môi trường backend có sẵn (ACL Windows, gồm 9 trong `test_review_provenance`) + 3 legacy AI; **không lỗi mới**. Quét secrets: 2 trùng khớp là chuỗi giả `eyJfake`/`sk-fake`/`sb_secret_fake` trong test credential. SQL: **NOT EXECUTED**.

## 10. Blocker còn lại
1. **Trước khi áp dụng 0017:** chạy smoke trên Postgres local dùng-một-lần (cần cài PostgreSQL hoặc Docker); DB owner xác nhận 0014 đã áp dụng ở đâu, lịch sử thực thi DevelopmentRAG (UNVERIFIED), và duyệt số `0017`; thêm 0017 vào danh sách tường minh của `local_mvp_stack.py` (chưa làm).
2. **Trước Real AI Adapter:** quyết định A/B ở mục 7; adapter phát `operation(ComponentMetadata(stage="embedding"/"retrieval", provider="gemini", …))` bằng giá trị từ `GeminiEmbeddingSettings`/`VectorNamespace`; quyền DB child (không service-role); truyền config tường minh vào child; bridge báo cáo (severity, tóm tắt, rủi ro tổng, >30 finding, category, quote kèm tiêu đề); `REVIEW_CORPUS_VERSION` ↔ namespace.
3. **Trước live E2E:** môi trường chạy được test worker/child (141 lỗi ACL Windows); phê duyệt riêng cho Gemini/Supabase live; deadline 60 s so với RAG 23–64 s (chưa tính OCR), lease 180 s.
4. **Trước production/legal:** xác minh hiệu lực văn bản; rate limit dùng chung; retention dữ liệu phái sinh; khai tử BKAI/Resolver; rà soát pháp lý.
