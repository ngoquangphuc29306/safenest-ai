# SafeNest-AI — Audit Backend & AI trước tích hợp Frontend

Ngày 2026-11-07 · nhánh `feat/ai-legal-rag-integration` · HEAD `680d6d83565617fbef99fee485996ce2c0662af1` · audit chỉ đọc
(không sửa code, migration, test; không Gemini, không Cloud). Working tree lúc audit: chỉ `.mcp.json`, `graphify-out/`
(chưa theo dõi, không thuộc dự án) và `backend/app/tests/ai/test_legal_reasoning_risk_heldout.py` (` M`, nội dung trùng
HEAD — chỉ khác stat/CRLF).

Quy ước bằng chứng: **CODE** = có mã · **UNIT** = test cô lập (fake/mock) · **LOCAL** = chạy trên hạ tầng thật dùng một lần
(Supabase local: Auth/PostgREST/Storage/Postgres + worker process) · **REAL_AI** = đã gọi Gemini thật · **PROD** = Cloud/
production. Không mục nào trong báo cáo này đạt PROD.

## 1. Tóm tắt điều hành

| Hạng mục | Kết luận |
|---|---|
| Backend | **Gần hoàn chỉnh cho MVP, VERIFIED_LOCAL** cho upload → review → worker → GET/list → xóa. API review/lifecycle vẫn mang nhãn *prototype* và sau cờ `MVP_REVIEW_API_ENABLED`. |
| AI pipeline | **Hoạt động kỹ thuật, chất lượng chưa được đo.** REAL_AI chỉ có 2 lần chạy thành công (Case A3, Case B; ảnh 1 trang, synthetic, schema **v1.0**). v1.1 (Coverage Ledger) chỉ LOCAL với AI giả xác định. Không có citation pháp luật đã xác minh (theo thiết kế). |
| Frontend readiness | **READY_WITH_LIMITATIONS.** Đủ endpoint cho hành trình tối thiểu; không cần sửa backend để bắt đầu. Nhưng demo UI Coverage Ledger trên backend chạy thật cần Gemini (worker mock không sinh coverage). |
| Blocker quan trọng nhất | (1) Không có worker không-Gemini nào tạo được report v1.1 → UI v1.1 phải phát triển trên ví dụ synthetic hoặc chạy Gemini có kiểm soát. (2) Frontend hiện chỉ là Vite starter (React 19), chưa có Supabase client. (3) Chưa có Cloud backend schema. |

Không có lỗi CRITICAL/HIGH được xác nhận. Lỗi xác nhận: 0 critical, 0 high, 1 medium, 3 low (mục 4).

## 2. Ma trận tính năng Backend

Router: `backend/app/api/v1/router.py`; 53 operation trong `docs/api/schemas/backend-mvp.openapi.json`. Bằng chứng LOCAL: `python -m scripts.test_local_mvp_http --run` (mục 6, T7).

| # | Tính năng | Endpoint | File chính | Trạng thái | Bằng chứng | Giới hạn | Sẵn sàng FE |
|---|---|---|---|---|---|---|---|
| 1 | Xác thực | (Supabase Auth phía client) + `Authorization: Bearer` | `app/core/security.py:18-54` | VERIFIED_LOCAL | `verified_auth_and_stored_roles`; token được xác minh bằng `auth.get_user`, từ chối `sb_secret_`/service key (`security.py:29-35`) | Backend không có endpoint đăng nhập; mỗi request gọi Auth (503 `DEPENDENCY_UNAVAILABLE` khi Auth lỗi) | Có — FE tự đăng nhập bằng supabase-js |
| 2 | Profile & role | GET/PATCH `/me`, POST `/me/roles` | `endpoints/accounts.py`, `services/accounts.py`, `schemas/accounts.py:24` | VERIFIED_LOCAL | role body chỉ `tenant|landlord`; admin không tự cấp | — | Có |
| 3 | Tin phòng (landlord) | `/landlord/listings*` (12 op) | `services/listings.py`, migration 0001/0004/0008/0012/0013 | VERIFIED_LOCAL | amenities/coordinate/version/owner tests | Ngoài phạm vi hành trình hợp đồng | Có |
| 4 | Tìm kiếm/lọc/phân trang | GET `/rooms` (13 query param) | `services/rooms.py` | VERIFIED_LOCAL | `multi_record_sort_*`, `multi_record_filter_*`, pagination | — | Có |
| 5 | Ảnh/media | `/landlord/listings/{id}/media*`, `/rooms/{id}/images*` | `services/listing_media.py`, 0007/0011 | VERIFIED_LOCAL | `media_upload_private_metadata`, `public_image_current_version` | Sau cờ `MVP_LISTING_MEDIA_API_ENABLED` | Có (cần cờ + bucket) |
| 6 | Xác minh chủ trọ | `/landlord/verification-cases*`, `/admin/verification-cases*`, `/rooms/{id}/verification` | `services/verifications.py`, 0006 | VERIFIED_LOCAL | evidence read audited, reopen giữ đếm | Sau cờ `MVP_VERIFICATION_API_ENABLED` | Có |
| 7 | Upload hợp đồng | POST `/contracts` (multipart `file`) | `endpoints/contracts.py`, `integrations/contract_multipart.py:91`, `services/contracts.py` | VERIFIED_LOCAL | `valid_pdf_jpeg_png_persisted_with_detected_types`, `contract_owner_and_file_validation`, 429 busy slot | ≤20 MiB, PDF/JPEG/PNG theo magic bytes; **không** sau cờ review | Có |
| 8 | Vòng đời review | POST `/contracts/{id}/reviews`, GET `/reviews/{id}` | `endpoints/reviews.py:89-118`, `services/reviews.py`, 0005/0010/0014 | VERIFIED_LOCAL | `http_concurrent_one_creation_one_replay`, `http_replay_same_id`, `db_review_job_counts_atomic` | Body `{}` bắt buộc, `Idempotency-Key` UUID v4; nhãn "prototype"; sau cờ review | Có |
| 9 | Job/retry/timeout/lease | worker `scripts/run_contract_worker.py` | `workers/contracts.py`, `bounded_ai.py`, `review_deadlines.py` | VERIFIED_LOCAL | `rpc_concurrent_claim_only_one_worker`, `rpc_expired_lease_recovered`, `rpc_stale_token_cannot_finish`, pause/crash × download | Worker là process riêng, phải chạy thủ công; không webhook | Có (FE poll) |
| 10 | Report & lịch sử | GET `/reviews/{id}`, GET `/contracts/{id}/reviews`, GET `/contracts` | `schemas/reviews.py:214-257` | VERIFIED_LOCAL (v1.0+v1.1 với AI giả) | `verify_coverage_v1_1` list trả cả 1.0 và 1.1 | Report v1.1 chưa có REAL_AI | Có |
| 11 | Xóa & riêng tư | DELETE `/contracts/{id}`, GET `/deletion-requests/{id}` | `services/reviews.py:111-131`, 0009 | VERIFIED_LOCAL | `deletion_purges_database_and_storage`, `live_execution_blocks_deletion_*`, restore tombstone | 202 = đã nhận; hoàn tất cần worker chạy | Có |
| 12 | Migration/RLS/RPC | 0001–0019 | `backend/migrations/*` | VERIFIED_LOCAL | 33 file SQL validate/smoke; `anon_direct_private_table_acl`, `private_storage_cross_user_denied` | Cloud chỉ có schema Legal RAG; 0001–0014/0017/0019 chưa lên Cloud | Có (local) |
| 13 | Validation/rate limit/lỗi | mọi route | `core/errors.py`, `middleware/*`, `core/rate_limit.py`, `services/operations.py:10-33` | VERIFIED_LOCAL | `real_http_validation_envelope_and_request_id`, `cors_real_preflight_and_error_headers` | Rate limit **bộ nhớ, một process** (reset khi restart) | Có |
| 14 | Quan sát & khôi phục | log có cấu trúc, `PIPELINE_DIAGNOSTIC`, scripts recover_* | `workers/failure_diagnostics.py`, `scripts/recover_*` | VERIFIED_LOCAL (offline recovery) | `offline_recovery_*` (12) | Không metrics/tracing; `/health` không kiểm DB/worker | Không áp dụng |

## 3. Ma trận AI pipeline

Luồng thật: `POST /contracts` (lưu bytes private) → `POST /reviews` (RPC `create_contract_review`) → worker
`claim_review_job_v2` → tải file → `BoundedAdapter` spawn child (`workers/bounded_ai.py`) → `RealLegalRagAIAdapter`
(`integrations/ai/real_legal_rag_adapter.py`) → OCR/trích xuất (`extraction_adapter.py`, `services/extractions.py`) →
tách điều (`services/contract_legal_retrieval.py`) → `MvpContractReviewService` (query, hybrid RAG qua broker IPC,
screening, reasoning) → `bridge_risk_report` (`services/report_bridge.py`) → coverage draft (v1.1,
`services/coverage_ledger.py`) → IPC đóng → parent `assemble_report` (`services/review_reports.py`: policy, quote,
coverage validation) → `finish_review_job` (digest + provenance) → GET API.

| Giai đoạn | Mã | UNIT | LOCAL | REAL_AI | Giới hạn / lỗi đường đi |
|---|---|---|---|---|---|
| A. OCR ảnh (Gemini) | `gemini_ocr.py`, `extraction_adapter.py` | Có | fake/mock | **Có** (A3, B: PNG 1 trang) | Lỗi retryable → `retry_wait` (≤ `max_attempts`); kết quả OCR lưu bền, không OCR lại (`ocr_adapter_does_not_duplicate_durable_extractions`) |
| A. PDF có text | `extractions.py:80-124` (PyMuPDF) | Có | `pymupdf_ocr_bridge_no_provider_call` | — | PDF nhiều trang thật chưa kiểm; ngưỡng `GEMINI_OCR_MIN_PDF_TEXT_CHARACTERS_PER_PAGE` |
| A. Độ không chắc OCR | `extraction_evidence.py:25-29`, `review_quotes.py:160-169` | Có | v1.1 | Không riêng | Mức trang: quote trên trang có span → `uncertain`; v1.1 `source=ocr_uncertain` mức trang |
| B. Tách điều | `contract_legal_retrieval.py` (`_ARTICLE_HEADING`, `MAX_CLAUSES=20`) | Có (thụt lề, nối trang, Điều 0) | v1.1 | Gián tiếp | **>20 điều → cả review thất bại** sau OCR (`contract_legal_retrieval.py:279`, `mvp_contract_review.py:613`) |
| B. Thiếu điều / tiền sảnh | `coverage_ledger.numbering_gaps`, `coverage_preamble.py` | Có | v1.1 | Không | Chỉ v1.1 hiển thị; heuristic tiền sảnh chưa đo trên hợp đồng thật |
| C. Query/screening/reasoning | `mvp_contract_review.py`, `clause_screening.py`, `gemini_legal_*` | Có (fake model) | spawn offline | **Có** (A3/B) | Gemini chỉ chọn enum + trích nguyên văn; chữ hiển thị dựng từ danh mục. Live B **mất** rủi ro Điều 2 (đặt cọc) — chỉ v1.1 mới hiển thị điều bị loại |
| C. Held-out legacy | `legal_reasoning_mvp.py:424` `validate_gemini_reasoning` | **3 FAIL** | — | — | Validator free-text **không có caller production** (grep: chỉ test). Lỗi có chủ đích, được ghi trong `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md:191,217,312`. Không chặn FE |
| D. Legal RAG | `legal_retrieval.py`, `legal_rag_parent.py`, `legal_rag_boundary.py`, `retrieval_channel.py`, 0015/0016/0018 | Có | Corpus 5.548 chunk khôi phục local, p95 ≤256 ms | **Có** (A3/B, retrieval/gemini) | **0 ValidatedEvidence** (5.548/5.548 chunk `independent_citation_eligible=false`); `SOURCE_ONLY` 5.134, `NOT_VERIFIED_AS_CONSOLIDATED_LAW` 414; không có ngày hiệu lực |
| E. Report Bridge / policy | `report_bridge.py`, `review_policy.py`, `review_quotes.py` | Có | Có | A3/B | Mọi finding `informational`, overall `undetermined`, `legal_references=[]` luôn (`report_bridge.py:12`, `:425`) |
| E. Coverage Ledger v1.1 | `coverage_*.py`, `review_reports.py`, 0019 | Có (~200 test) | **Có**: `verify_coverage_v1_1` 11/11 (in-process + child spawn thật) | **Không** | AI giả xác định; chưa chạy Gemini với v1.1 |
| E. IPC & provenance | `bounded_ai.py:47-69`, `provenance.py`, 0014/0017 | Có | Có (digest khớp, 1 dòng provenance) | Có (A3/B ledger đủ) | Child chạy cùng user OS; cách ly bằng env lọc + workspace ACL, không sandbox OS |

Phân biệt trạng thái cho FE (v1.1): accepted = `coverage.items[].outcome="risk_accepted"` + `finding_id`; rejected =
`risk_rejected` + `incomplete_reasons` chứa `items_rejected`; `no_risk_selected`; `not_screened`; incomplete =
`completion="incomplete"`; OCR = `source="ocr_uncertain"` / `quote.quote_status="uncertain"`; căn cứ pháp luật chưa xác
minh = `legal_references=[]` (luôn) + `coverage.legal_verification="not_performed"`. **v1.0 không phân biệt được** rejected/
not_screened theo điều (chỉ câu tổng trong `overall_assessment.limitations`).

## 4. Lỗi đã xác nhận

| # | Mức | Vị trí | Bằng chứng | Tác động | Sửa tối thiểu |
|---|---|---|---|---|---|
| D1 | MEDIUM | `scripts/run_contract_worker.py` + `integrations/ai/factory.py:9-24`; `adapter.py` `MockAIAdapter` | Mock/fixture adapter không bao giờ tạo `coverage_draft`; với `REVIEW_SCHEMA_VERSION=1.1`, `review_reports.py` từ chối → `failed/PIPELINE_ERROR` (đã ghi trong `COVERAGE_LEDGER_DEPLOYMENT.md`). Không có đường worker không-Gemini nào cho v1.1 | Không thể demo UI Coverage Ledger trên backend chạy thật mà không trả phí Gemini; dev dễ bật 1.1 với worker demo và thấy mọi review fail | Dev-only: cho worker demo một adapter fixture sinh coverage (như stub của `verify_coverage_v1_1.py`), hoặc FE dùng `docs/api/examples/review-v1.1.synthetic.json` |
| D2 | LOW | `backend/.env.example` | Không có `REVIEW_SCHEMA_VERSION` (grep: chỉ `MVP_REVIEW_API_ENABLED`, `REVIEW_CORPUS_VERSION`, `REVIEW_*`) | Người cấu hình không biết cờ v1.1 | Thêm dòng `REVIEW_SCHEMA_VERSION=1.0` + chú thích thứ tự triển khai |
| D3 | LOW | `docs/api/API_CONTRACT.md` | OpenAPI có `overall_assessment`, `document_summary`, `disclaimer`, `corpus_version`, `started_at`, `completed_at`; contract không nhắc tên (0 kết quả grep) | FE phải đọc OpenAPI cho các trường v1.0 | Bổ sung bảng trường v1.0 |
| D4 | LOW | `app/api/v1/endpoints/reviews.py:23-28`, `:89-104` | Endpoint review/lifecycle mô tả "Opt-in prototype; exact HTTP details pending team review" | Hợp đồng HTTP chưa được nhóm chốt chính thức | Nhóm duyệt và gỡ nhãn khi chốt |

Không phát hiện: public URL Storage (grep `get_public_url|create_signed_url` = 0), đăng nhập trên singleton (`sign_in|set_session` = 0), log nội dung hợp đồng (log Gemini chỉ gồm model/latency/token/chi phí — `runtime.py:75-91`; lỗi retrieval chỉ category + tên exception — `mvp_contract_review.py:1031`, `legal_vectors.py:71`), tự cấp admin (`schemas/accounts.py:24`).

## 5. Rủi ro chưa kiểm chứng (không phải lỗi đã xác nhận)

| # | Mức | Rủi ro | Căn cứ | Cần làm |
|---|---|---|---|---|
| R1 | MEDIUM | Chi phí Gemini: mỗi `Idempotency-Key` mới = một review mới (`services/reviews.py:26-27`); giới hạn chỉ là `REVIEW_USER_REQUESTS/WINDOW` trong bộ nhớ một process | `core/rate_limit.py`, `RATE_LIMIT.md`; trần ≈93 request/hợp đồng (FAST_TRACK §10.7) | FE **giữ nguyên key khi retry**; chốt quota dùng chung trước nhiều instance |
| R2 | MEDIUM | Hợp đồng >20 điều thất bại toàn bộ sau khi đã OCR, trả `PIPELINE_ERROR` chung | `contract_legal_retrieval.py:279`, `mvp_contract_review.py:613` | Đo trên hợp đồng thật; cân nhắc mã lỗi riêng |
| R3 | MEDIUM | Bỏ sót rủi ro (false negative): live B mất Điều 2; chất lượng chưa đo, held-out v2 chưa được giao | FAST_TRACK §10.11; `PHASE_1_CONTRACT_RISK_REPORT.md:17-18` | Bộ held-out v2 + chạy Gemini có kiểm soát |
| R4 | MEDIUM | v1.1 với Gemini thật chưa chạy (coverage từ output model thật, preamble thật, nhiều trang) | `COVERAGE_LEDGER_DEPLOYMENT.md` | Một lần chạy live có duyệt chi phí |
| R5 | LOW | Hầu hết hợp đồng thật có tiêu đề trước Điều 1 → `input_quality=degraded` → `needs_attention` (v1.0) | FAST_TRACK §10.11 | FE không coi `needs_attention` là lỗi |
| R6 | LOW | Child AI không sandbox OS (cùng user); dựa vào env lọc + ACL workspace + giao thức đóng | `bounded_ai.py:187-260`, `workspace_security.py` | Chấp nhận cho MVP; xem lại khi production |
| R7 | LOW | Rate limit/Auth gọi mỗi request; `/health` không kiểm DB/worker | `main.py:46`, `security.py:37` | Readiness probe khi triển khai |

## 6. Kết quả kiểm thử (2026-11-07, Windows 11, Python `.venv` của `safenest-ai-limitations`, `PYTHON_DOTENV_DISABLED=1`)

Môi trường "hardened" = `PSModulePath` của Windows PowerShell, `AI_WORKSPACE_ROOT`/`TEMP` trong thư mục ACL chỉ owner/SYSTEM/
Administrators (bắt buộc cho test spawn/workspace trên Windows).

| # | Nhóm | Lệnh | Kết quả | Loại bằng chứng |
|---|---|---|---|---|
| T1 | Import | `python -c "import app.main"` | OK | tĩnh |
| T2 | Ruff | `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py` | All checks passed | tĩnh |
| T3 | Compile | `python -m compileall -q app scripts` | rc=0 | tĩnh |
| T4 | Dependencies | `pip check` | No broken requirements | tĩnh |
| T5 | Backend `app/tests/test_*.py` (6 phần, hardened) | `pytest -q -p no:cacheprovider --tb=short -rfs <files>` | **2.063 passed, 0 failed, 0 skipped** (393+214+332+272+592+260) | UNIT + spawn thật offline |
| T6 | AI `app/tests/ai` (hardened) | `pytest -q ... app/tests/ai` | **1.452 passed, 3 failed, 20 skipped** | UNIT |
| T6a | Baseline held-out | cùng file trên `git archive` HEAD cũ `9908543` | **3 failed, 7 passed** — trùng | xác nhận có sẵn |
| T7 | Full-stack local HTTP | `python -m scripts.test_local_mvp_http --run` | **113 PASS, `local_http_assertions=103`, rc=0**; 33 file SQL migration/smoke; stack sở hữu đã gỡ; ví dụ sanitized ghi lại không đổi nội dung tracked | LOCAL (Auth/PostgREST/Storage/worker; AI **mock**) |
| T8 | Coverage v1.1 E2E + rollback | `python -m scripts.verify_coverage_v1_1 --out …` | **11/11 kỳ vọng, rc=0** (digest v1.0 không đổi qua 0019; rollback có/không dòng 1.1; Case B v1.1 qua HTTP + worker in-process **và** child spawn thật; draft hỏng → `PIPELINE_ERROR`; list trộn 1.0/1.1); 0 stack còn lại | LOCAL (AI giả xác định; có child spawn thật) |
| — | Gemini live / Cloud | — | **NOT_RUN** (cấm trong audit) | — |

Skip (20): 12 cần nguồn/snapshot corpus pháp luật hoặc artifact audit parser (bị loại khỏi PR sạch), 7 cần artifact live
riêng (`test_gemini_legal_reasoning_mvp.py:532` ×6, `test_mvp_contract_review.py:386`), 1 held-out v2 chưa được giao (`test_risk_heldout_v2.py:337`). Không skip nào được tính là pass.

Ba lỗi held-out (`test_heldout_unfaithful_proposals_are_rejected`: actor narrowed, condition generalized, inference as
fact): validator free-text cũ chấp nhận sai; **không có caller production** (`validate_gemini_reasoning` chỉ được test gọi);
pipeline hiện dùng *Structured Evidence-Grounded Reasoning* (Gemini chọn enum + trích nguyên văn, backend dựng chữ từ danh mục).
Kết luận: **không chặn FE MVP**; là nợ kiểm thử/dọn mã của nhóm AI.

## 7. Sẵn sàng API cho Frontend (từng bước)

Điều kiện chung: `CORS_ORIGINS` chứa origin FE (`main.py:63-73`, credentials=false, header cho phép `Authorization`,
`Content-Type`, `Idempotency-Key`; expose `Retry-After`, `Location`); `MVP_REVIEW_API_ENABLED=true` + `REVIEW_CORPUS_VERSION`
+ 4 biến `REVIEW_IP_/USER_REQUESTS/WINDOW_SECONDS` (bắt buộc, `review_config.py:31-37`); worker chạy riêng.

| Bước | Endpoint | Request | Response | Auth | Cờ | Lỗi FE phải xử lý |
|---|---|---|---|---|---|---|
| 1 Đăng nhập | Supabase Auth (supabase-js) | email/password | JWT | — | — | 401 `AUTHENTICATION_REQUIRED`, 503 `DEPENDENCY_UNAVAILABLE` |
| 2 Upload | POST `/api/v1/contracts` | multipart `file` (PDF/JPEG/PNG ≤20 MiB) | 201 `ContractCreated` | Bearer | không | 400/413/415/422, 429 + `Retry-After` |
| 3 Tạo review | POST `/api/v1/contracts/{id}/reviews` | body `{}`, `Content-Type: application/json`, `Idempotency-Key` UUID v4 | 202 (mới) / 200 (replay) `ReviewAccepted` + `Location` | Bearer | review | 409 `CONTRACT_NOT_READY`/`IDEMPOTENCY_CONFLICT`, 404, 413, 415, 422, 429, 503 `FEATURE_NOT_ENABLED` |
| 4 Poll | GET `status_url` = `/api/v1/reviews/{id}` | — | `VersionedContractReviewResponse`, `status` ∈ queued/processing/completed/needs_attention/failed/cancelled | Bearer | review | `queued` có thể do `retry_wait`; không webhook |
| 5 Report | cùng GET | — | `report` null khi chưa xong/failed; `report.schema_version` 1.0 hoặc 1.1 | Bearer | review | `error_code` ∈ DOCUMENT_UNREADABLE, SCHEMA_VALIDATION_FAILED, LLM_TIMEOUT, PIPELINE_ERROR, REVIEW_CANCELLED |
| 6 Finding & quote | `report.findings[]` | — | `contract_quote{text,page,quote_status}` | — | — | `quote_status` uncertain/unavailable; `legal_references` luôn rỗng |
| 7 Coverage | `report.coverage` (chỉ 1.1) | — | items (≤20), extraction, summary, scope, legal_verification | — | `REVIEW_SCHEMA_VERSION=1.1` + 0019 | Phải chịu được thiếu `coverage` (v1.0) |
| 8 Incomplete/rejected/uncertain | `coverage.items[]` | — | outcome/completion/incomplete_reasons/source | — | 1.1 | Hiển thị neutral; không suy ra "an toàn" |
| 9 Lịch sử | GET `/contracts`, GET `/contracts/{id}/reviews` | limit≤100, offset≤10000 | `ContractPage`, `ReviewPage` (trộn 1.0/1.1) | Bearer | review | — |
| 10 Xóa | DELETE `/contracts/{id}` → GET `/deletion-requests/{id}` | — | 202 `DeletionAccepted` → accepted/processing/completed/failed/retention_exception | Bearer | review | `failed` cần vận hành; đọc bị chặn ngay |

FE **không được giả định**: review hoàn tất trong một lần poll; `completed` là trạng thái thường gặp (thực tế phần lớn là
`needs_attention`); severity có phân cấp (mọi finding `informational`); có citation; v1.1 luôn có mặt; GET contract trả bytes/
URL file (không có); service-role key ở FE (cấm).

Thiếu năng lực API (không chặn MVP): không tải lại file gốc cho người dùng; không có endpoint trạng thái OCR riêng; không
push/webhook; không hủy review từ FE.

## 8. Tính năng còn thiếu

| Phân loại | Mục |
|---|---|
| MUST_FIX_BEFORE_FRONTEND | Không có mục backend nào bắt buộc. Điều kiện môi trường: Supabase local + worker + CORS + cờ review; quyết định dùng v1.0 (mock, không Gemini) hay v1.1 (cần Gemini hoặc ví dụ synthetic) cho demo. |
| CAN_FIX_DURING_FRONTEND | D1 adapter fixture v1.1 cho worker demo; D2 `.env.example`; D3 bảng trường v1.0 trong API contract; mã lỗi riêng cho >20 điều (R2); một lần chạy Gemini v1.1 có duyệt chi phí (R4). |
| DEFER_AFTER_MVP | Citation đã xác minh (hiệu lực/registry, mâu thuẫn `validate_expanded_evidence`); severity phân cấp; quota dùng chung nhiều instance; triển khai Cloud 0001–0019; held-out v2; dọn validator legacy; readiness probe; sandbox OS cho child. |

## 9. Sửa tối thiểu để mở khóa MVP

1. (Dev-only, tùy chọn) adapter fixture sinh coverage cho `run_contract_worker --allow-demo` để demo v1.1 không Gemini — hoặc FE dùng ví dụ synthetic cho UI v1.1 và v1.0 mock cho đường chạy thật.
2. Thêm `REVIEW_SCHEMA_VERSION` vào `.env.example`.
3. FE: giữ `Idempotency-Key` khi retry; xử lý đủ trạng thái/mã lỗi ở mục 7.

## 10. Kết luận: **READY_WITH_LIMITATIONS**

- Đủ endpoint cho 10 bước hành trình, không cần sửa backend; toàn bộ đã chạy qua HTTP thật trên stack local (T7) và v1.1 qua
  `verify_coverage_v1_1` (T8); 3.515 test pass, 3 lỗi có sẵn ngoài đường production.
- Giới hạn: AI thật chỉ 2 lần chạy v1.0 1 trang; v1.1 chưa có Gemini; không citation; chưa Cloud; review API còn nhãn prototype;
  demo v1.1 trên backend thật cần Gemini hoặc adapter fixture.
- Không phải READY_FOR_FRONTEND vì chất lượng AI chưa đo và v1.1 chưa qua model thật; không phải BLOCKED vì không có lỗi chặn
  hành trình và FE có thể tích hợp ngay với v1.0 (mock) + ví dụ v1.1.
