# AI × Backend — Phase II: hợp nhất mã nguồn có kiểm soát

> **Cập nhật (cùng merge):** quyết định owner — hai migration AI đã được đổi tên thành `0015_legal_rag_storage.sql` / `0016_legal_rag_lexical_search.sql` (SQL không đổi byte; `0017` dành cho Phase III). Các đoạn dưới đây nói về "trùng số 0004/0005 chưa giải" là trạng thái trước khi đổi tên. DB EXECUTION HISTORY UNVERIFIED.

Trạng thái: **merge đã giải xong xung đột nhưng CHƯA commit** (blocker: chiến lược migration chưa được owner chốt).
Ngày: 2026-11-04. Chỉ offline; không push, không live, không apply SQL, không bật cờ, không thêm route.

Quyết định kiến trúc: **backend thích nghi với AI core.** AI core ở nhánh `feature/ai-reasoning-improvements`
là nguồn chuẩn; thuật toán, prompt, Query Gate, RRF, ranking, validator và ngữ nghĩa báo cáo AI không bị thay đổi.

## 1. Kết quả merge Git
| Mục | Giá trị |
|---|---|
| Worktree / nhánh | `E:\project\safenest-ai-integration` / `feat/ai-legal-rag-integration` (không upstream) |
| Backend HEAD (cha 1) | `c09a8d947d759c35be8ef177175e0680e93e205b` |
| AI checkpoint (cha 2) | `522f913aa0ec59dac39df784aca38b5c68c8ff17` |
| Merge base | `4019ddb58aec9ca966135182399e4276639d4e71` |
| Lệnh | `git merge --no-commit --no-ff 522f913…` (không chọn `ours`/`theirs` cho cả cây) |
| Xung đột | 4 file nội dung (đã giải bằng tay) + `core/config.py` tự merge |
| Trạng thái | các file đã giải được stage; **merge chưa commit** (`MERGE_HEAD` còn) |
| Worktree khác, stash | không đổi (`stash@{0}` nguyên vẹn; worktree AI vẫn ở `522f913`) |

## 2. Giải xung đột
- **`backend/app/integrations/ai/gemini_ocr.py`** — giữ nguyên luồng `GeminiRuntime.request(...)` của AI (retry, backoff,
  timeout, ngân sách token, phân loại lỗi). Không khôi phục vòng retry cũ của backend. Wrapper provenance của backend
  (`operation(ComponentMetadata(stage="ocr", …), operation_id, provider_attempt, shared=True)`) được đặt **quanh đúng một lời
  gọi `self._generate(...)`** bên trong closure mà runtime gọi lại ở mỗi lần thử; số lần thử lấy từ `attempt_observer`.
  Không có vòng lặp thứ hai nên không tạo request lặp; ACK vẫn xảy ra trước khi gọi nhà cung cấp. So với bản AI: chỉ thêm
  import `uuid4`, import provenance và khối `with` (dòng gọi `_generate` chỉ thụt vào).
- **`backend/app/services/extractions.py`** — conflict chỉ ở import; giữ cả `contract_files` (AI) và `provenance` (backend).
  Không dòng nào của AI bị xóa; API OCR/extraction giữ nguyên.
- **`backend/.env.example`** — giữ cả hai khối, có chú thích tách *BKAI/trusted resolver (backend)* khỏi *Gemini Legal RAG (AI)*.
  Không đổi giá trị nào, không thêm credential, không bật cờ. `EMBEDDING_MODEL=bkai-…` (backend) và `GEMINI_EMBEDDING_*` (AI) cùng tồn tại:
  **owner cần chốt cấu hình embedding nào là chuẩn trước khi triển khai** (xem mục 7).
- **`backend/migrations/README.md`** — giữ nguyên văn bản hai nhánh, thêm mục **UNRESOLVED** về trùng số 0004/0005;
  không khẳng định migration đã áp dụng ngoài những gì README của nhánh AI vốn ghi (được ghi rõ là tài liệu của nhánh AI, chưa kiểm chứng).
- **`backend/app/core/config.py`** — tự merge; chỉ cộng thêm (+24 dòng AI so với backend, +0/−0 mất mát ở phía AI); parse được, không trùng định nghĩa.
- **`backend/scripts/phase3_live.py`** — bỏ một dòng trống cuối file (chỉ khoảng trắng) để `git diff --check` sạch.

## 3. Bằng chứng bảo toàn AI core
So sánh blob Git của cây merge với checkpoint `522f913`:
- 204 file AI đã đổi so với merge base: **199 giống hệt checkpoint**, 5 khác (đều là file backend cũng đổi: `.env.example`, `core/config.py`,
  `gemini_ocr.py`, `extractions.py`, `migrations/README.md`).
- File được bảo vệ — tất cả **IDENTICAL** (tiền tố blob sha1):

| File | blob |
|---|---|
| `services/mvp_contract_review.py` | `1dc673adca` |
| `services/legal_retrieval.py` | `3def3452ad` |
| `services/legal_lexical_query.py` | `a3b0f983c4` |
| `services/contract_legal_retrieval.py` | `eaf774f792` |
| `integrations/ai/gemini_legal_queries.py` | `6b5eca932a` |
| `integrations/ai/gemini_legal_reasoning.py` | `35ea7aa932` |
| `integrations/ai/runtime.py` | `ebe59a91dd` |
| `integrations/ai/gemini_embedding.py` | `78c43addb7` |
| `services/legal_reasoning_mvp.py` | `455d14ef9d` |
| `services/clause_screening.py` | `b0880fdb3b` |
| `services/screening_budget.py` | `bd09baa3f3` |
| `services/contract_risk_presentation.py` | `9b7c60573a` |
| `schemas/mvp_contract_review.py` | `a82f4ee23b` |
| `schemas/contract_risk_selection.py` | `3c60530c3e` |
| `schemas/contract_legal_queries.py` | `e5daebbc16` |
| `repositories/legal_vectors.py` | `2d3d7b5d95` |
| `docs/ai/AI_PIPELINE.md` | `3fcc75df73` |

(đường dẫn đầy đủ dưới `backend/app/`, trừ dòng cuối.) Ngoại lệ có chủ đích: OCR/extraction (mục 2).

## 4. Bằng chứng bảo toàn backend
- 208 file backend đã đổi so với merge base: **203 giống hệt backend head**; 5 khác là 5 file ở mục trên.
- Không file nào dưới `app/api`, `app/workers`, `app/repositories`, `app/main.py`, `core/review_config.py`, `integrations/ai/{adapter,extraction_adapter,factory,provenance}.py`,
  `services/{review_policy,review_quotes,review_reports,legal_resolver}.py`, `schemas/reviews.py`, `integrations/supabase/*` thay đổi so với backend head.
- Không route mới (không decorator route mới), review API vẫn mặc định tắt (`MVP_REVIEW_API_ENABLED`), không thêm migration runner,
  không đổi retry/timeout/quota, không nối AI vào worker, không adapter.

## 5. Migration — bản đồ (không đổi tên, không chạy SQL)
| Tên file hiện có | Đối tượng | Phụ thuộc | Va chạm | Đề xuất | Đã áp dụng |
|---|---|---|---|---|---|
| `0001`–`0003_contract_extractions` (hai nhánh giống hệt) | listing, upload, extractions | nền | không | giữ | 0001, 0002: theo README đã áp dụng trên dev; 0003: chưa — **UNKNOWN (chưa kiểm DB)** |
| AI `0004_legal_rag_storage.sql` | 7 bảng `legal_rag_*`, 8 hàm RPC, chỉ mục, extension `vector` | chỉ cần pgvector/schema `extensions`; không FK vào bảng ứng dụng | **trùng số** với backend `0004_account_listing_api`; **không trùng đối tượng** (0 trùng giữa 25 đối tượng AI và 151 backend) | **chưa quyết định** | README nhánh AI ghi đã áp dụng lên dev; RPC đã chạy thật → tồn tại; nhãn lịch sử áp dụng **UNKNOWN** |
| AI `0005_legal_rag_lexical_search.sql` | RPC lexical + exact lookup, chỉ mục full-text | cần 0004 AI | **trùng số** với backend `0005_contract_review_lifecycle` | **chưa quyết định** | RPC đã chạy thật; nhãn **UNKNOWN** |
| Backend `0004`–`0013` | tài khoản/listing, vòng đời review, xác minh, media, đọc có giới hạn, phục hồi upload, rào chắn thực thi… | tuần tự | không | giữ | README backend: prototype, chưa deploy cloud — **UNKNOWN** |
| Backend `0014_review_provenance` | `review_runs`, `review_component_calls`, `record_review_component_event`… | sau 0010 | không | giữ | **UNKNOWN** |
| `drafts/*` (vector BKAI, citation ledger, registry) | `legal_documents`/`legal_retrieval_*`, ledger | draft, không thuộc chuỗi | khác thiết kế với `legal_rag_*` | giữ draft | không áp dụng |

**Lý do không đổi tên 0004/0005 → 0015/0016 (dừng chờ owner):**
1. Backend đã ghi trong `MVP_FRONTEND_AI_HANDOFF.md`: va chạm này là **BLOCKED — TEAM SCHEMA APPROVAL**; Lead/DB owner phải chốt tên/checksum/lịch sử theo từng môi trường.
2. Các draft của backend tự ghi "not migration 0015/0016" → số 0015/0016 có thể là số kế tiếp của chính họ.
3. Không có migration loader/runner (DB owner áp dụng SQL thủ công) nên việc trùng số không làm hỏng chạy tự động, nhưng **cũng không có lịch sử/checksum đáng tin trong repo** để chứng minh đổi tên an toàn trên dev đã áp dụng dưới tên cũ.
4. Hai migration AI không idempotent: đổi tên rồi chạy lại trên dev sẽ lỗi hoặc gây trùng.
5. Một test AI đọc đường dẫn cũ (`legal_parser/test_legal_ingestion.py` → `migrations/0004_legal_rag_storage.sql`) và có `migrations/tests/0004_legal_rag_*.sql`; đổi tên cần sửa chúng.
Cần: kiểm tra chỉ-đọc lịch sử áp dụng trên dev bởi DB owner, rồi quyết định số/tên.

## 6. Kết quả kiểm thử (offline; Python 3.12.10, venv của worktree AI, `PYTHON_DOTENV_DISABLED=1`)
| Kiểm tra | Kết quả |
|---|---|
| `compileall` (app, scripts) | OK |
| Ruff | All checks passed |
| `pip check` | No broken requirements |
| `git diff --cached --check` | sạch |
| Thu thập test | 2655 test, không lỗi import |
| Toàn bộ (cây merge) | **145 failed, 2490 passed, 20 skipped** |
| Chỉ `app/tests/ai` | 4 failed, 1451 passed, 20 skipped |
| Ngoài `app/tests/ai` | 141 failed, 1039 passed |
| Baseline nhánh backend `c09a8d9` đứng riêng (cùng môi trường, trích ra thư mục tạm) | **144 failed, 1023 passed** |

Phân loại 145 lỗi:
- **144 lỗi đã có sẵn ở backend head trong môi trường này** (cùng test id; môi trường Windows: ví dụ `Workspace root ACL must allow only the service identity, SYSTEM and administrators`; các test upload trả HTTP 500 cùng nhóm file, nguyên nhân từng test chưa truy riêng). Không do merge.
  - Trong đó thuộc các file: `test_contract_upload` (32), `test_contract_worker` (23), `test_journal_workspaces` (21), `test_review_provenance` (9), `test_legal_resolver_worker` (8), `test_workspace_security` (8), `test_listing_media` (8), `test_ai_workspaces` (7), `test_review_trust_worker` (7), `test_verifications` (6), `test_rate_limit` (5), `test_child_authority` (4), còn lại ≤ 2 mỗi file.
- **3 lỗi AI legacy đã biết trước merge** (`test_legal_reasoning_risk_heldout.py`, 3 tham số) — không sửa.
- **1 lỗi mới do môi trường checkout, không do nội dung:** `test_legacy_evidence_integrity::test_legacy_heldout_evidence_file_is_unchanged`. Test ghim SHA-256 của `test_legal_reasoning_risk_heldout.py`; worktree mới có `core.autocrlf=true` nên file bị chuyển CRLF (97 dòng) và băm khác. Sau khi đổi CRLF→LF băm **khớp** `d0c6f5b412a2…`; worktree AI (LF) thì khớp. Không sửa test; cần `.gitattributes`/`autocrlf=input` cho worktree này (chờ owner).
- **3 test backend lỗi ở backend head nhưng qua ở cây merge** (`test_exported_ai_schema`, `test_local_api_examples`, `test_mvp_openapi`): nguyên nhân chưa truy (có thể phụ thuộc thư viện). Không dùng làm bằng chứng.
- **Không chạy được:** smoke SQL (cần Postgres local dùng-một-lần), mọi bài cần Gemini/Supabase. Không có credential được dùng.

## 7. Kiểm tra bảo mật
- Quét các dòng thêm vào (so với backend head): không khóa Gemini/Supabase, JWT, khóa riêng, mật khẩu; không `.env`, sqlite, `.venv`, `.claude`, PDF hay artifact.
- Không route mới; không bật review API; không đổi dự án Supabase; không thêm migration runner.
- Tham chiếu `service_role` thêm vào chỉ nằm trong script runner AI và test giả (`fake-service-key`); **không** nằm trong worker hay child. Không đưa service-role key vào child.

## 8. Blocker còn lại cho Real AI Adapter
1. **Migration**: chiến lược 0004/0005 (mục 5) và lịch sử áp dụng thật.
2. **Child cách ly** (`ai_child_entrypoint`): môi trường rỗng, `PYTHON_DOTENV_DISABLED=1`; cấu hình provider và cờ lexical phải truyền tường minh qua settings của adapter.
3. **Quyền DB của child**: retrieval cần đọc Supabase; không được đưa service-role key vào child. Cần vai trò chỉ-đọc hoặc proxy retrieval ở parent.
4. **Provenance embedding**: `ComponentMetadata(stage="embedding")` đòi revision/segmenter kiểu BKAI; AI dùng Gemini Embedding 2 không revision → backend phải nới schema và SQL 0014.
5. **Cấu hình embedding** (`EMBEDDING_MODEL` BKAI vs `GEMINI_EMBEDDING_*`): owner chốt.
6. **Bridge báo cáo**: severity, tóm tắt, rủi ro tổng, quy tắc >30 finding, bảng category, quote kèm tiêu đề — các quyết định owner của preflight.
7. **Deadline**: `ai_timeout_seconds=60` mặc định so với 23–64 s đo được của RAG chưa tính OCR.
8. **Line endings**: thêm `.gitattributes` hoặc `autocrlf=input` để test băm không lỗi.

## 9. Trình tự Phase III đề xuất
1. Owner: chốt migration (kiểm lịch sử dev chỉ-đọc → tên/số), cấu hình embedding, line endings; sau đó commit merge cục bộ.
2. Nới provenance cho embedding (backend, kèm test 0014/`ComponentMetadata`).
3. Thêm `RealLegalRagAIAdapter` bao `ExtractionReviewAdapter` hiện có; settings tường minh, dựng lười trong child; hook `operation()` quanh lời gọi AI qua `on_request`/event sink.
4. Viết bridge báo cáo độc lập (không severity suy diễn) và test từng trường; chạy thử bằng validator thật của backend.
5. Test offline worker/API với provider giả; cờ review API vẫn tắt mặc định.
6. E2E live với PDF synthetic có ngân sách và điều kiện dừng (cần phê duyệt riêng).
