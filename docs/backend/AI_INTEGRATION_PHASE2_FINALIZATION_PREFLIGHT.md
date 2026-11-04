# AI × Backend — Phase II Finalization Preflight

> **Cập nhật (cùng merge):** quyết định owner — hai migration AI đã được đổi tên thành `0015_legal_rag_storage.sql` / `0016_legal_rag_lexical_search.sql` (SQL không đổi byte; `0017` dành cho Phase III). Các đoạn dưới đây nói về "trùng số 0004/0005 chưa giải" là trạng thái trước khi đổi tên. DB EXECUTION HISTORY UNVERIFIED.

Ngày: 2026-11-04. Chỉ đọc + tài liệu. Merge vẫn ở trạng thái `MERGE_HEAD=522f913` (chưa commit/push/apply).
Quyết định owner: **Gemini `gemini-embedding-2`, 768 chiều là embedding của Legal RAG**; backend thích nghi. Tất cả bên dưới là **đề xuất**, chưa triển khai.

## 1. Hiện trạng ràng buộc BKAI trong provenance (bằng chứng)
| Vị trí | Ràng buộc | Tác động với Gemini |
|---|---|---|
| `provenance.py` `ComponentMetadata` (dòng 57–69) | `stage="embedding"` bắt buộc đủ `requested_revision`, `preprocessing_version`, `segmenter_id`, `segmenter_version`, `dimension` | Gemini không có revision/segmenter ⇒ **không tạo được** receipt embedding |
| `provenance.py` dòng 48 | `embedding_revision` phải là 40 hex | Gemini không báo revision |
| `0014` dòng 248–253 | stage embedding: `requested_model` **bằng đúng** chuỗi BKAI, revision 40 hex, segmenter bắt buộc | Từ chối mọi embedding Gemini (`Incomplete embedding identity`) |
| `0014` dòng 254–259 | `embedding_model` (stage retrieval) phải là BKAI + revision + segmenter | Tương tự cho receipt retrieval có danh tính index |
| `0014` dòng 234–235 | danh sách khóa metadata cố định, khóa lạ ⇒ `Unexpected component field` | Không có chỗ cho `namespace_id`, `pipeline_identity`, `revision_status` của index |
| `0014` dòng 242 | `dimension ∈ {null, 768}` | **Tương thích** Gemini (768) |
| `0014` dòng 237–240 | giá trị chuỗi khớp `^[A-Za-z0-9][A-Za-z0-9._/+-]*$`, ≤200 | `gemini-embedding-2`, hex 64 của namespace_id đều hợp lệ |
| `review_reports.py:63` | retrieval của **resolver backend** dùng `ComponentMetadata(stage="retrieval", provider="backend", …)` không có danh tính embedding | Không bị ảnh hưởng; **phải giữ hợp lệ** |
| `legal_registry.py`/`legal_resolution.py` | `embedding_model: Literal["bkai-…"]` | Thuộc Trusted Resolver, **không đụng** |

Ngoài `provenance.py` và 0014, mọi tham chiếu BKAI nằm trong resolver/corpus prototype (`legal_corpus*.py`, `legal_embedding_segments.py`, `legal_registry.py`, schemas resolution/registry/chunker, drafts SQL, docs, test) — **không gọi từ pipeline AI**.

## 2. Thiết kế metadata cho Gemini (đề xuất)
Nguyên tắc: không bịa revision/segmenter; thiếu thì khai báo thiếu một cách tường minh.

Trường dùng cho receipt `stage="embedding"` và danh tính index trong `stage="retrieval"`:
- `provider="gemini"`, `requested_model="gemini-embedding-2"` (lấy từ settings, không hard-code), `dimension=768`
- `embedding_namespace_id` = `namespace_id` 64 hex của `legal_rag_namespaces` (định danh duy nhất corpus+model+chiều+chính sách đầu vào)
- `embedding_pipeline` = định danh pipeline AI, ví dụ `legal-rag-hybrid-rrf-v1` (giá trị thật lấy từ code AI/`storage_version`, không đặt mới)
- `input_policy_version` (có sẵn ở `gemini_embedding.py`) thay cho `preprocessing_version` khi không có tách từ
- `corpus_version` (đã tồn tại; vẫn bị ép bằng `review_runs.corpus_version`)
- `revision_status ∈ {reported, not_reported, not_applicable}` đã có ở event; với Gemini = `not_reported` (hoặc `not_applicable`), **`reported_revision` để trống**
- Không dùng `segmenter_*`, `requested_revision`, `embedding_revision` cho Gemini (để NULL; không điền giá trị giả)

Quy tắc xác thực mới (phân nhánh theo `provider`, giữ nhánh BKAI nguyên vẹn):
- `provider="gemini"` + embedding: bắt buộc `requested_model`, `dimension=768`, `embedding_namespace_id`, `corpus_version`, `input_policy_version`; **cấm** `segmenter_*`/`*_revision` (tránh bịa)
- `provider≠gemini` hoặc đường BKAI (resolver/draft): giữ quy tắc hiện tại
- `requested_model` của Gemini không hard-code trong SQL; SQL chỉ kiểm định dạng + `dimension=768`. Danh sách model hợp lệ do app kiểm (tránh phải đổi SQL khi đổi model).

## 3. Thay đổi backend đề xuất (Phase III, chưa làm)
**A. `provenance.py`** (thêm, không bỏ):
1. Thêm `embedding_namespace_id`, `input_policy_version`, `embedding_pipeline` (Identifier | None).
2. Validator embedding: rẽ nhánh theo `provider` — nhánh Gemini như mục 2, nhánh còn lại giữ nguyên danh sách bắt buộc hiện tại.
3. Test: BKAI cũ vẫn lỗi khi thiếu segmenter; Gemini hợp lệ không segmenter; Gemini có `segmenter_id` bị từ chối; credential-shaped vẫn bị từ chối.

**B. SQL** — migration **mới**, không sửa 0014 đã có:
- Tạo lại hàm `record_review_component_event` (CREATE OR REPLACE) với: khóa metadata mở rộng 3 trường; hai khối kiểm embedding/retrieval rẽ nhánh theo `provider`. Giữ nguyên mọi kiểm tra còn lại (lease, execution fencing, ACK, 8 KB, chống credential).
- Số/tên: **chưa cấp** (xem mục 5). Phải kiểm tra lại quyền `GRANT/REVOKE` của hàm sau khi thay thế (CREATE OR REPLACE giữ ACL, nhưng cần xác nhận bằng smoke).
- Tùy chọn nhỏ: nếu 0014 chưa từng áp dụng ở bất kỳ môi trường nào (README backend ghi prototype, UNKNOWN trên DB thật), DB owner có thể chọn **sửa trực tiếp 0014** thay vì thêm migration — chỉ khi xác nhận chưa môi trường nào dùng.

**C. Cấu hình** (không xóa ngay): đặt chú thích `EMBEDDING_MODEL=bkai-…` trong `.env.example` là "Trusted Resolver prototype — không dùng bởi Legal RAG". Chỉ xóa khi chứng minh không còn dependent: hiện còn dùng bởi `legal_corpus*`, `legal_embedding_segments`, `legal_registry`, schema resolution/registry và ≥ 6 file test. **Kết luận: chưa xóa gì.** Danh mục phụ thuộc ở mục 1.

**D. Không đổi:** AI core, Gemini embedding, namespace, `legal_rag_*`, resolver prototype, drafts SQL, tài liệu backend.

## 4. Audit migration 0004/0005 (AI)
Kết quả quét tĩnh (chỉ đọc file, không chạy SQL):
| Mục | 0004 `legal_rag_storage` | 0005 `legal_rag_lexical_search` |
|---|---|---|
| Quy mô | 400 dòng, LF, không BOM | 78 dòng, LF, không BOM |
| Giao dịch | có BEGIN/COMMIT | có BEGIN/COMMIT |
| Hủy dữ liệu (DROP/TRUNCATE/DELETE) | **không** | **không** |
| Tạo đối tượng | 7 bảng `legal_rag_*`, 8 hàm (SECURITY INVOKER), 5 chỉ mục | 2 hàm, 3 chỉ mục |
| Extension/schema | `CREATE SCHEMA IF NOT EXISTS extensions`; `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions`; kiểm `extversion` | không |
| Idempotent? | **Không**: `CREATE TABLE`/`CREATE FUNCTION`/`CREATE INDEX` trần ⇒ chạy lại sẽ lỗi (an toàn: lỗi chứ không ghi đè) | Không (cùng lý do) |
| RLS/quyền | bật RLS, REVOKE + GRANT (2+2 dòng), NOTIFY pgrst | REVOKE + GRANT, NOTIFY pgrst |
| FK vào bảng ứng dụng | **không** (chỉ trong `legal_rag_*`) | không |
| Va chạm đối tượng với backend | 0/25 (đã đo ở Phase II) | — |

Đánh giá rủi ro đổi tên (0004→00xx, 0005→00yy):
- Nội dung SQL **không** chứa số thứ tự hay tham chiếu tên file ⇒ đổi tên thuần tên file không đổi hành vi.
- Tham chiếu ngoài SQL cần cập nhật nếu đổi: `app/tests/ai/legal_parser/test_legal_ingestion.py:804`, `migrations/tests/0004_legal_rag_{preflight,smoke}.sql` (tên), `migrations/README.md`, docs AI/backend nhắc tên cũ.
- **Không có runner/loader**, nên trùng số không làm hỏng chạy tự động; rủi ro thật là *ghi nhận lịch sử* ở DB: nếu dev đã áp dụng dưới nhãn `0004_legal_rag_storage`, đổi nhãn tạo lệch với bảng lịch sử (nếu có) — **UNKNOWN** vì chưa tra DB (không được phép).
- Số 0015/0016: backend có thể đã dành; đồng thời đề xuất mục 3B cũng cần một số. Cần DB owner cấp **một dải số** cho cả ba file (2 AI + 1 provenance).

**Đề xuất an toàn:** KHÔNG đổi tên bây giờ. Sau khi DB owner xác nhận (xem mục 6): (1) nếu dev chưa có lịch sử ghi nhãn — đổi tên theo dải được cấp, cập nhật 4 chỗ trên, chạy lại test path; (2) nếu dev đã ghi nhãn cũ — giữ **nội dung** nguyên, ghi ánh xạ nhãn cũ→mới trong README, không chạy lại. Trong cả hai trường hợp không apply từ checkout này.

## 5. Line endings
- Index: 488 file `i/lf`, 0 file CRLF. Working tree: 488 file `w/crlf` — do `core.autocrlf=true` cấp **system** (Git for Windows), không phải do repo.
- Không có `.gitattributes`.
- Ảnh hưởng đã đo: chỉ 1 test (`test_legacy_heldout_evidence_file_is_unchanged`) vì ghim SHA-256 theo byte thô; thêm `test_legal_markdown_parser` so `source_sha256` với corpus markdown (đạt trong lần chạy, nhưng cùng rủi ro nếu file nguồn đổi).
- Ngoài ra `APPROVED_MANIFEST_SHA256` (`phase3_live.py`, `run_ai_engine_live_mvp.py`) và các script băm file là mối nguy tương tự; SQL migration băm theo checksum cũng nên là LF.

Đề xuất (chọn một; cần owner):
1. **Khuyến nghị:** thêm `.gitattributes` tối thiểu, chỉ cho file bị ghim: `backend/app/tests/ai/test_legal_reasoning_risk_heldout.py text eol=lf`, `backend/migrations/**/*.sql text eol=lf`, `docs/ai/**/*.jsonl text eol=lf`, fixtures corpus `*.md text eol=lf`. Index đã là LF nên **không làm đổi nội dung đã commit**; chỉ chuẩn hóa checkout.
2. Hoặc cấu hình cục bộ `git config --local core.autocrlf input` cho worktree tích hợp (không vào repo; mỗi máy tự đặt).
3. Không dùng `* text=auto eol=lf` toàn cục trong merge này (có thể kéo theo renormalize ngoài phạm vi).

## 6. Quyết định cần DB owner / lead
1. Cấp dải số migration cho: `legal_rag_storage`, `legal_rag_lexical_search`, và thay đổi provenance (3 file), hoặc xác nhận giữ 0004/0005 cho AI và đánh số lại backend.
2. Tra **chỉ-đọc** bảng lịch sử/`pg_proc`/`pg_tables` trên dev: 0004/0005 AI đã áp dụng dưới nhãn nào? 0014 backend đã áp dụng ở đâu chưa?
3. 0014 chưa từng áp dụng ⇒ sửa trực tiếp hay thêm migration mới (mục 3B)?
4. Chốt tên trường danh tính Gemini (`embedding_namespace_id`, `input_policy_version`, `embedding_pipeline`) và giá trị `revision_status` cho Gemini (`not_reported` vs `not_applicable`).
5. Chấp thuận rẽ nhánh validator theo `provider` thay vì hard-code model trong SQL.
6. Chính sách xóa cấu hình BKAI: giữ cho tới khi Trusted Resolver được owner khai tử.
7. Line endings: phương án mục 5.

## 7. Chưa kiểm chứng / giới hạn
- Chưa tra DB nào; mọi "đã áp dụng" là theo README, không phải bằng chứng.
- Chưa viết hay chạy SQL mới; hành vi `CREATE OR REPLACE` và ACL của hàm là suy luận, cần smoke trên Postgres dùng-một-lần.
- Tên trường metadata là đề xuất; chưa duyệt.
- Chưa xác minh có caller nào của `EMBEDDING_MODEL` ngoài kết quả grep tĩnh ở mục 1.
