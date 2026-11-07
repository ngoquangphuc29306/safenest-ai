# SafeNest-AI — MVP Fast Track report

Ngày 2026-11-06 · nhánh `feat/ai-legal-rag-integration` · HEAD `9908543` (mọi thay đổi vẫn chưa commit) · không đụng Cloud, 0018, corpus, `AI_PIPELINE.md`, `.mcp.json`.

**MVP STATUS: PARTIAL.** Hạ tầng backend → worker → báo cáo chạy thật trên stack local đầy đủ (Auth/PostgREST/Storage + worker process), nhưng **phân tích AI thật (Gemini OCR/LLM/embedding) chưa chạy được** vì không có credential, báo cáo AI hiện **không sinh citation pháp luật theo thiết kế**, và **frontend chưa có trang upload/kết quả**.

## 1. Bảng thành phần

| Thành phần | Có | Chạy được | Thiếu | Blocker |
|---|---|---|---|---|
| API upload hợp đồng, review, results, xóa | Có (53 operations) | **Có** — 103 assertion HTTP thật trên stack local | — | — |
| Job lifecycle (claim/lease/retry/fencing/recovery) | Có | **Có** — worker 2 process, pause/crash/resume, recovery | — | — |
| OCR (Gemini OCR, PyMuPDF cho PDF có text) | Có | Offline (fake) + mock trên stack | OCR Gemini thật | **Cần `GEMINI_API_KEY` do owner cấp** |
| Phân tích rủi ro (query gen, hybrid RAG, reasoning) | Có (`MvpContractReviewService`) | Offline qua spawn thật (fake LLM/embedding/RAG) | Chạy với Gemini thật | Credential; hạn chế đã biết (mục 5) |
| Legal RAG (3 RPC, corpus 5.548 chunk) | Có | Local restore: p95 ≤ 256 ms; Cloud: đã đo (xem blocker) | 0018 hoãn | Cloud lexical p95 1.521 ms (NO-GO 0018) |
| Report Bridge / policy / schema JSON | Có | **Có** (test + stack) | — | — |
| Bảng backend trên Cloud | Không | — | 0001–0014, 0017 | Cần kênh ghi + phê duyệt owner |
| Frontend upload / loading / kết quả / citations | **Không** (HEAD là Vite starter; `origin/feature/frontend` chỉ có onboarding) | — | Toàn bộ trang | Frontend ở branch khác, chưa tích hợp |

## 2. Đã sửa trong lượt này (tối thiểu)

1. `backend/scripts/local_mvp_stack.py`: stack local thử chỉ áp tới 0014 nên worker (sau merge AI) bị `record_review_component_event` từ chối `Unexpected component field` (22023) → review `failed/PIPELINE_ERROR`. Thêm `STACK_MIGRATIONS = MIGRATIONS + 0017` cho bước dựng stack (đây là **lỗi tích hợp thật** do danh sách migration của công cụ cũ). `MIGRATIONS` gốc giữ nguyên cho kiểm tra upgrade/smoke lịch sử.
2. `backend/scripts/test_local_mvp_http.py`: chỉ thêm chẩn đoán an toàn, tắt mặc định (`MVP_HTTP_LOG_LEVEL`, `MVP_HTTP_DIAG`: in mã lỗi envelope, class/vị trí exception, traceback worker mock). Hành vi mặc định không đổi (log `critical`).
3. Không sửa AI core, OCR, RAG, migration 0014–0018 hay `AI_PIPELINE.md`.

## 3. Luồng đã chạy thật (VERIFIED_LOCAL)

`python -m scripts.test_local_mvp_http --run` (stack Supabase local mới, dữ liệu synthetic, đã dọn): **113 PASS, 103 assertion HTTP, exit 0**. Gồm: Auth + role, upload PDF/JPEG/PNG vào bucket private, tạo review idempotent (200/202), `contract_reviews`/`review_jobs` nguyên tử, worker thật claim → tải file → pipeline → `finish_review_job` → `GET /reviews/{id}` trả báo cáo hợp lệ (**adapter là MOCK**, ghi rõ "MOCK AI"), hai worker chỉ một claim, pause/crash/fencing trước-trong-sau download, offline recovery, xóa chặn đọc, ví dụ HTTP sanitized.

Tự thân kết quả này **không** chứng minh phân tích pháp lý: mock không OCR/RAG/LLM.

## 4. Kiểm thử mục tiêu

- Pytest (10 file: extractions, OCR adapter, extraction bridge, report bridge, real adapter, **real-spawn E2E offline**, review lifecycle, contract worker, citation bridge, parent retrieval): **327 passed, 26 failed** ở môi trường mặc định; cả 26 là `Workspace root ACL must allow only the service identity…` (ACL thư mục workspace trên Windows/PowerShell 7). Chạy lại hai file đó với thư mục ACL siết chặt: **94 passed**. Không có lỗi logic.
- `ruff check app scripts`: sạch. `compileall`: exit 0.
- Chưa chạy: full suite (không cần), frontend typecheck/build (không có code frontend liên quan).
- Lưu ý môi trường: khi chạy stack/worker trên Windows cần `AI_WORKSPACE_ROOT`/`TEMP` trong thư mục chỉ cho owner/SYSTEM/Administrators và `PSModulePath` của Windows PowerShell (xem mục 7).

## 5. Những gì còn thiếu (trung thực)

1. **Gemini thật chưa chạy**: không có credential; không đọc `.env`. OCR/Query/Embedding/Reasoning chỉ được kiểm bằng fake.
2. **Citation pháp luật**: E2E offline xác nhận "báo cáo hợp lệ **không có citations**". Lần chạy live trước (docs/ai) cho 80 candidates nhưng **0 `ValidatedEvidence`** — cổng điều kiện (hiệu lực/nguồn) chưa cho phép. Yêu cầu MVP #9 (hiển thị nguồn pháp luật) chưa đạt; đúng nguyên tắc không bịa căn cứ, nhưng cần quyết định sản phẩm.
3. **Ba kịch bản demo** (bình thường / rủi ro / thiếu evidence): chỉ có tương đương offline — happy path, empty retrieval ("every finding unverified"), unreadable document — trong `test_real_legal_rag_e2e.py`. Chưa có hợp đồng mẫu chạy qua Gemini thật.
4. **Frontend**: không có trang upload/kết quả; `origin/feature/frontend` (e18d62a) chỉ có onboarding. Không checkout/merge/cherry-pick.
5. **Smoke 0017**: đã giải thích và sửa (xem mục 10): lỗi kỳ vọng của smoke, không phải lỗi hàm.
6. Loại bỏ công việc P2 (latency, HNSW).

## 6. Blocker Cloud

- Cloud chỉ có schema Legal RAG; thiếu bảng backend (0001–0014, 0017). Cần kênh ghi + phê duyệt riêng.
- 0018 hoãn: HTTP gate lexical p95 1.521 ms > 1.500 ms (NO-GO); phân tích: `AI_INTEGRATION_PHASE3H5B1A_CLOUD_HTTP_NO_GO_ANALYSIS.md`. MVP **không phụ thuộc** 0018.
- Truy xuất thật từ backend tới Cloud cần service_role (parent giữ DB client); chưa được cấp cho lượt này.

## 7. Hướng dẫn chạy demo

Demo hạ tầng (mock AI), PowerShell tương tác, cần Docker Desktop + Supabase CLI:

```powershell
$h='C:\SafeNestDemo'; New-Item -ItemType Directory -Force "$h\tmp","$h\safenest-ai-workspaces" | Out-Null
foreach($d in $h,"$h\tmp","$h\safenest-ai-workspaces"){ icacls $d /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null }
$env:PYTHON_DOTENV_DISABLED='1'; $env:TEMP="$h\tmp"; $env:TMP="$h\tmp"; $env:AI_WORKSPACE_ROOT="$h\safenest-ai-workspaces"
$env:PSModulePath="$env:SystemRoot\System32\WindowsPowerShell\v1.0\Modules"
Set-Location E:\project\safenest-ai-integration\backend
& 'E:\project\safenest-ai-limitations\backend\.venv\Scripts\python.exe' -m scripts.test_local_mvp_http --run
```

Kỳ vọng `local_http_assertions=103`. (Repo này chưa có `.venv` riêng; dùng venv ở `safenest-ai-limitations`.)

Chạy AI thật (sau khi owner cấp credential trong biến môi trường **của phiên của họ**, không qua chat/file): đặt `AI_ADAPTER_FACTORY=app.integrations.ai.real_legal_rag_adapter:create_real_legal_rag_adapter`, `REAL_LEGAL_RAG_AI_ENABLED=true`, `GEMINI_API_KEY`, `LEGAL_RAG_RETRIEVAL_ENABLED=true`, `LEGAL_RAG_CORPUS_VERSION`, `LEGAL_RAG_NAMESPACE_ID`, `LEGAL_RAG_NAMESPACE_MANIFEST` (manifest được duyệt; `backend/.tmp-legal-ingestion/full-run-manifest.json` hiện **không có** trong worktree), cùng DB có Legal RAG corpus; chạy `scripts.run_contract_worker --allow-real-ai`. Chưa thử.

## 8. Ba việc quan trọng nhất để hoàn thành MVP

1. **Chạy AI thật một lần có kiểm soát**: owner cấp Gemini key + DB có corpus (local restore hoặc Cloud read) → chạy 3 hợp đồng synthetic qua `--allow-real-ai`, giới hạn số request/chi phí; quyết định cổng eligibility để citations xuất hiện (hoặc chấp nhận báo cáo "chưa đủ căn cứ" cho MVP).
2. **Frontend upload → polling review → hiển thị rủi ro/mức độ/nguồn** theo `MVP_FRONTEND_AI_HANDOFF.md`, tích hợp từ `origin/feature/frontend` do nhóm frontend quyết định (không tự merge).
3. **Đưa schema backend lên Cloud** (0001–0014, 0017) qua kênh ghi được duyệt, (smoke 0017 đã sửa) rồi mới cân nhắc lại 0018 sau khi đo thêm.

## 9. File thay đổi trong lượt này
- `backend/scripts/local_mvp_stack.py` (STACK_MIGRATIONS gồm 0017)
- `backend/scripts/test_local_mvp_http.py` (chẩn đoán tắt mặc định)
- `docs/backend/SAFENEST_AI_MVP_FAST_TRACK_REPORT.md` (file này)

Dọn dẹp: stack HTTP tự gỡ; database scratch tôi tạo trong `supabase_db_safenest-db-local-test` để tái hiện smoke 0017 đã `dropdb` (0 còn lại). Container `h5b1-restore-db` vẫn `Exited` (volume giữ nguyên, không khởi động lại).

## 10. Real AI E2E Verification (2026-11-06)

**REAL AI READINESS: READY (sau sửa 10.9), chờ owner chạy lại Case A.** Case A lần 1 đã gọi Gemini thật (OCR) nhưng review FAILED; **chưa được tuyên bố LIVE AI PASS**.

### 10.1 Thật so với mock

| Thành phần | Đã chạy thật (không Gemini) | Chưa chạy thật |
|---|---|---|
| Stack Auth/PostgREST/Storage, API upload/review/results, Storage private | **Có** (3 case qua `--rehearse-mock`) | — |
| Backend schema 0001–0014 + 0017, Legal RAG 0015/0016, corpus 5.548 embedding | **Có** — nạp từ backup đã kiểm SHA-256, invariants khớp *exact* (counts, `emb_key_fp`, `doc_fp`, `run_fp`, `legal_cols_fp`, namespace id) | — |
| Legal RAG retrieval (dense exact + lexical + RRF) và `expand`/`validate_*` | **Có**, vector đã lưu thay cho embedding query | Embedding query bằng Gemini |
| Dựng `RealLegalRagAIAdapter` (cờ, manifest, pin namespace, khớp embedding, pickle sang child) | **Có**, key placeholder | Gọi provider |
| Worker, job lifecycle, report validation | **Có** (adapter mock) | Adapter thật |
| OCR ảnh, query generator, screening, embedding, reasoning | — | **Cần Gemini** |

### 10.2 Cấu hình (đọc từ code, không đọc `.env`)

- Worker `--allow-real-ai` + `AI_ADAPTER_FACTORY=app.integrations.ai.real_legal_rag_adapter:create_real_legal_rag_adapter`, `REAL_LEGAL_RAG_AI_ENABLED=true`.
- Retrieval: `LEGAL_RAG_RETRIEVAL_ENABLED=true`, `LEGAL_RAG_CORPUS_VERSION` (= `REVIEW_CORPUS_VERSION`, ≤50 ký tự, parent từ chối nếu khác), `LEGAL_RAG_NAMESPACE_ID`, `LEGAL_RAG_NAMESPACE_MANIFEST`. DB của review và corpus phải là **cùng một** Supabase (parent dùng service-role client riêng; child không nhận khóa DB).
- Gemini: `GEMINI_API_KEY`, `GEMINI_MODEL` (OCR), `GEMINI_LEGAL_QUERY_MODEL`, `GEMINI_LEGAL_REASONING_MODEL`, `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true`. Embedding mặc định `gemini-embedding-2`, **768 chiều**, `input_policy_version=gemini-embedding-2-retrieval-v1`, `usable_input_tokens=7936`.
- Model chat: runner dùng `gemini-3.5-flash-lite` — chính model của lần live trước (`run_ai_engine_live_mvp.py`, đơn giá 0,30/2,50 USD mỗi triệu token). **Owner xác nhận hoặc đổi trước khi chạy.**
- Thời gian: `REVIEW_AI_TIMEOUT_SECONDS=600`, `REVIEW_LEASE_SECONDS=1300` (≥ 2×600+60), `REVIEW_MAX_ATTEMPTS=1`; `GEMINI_OCR_MAX_ATTEMPTS=1`, `GEMINI_EMBEDDING_MAX_ATTEMPTS=1`, `SAFENEST_SCREENING_MAX_REQUESTS=12`.

### 10.3 Tương thích namespace/corpus (đã chứng minh)

`full-run-manifest.json` không có trong worktree. Metadata namespace được khôi phục từ **dòng `legal_rag_namespaces` của backup đã kiểm checksum** (cùng nguồn với corpus). Kiểm bằng loader production: `VectorNamespace.model_validate(payload)` suy ra đúng `namespace_id = 57c0396b…1cdcfe22` đã ghim; `model_id=gemini-embedding-2`, `model_revision=None`, 768 chiều, policy và `usable_input_tokens` **khớp từng trường** với `GeminiEmbeddingSettings` mặc định. Không đổi model/namespace nào.

### 10.4 Gốc rễ không có citation (Task 5)

Đo trên corpus thật (203 candidate từ 3 truy vấn đại diện: đặt cọc, chấm dứt đơn phương, giá thuê; chuỗi production `expand_candidate` → `validate_expanded_evidence` / `validate_reference_context`) và toàn bộ 5.548 chunk trong backup:

1. **`independent_citation_eligible = false` cho 5.548/5.548 chunk** (lưu lúc ingest). `ValidatedEvidence` = **0/203**.
2. Lý do lưu trữ hàng đầu: `PARENT_EXPANSION_REQUIRED` 4.520 chunk (81%), `CONTEXT_REVIEW:*` 2.766, `AMENDMENT_CONTEXT_REQUIRED` 1.201, `REVIEW:UNKNOWN_CONTEXT_REVIEW` 1.133, `HEADING_ONLY_CONTEXT` 878, `NON_PROVISION_UNIT` 807, `AMENDED_PROVISION_REQUIRES_VERSION_BUNDLE` 794, `QUOTED_PROVISION_NOT_CONSOLIDATED` 279. Không phải lỗi mapping hay thiếu metadata của chunk; phần lớn là chính sách ingest bảo thủ.
3. **Mâu thuẫn mã đã xác định:** `expand_candidate` coi `PARENT_EXPANSION_REQUIRED` là đã thỏa khi ngữ cảnh cha được xác minh (gỡ khỏi blockers), nhưng `validate_expanded_evidence` kiểm lại **cờ lưu gốc** (`requires_parent_expansion`, `independent_citation_eligible`). Kết quả: **107/203 candidate không còn blocker nào sau expansion (35/54, 47/72, 25/77) nhưng vẫn bị từ chối 107/107 chỉ vì cờ lưu gốc**. 96 candidate còn lại bị chặn đúng (amendment/review/heading). Với chunk chỉ bị `PARENT_EXPANSION_REQUIRED`, `ValidatedEvidence` không bao giờ đạt được. (Đây là kết luận từ đọc mã + đo; chưa kiểm xem đó là chủ ý của nhóm AI.)
4. Corpus còn `legal_treatment`: `SOURCE_ONLY` 5.134, `NOT_VERIFIED_AS_CONSOLIDATED_LAW` 414; metadata tài liệu không có tình trạng hiệu lực/ngày. Ngay cả khi sửa điểm 3, trích dẫn "căn cứ pháp luật" cần quyết định về hiệu lực/hợp nhất và ánh xạ registry (`legal_document_id`, `source_url` của `LegalReference`) — chưa có trong corpus.
5. **Hiện trạng đúng thiết kế:** `SourceCheckedReferenceContext` (nguồn đã kiểm, **chưa xác minh hiệu lực**) có 44/54, 72/72, 60/77 candidate; đây là thứ reasoning được phép đọc. Báo cáo phải gắn nhãn chưa xác minh / `insufficient_evidence` / `needs_review`.

**Không nới bộ lọc.** Đề xuất (quyết định pháp lý/sản phẩm của owner): (a) thống nhất `validate_expanded_evidence` với `expand_candidate` cho nhóm chỉ-bị-chặn-bởi-parent; (b) quy trình xác minh hiệu lực + registry để có citation thật; cho tới đó MVP trả "chưa đủ căn cứ pháp luật đã xác minh".

### 10.5 Lỗi đã sửa trong lượt này

- **Smoke 0017:** hàm trả `23514 Conflicting finish receipt` vì kiểm biên nhận *trước* kiểm tính nhất quán payload khi call đã finish; smoke kỳ vọng sai 22023. Đã sửa smoke (22023 kiểm trên call còn mở; replay call đã finish kỳ vọng 23514), không đụng migration. Hồi quy: `test_function_checks_the_finish_receipt_before_revision_coherence…`. Smoke chạy trong DB disposable do công cụ sở hữu (31 file SQL, không dùng `safenest-db-local-test`); full-stack 113 PASS / 103 assertion.
- `scripts/local_mvp_stack.py`: `validate_sql` giờ gồm 0017 + smoke (`STACK_MIGRATIONS`); `test_local_mvp_http.py`: kỳ vọng 31 file.
- Nhãn corpus API = nhãn retrieval trong runner (parent từ chối nếu khác).

### 10.6 Công cụ và kết quả đã chạy

`scripts/mvp_real_ai_e2e.py`: `--prepare` (stack + corpus + probe, không Gemini), `--rehearse-mock` (cùng đường API→worker với mock), `--live` (cần terminal tương tác, key nhập ẩn, `--approve-gemini-calls`, dừng ở lỗi đầu tiên).
- `--prepare`: PASS (corpus exact; adapter thật dựng được và pickle được, chỉ chứa placeholder).
- `--rehearse-mock --cases A,B,C`: 3/3 hoàn tất: upload PNG, tạo review, worker, `GET /reviews` (`needs_attention`, rủi ro `undetermined` — đúng với mock).
- Test: 483 passed (môi trường ACL siết chặt) trên 15 file mục tiêu (Gemini provenance/SQL contract, runtime config, real adapter, retrieval/IPC/safety, citation, OCR, bridge, công cụ Cloud gate, real E2E, công cụ mới); Ruff sạch; compileall 0. Không chạy full suite.
- Đường `--live` đã chạy một lần (Case A): OCR và truy xuất thật hoạt động, review bị DB từ chối vì thiếu provenance candidate — xem mục 10.9. Chưa có bằng chứng về chất lượng OCR/LLM.

### 10.7 Ngân sách Gemini cho lần chạy live (trần suy ra từ code, không có chốt chặn ngoài)

Provider dùng SDK `google.genai` trong child đã lọc env, nên **không thể áp trần request từ bên ngoài**; trần nằm ở cấu hình và kích thước hợp đồng (≤5 điều, 1 trang):

| Bước | Request tối đa / hợp đồng |
|---|---|
| OCR ảnh (1 trang, 1 attempt) | 1 |
| Risk screening (`SAFENEST_SCREENING_MAX_REQUESTS`) | 12 |
| Query generator (count_tokens + generate, mỗi điều) | 10 |
| Embedding (count_tokens + embed; ≤3 query/điều, tối đa 1 rewrite/query) | ≤ 60 |
| Legal reasoning (count_tokens + generate, mỗi điều) | 10 |
| **Trần lý thuyết** | **≈ 93** |
| Ước tính điển hình | 25–45 |

Ba hợp đồng: trần ≈ 280, điển hình ≈ 75–135. Chi phí trần ≈ 0,2 USD/hợp đồng (giả định ≈ 3k token vào + 0,5k ra mỗi request, giá flash-lite 0,30/2,50 USD/triệu) → **≤ 0,6 USD cho ba**; điển hình ≈ 0,1–0,2 USD. Số request thực tế sẽ được đếm từ `review_component_calls`; token/chi phí chính xác không được provenance ghi, nên chỉ báo ước tính. Khuyến nghị chạy case A trước.

### 10.8 Blocker MVP còn lại
1. Chạy lại Case A live sau khi sửa provenance (10.9) — chưa có review AI thật hoàn tất.
2. Citation đã xác minh: quyết định về hiệu lực/registry và điểm mâu thuẫn mục 10.4.
3. Frontend upload/kết quả; schema backend lên Cloud; 0018 hoãn.

### 10.9 Live Case A, lần 1: review FAILED — gốc rễ đã xác minh và đã sửa

**Kết quả live (`live_A.json`):** `worker_exit=0`, `status=failed`, `error_code=PIPELINE_ERROR`, 87 giây, `component_calls`: `ocr/gemini` 1, `retrieval/gemini` 6, `backend_validation/backend` 1; **không có `llm_generation`**, `findings=[]`. OCR và truy xuất chạy thật; pipeline tạo xong candidate (đã có sự kiện `backend_validation`).

**Truy vết (đọc mã + quy tắc DB):**
- `PIPELINE_ERROR` có thể sinh ở: exception của child (`bounded_ai`), `ValueError("Invalid trusted pipeline metadata")` khi assemble, hoặc **bất kỳ exception không phân loại ở bước `finish_review_job`** (`contracts.py` `except Exception`). Loại trừ: lỗi Gemini/namespace/embedding trong child (sẽ không có `backend_validation`), lỗi schema (sẽ là `SCHEMA_VALIDATION_FAILED`).
- `finish_review_job` (0014) chỉ chấp nhận report khi cuộc gọi `backend_validation` trỏ tới một candidate **`llm_generation` hoặc `mock` đã `succeeded`, cùng `generation_index`**; nếu không → `RAISE ... 'Accepted report requires trusted candidate provenance'` (SQLSTATE **23514**). Mock adapter tự ghi stage `mock`; **adapter thật không ghi `llm_generation` nào** (grep: không có nơi nào sinh stage này) → mọi review thật bị DB từ chối dù report hợp lệ. Các test offline dùng repository giả nên không bao giờ chạm quy tắc này.
- Runner trước đó che lỗi: `except Exception` ở worker và ở child chỉ trả `PIPELINE_ERROR`, không lớp/mã.

**Tái hiện không cần Gemini (`--verify-provenance`, DB thật của stack disposable, cùng worker/recorder/RPC):** cùng một báo cáo (nội dung MOCK), chỉ khác provenance.
| Biến thể | Kết quả |
|---|---|
| Không có `llm_generation` (như adapter trước khi sửa) | `failed / PIPELINE_ERROR`; chẩn đoán an toàn: `postgrest.exceptions.APIError`, `request_builder.py:129:execute`, **code `23514`**; ledger chỉ có `backend_validation` — **đúng chữ ký của lần live** |
| Có `llm_generation` như adapter đã sửa | `needs_attention` (báo cáo được DB chấp nhận); ledger `llm_generation/gemini` 1 + `backend_validation` 1 |

**Root cause: VERIFIED** (tái hiện chữ ký 23514 trên đúng quy tắc DB; lần live thật không giữ lại thông điệp ngoại lệ vì chẩn đoán chưa tồn tại — đó là lý do thêm chẩn đoán bên dưới).

**Đã sửa (một blocker):** `RealLegalRagAIAdapter` ghi **một** operation `llm_generation` (provider `gemini`, `requested_model` = model reasoning, `prompt_version`/`pipeline_version` là nhãn của pipeline hợp thành `legal-rag-mvp-prompts-v1` / `legal-rag-mvp-review-v1`, `corpus_version` lấy từ review) quanh toàn bộ việc sinh candidate (AI core + bridge); thất bại ghi `unknown`, không bao giờ `succeeded`. Metadata do parent chọn khi dựng adapter, pickle sang child. **Không đổi policy citation, không hạ validation, không đụng migration.** *Quyết định mở cho nhóm AI:* tên nhãn pipeline/prompt (hiện chỉ là định danh hợp thành; mỗi bước Gemini trong child vẫn chưa có provenance riêng).

**Chẩn đoán an toàn mới (cho mọi lần live sau):** `app/workers/failure_diagnostics.py` + worker/child ghi dòng `PIPELINE_DIAGNOSTIC {…}` gồm: pha, chuỗi exception (tên lớp, vị trí `file:line:hàm`, mã lỗi tự mang như SQLSTATE/PGRST, tên model pydantic và *kiểu* lỗi/tên trường), **không** thông điệp, đầu vào, nội dung, khóa. Dữ liệu từ child được parent làm sạch lại bằng mẫu nghiêm ngặt. Runner đưa kết quả vào `pipeline_diagnostics` của từng case.

**Hồi quy:** `test_pipeline_failure_diagnostics_and_candidate_provenance.py` (8 test: sự kiện `llm_generation` start/finish đúng generation và corpus, thất bại → `unknown`, không provenance → không sự kiện, pickle, metadata đạt yêu cầu DB, worker ghi chẩn đoán và không rò thông điệp/`sk-…`, làm sạch chuỗi độc hại). Cùng 14 file mục tiêu khác: **425 passed** (môi trường ACL siết chặt); Ruff và compileall sạch. Không chạy full suite.

**Cần chạy lại Case A: CÓ** (adapter đã đổi). Mọi bước Gemini trước `finish` (OCR, truy xuất…) đã hoạt động ở lần 1, nhưng chưa có bằng chứng cho query/screening/reasoning vì ledger không ghi chúng.

### 10.10 Live Case A2: review `queued` — cơ chế đã xác minh, nguyên nhân phía provider INCONCLUSIVE

**Kết quả live (`live_A2.json`):** `worker_exit=0`, `status=queued`, `error_code=null`, 24 giây, chỉ `ocr/gemini` 1, không retrieval, không `llm_generation`, `pipeline_diagnostics=[]`, runner dừng (`stopped_here`).

**Vì sao `queued` (VERIFIED bằng mã + tái hiện trên DB thật, không Gemini):**
- `max_attempts` của job được **API** đóng dấu lúc tạo review (`ReviewSettings.max_attempts` của tiến trình API, mặc định 3). Runner chỉ đặt `REVIEW_MAX_ATTEMPTS=1` cho **worker**, nên job vẫn `max_attempts=3`.
- Khi worker gặp lỗi có thể retry (`TransientAIError`, `TimeoutError`, `httpx.TransportError`), nó gọi `retry_review_job`; vì `attempt_count (1) < max_attempts (3)` DB chuyển job sang `retry_wait` và review về `queued`. Với `max_attempts=1` cùng lỗi trở thành `failed` cuối cùng.
- `worker_exit=0` chỉ nghĩa "một chu kỳ worker đã kết thúc"; nó **không** nói review thành công, thất bại hay xong. Runner dừng sau đúng một lần gọi worker nên nhìn thấy `queued`. Một lần gọi worker nữa sẽ lặp lại OCR trả phí (tối đa 3 lần): đó là rủi ro chi phí mà cấu hình đã định tránh.
- Tái hiện (`--verify-provenance`, stub ném `TransientAIError` theo đúng ánh xạ của `extraction_adapter` cho `OcrProviderError(retryable=True)`): job `max_attempts=3` → review `queued`, job `retry_wait 1/3`; job `max_attempts=1` → review `failed`, job `failed 1/1`, `PIPELINE_ERROR`.

**Vì sao chỉ có một OCR call và không có `llm_generation`:** phù hợp với lỗi có thể retry xảy ra ngay ở bước OCR (một attempt do `GEMINI_OCR_MAX_ATTEMPTS=1`) nên pipeline dừng trước truy xuất và trước `llm_generation`. **Nguyên nhân phía provider (rate limit, quota, timeout, 5xx, mô hình...) INCONCLUSIVE**: ánh xạ `raise TransientAIError(...) from None` làm mất `OcrProviderError.category`, child trả `TRANSIENT` không kèm gì, và nhánh retry của worker không ghi log. Không có bằng chứng để quy cho Gemini, child, provenance hay timeout parent (24 giây ≪ 600 giây).

**Phân loại:** lỗi **runner/cấu hình** (hai process không dùng chung giới hạn review, và runner không đọc trạng thái job) + **thiếu chẩn đoán ở worker**. Chưa có bằng chứng về lỗi provider.

**Đã sửa (nhỏ):**
- `scripts/mvp_real_ai_e2e.py`: một bộ `REVIEW_LIMITS` dùng chung cho API và worker (`REVIEW_MAX_ATTEMPTS=1`, timeout 600, lease 1300, nhãn corpus); sau mỗi lần chạy đọc trạng thái job (`job_status`, `attempt_count`, `max_attempts`, `last_error_code`, `retry_in_seconds`) và `terminal_verdict`: chỉ `completed`/`needs_attention` kèm `worker_exit=0` mới là chấp nhận; `queued`/`running` là **không terminal**, không bao giờ báo PASS và runner không gọi worker lần nữa.
- `app/workers/failure_diagnostics.py`: ghi thêm `category` (mã phân loại lỗi provider dạng `[a-z_]`, ví dụ `provider_rate_limited`) và cờ `retryable`; dữ liệu vẫn được làm sạch bằng mẫu nghiêm ngặt.
- `app/workers/bounded_ai.py`: child gửi chẩn đoán cả cho `TRANSIENT` và `LLM_TIMEOUT`; parent gắn dữ liệu đã làm sạch vào exception. **Giao thức đóng child→parent chỉ nhận thêm đúng khóa `diagnostic` trên thông điệp `error`** (mọi khóa khác vẫn là vi phạm giao thức). *Lỗi tự gây trong lượt trước đã được sửa ở đây:* việc thêm `diagnostic` vào thông điệp lỗi của child ở mục 10.9 khiến giao thức đóng từ chối mọi lỗi của child (phát hiện qua 2 test bounded-process, đã sửa và có test).
- `app/workers/contracts.py`: nhánh retry ghi `PIPELINE_DIAGNOSTIC` (pha `retry`) nên lần sau sẽ thấy `category`.

**Hồi quy:** `test_retry_wait_and_terminal_state.py` (10 test: category sống sót qua ánh xạ transient, `clean` bỏ category độc hại, nhánh retry ghi log và yêu cầu retry có giới hạn, API và worker dùng chung giới hạn, `queued`/`running`/`None` không phải PASS, `worker_exit=0` không biến `failed` thành PASS, giao thức đóng). Cùng các file mục tiêu khác: 457 passed + 186 passed khi chạy lại hai file bị ảnh hưởng (môi trường ACL siết chặt); Ruff và compileall sạch. Không chạy full suite.

**Cần chạy lại Case A: CÓ** (A2 chưa cho biết lỗi OCR thật và đã dùng 1 request OCR). Lần sau, nếu OCR retryable lỗi, review sẽ `failed` ngay (không retry, không tốn thêm) và `pipeline_diagnostics` sẽ ghi `category` của lỗi provider.

### 10.11 Case A3 và Case B: PASS kỹ thuật; vì sao Case B chưa hữu ích về chất lượng rủi ro

**Kết quả live:** A3 `needs_attention`, 2 finding, 0 tham chiếu; B `needs_attention`, 3 finding (`rent_and_fees` quote *uncertain*, `other` *uncertain*, `other` *verified*), toàn bộ `informational`, `overall_risk=undetermined`, 0 `legal_references`, `input_quality=degraded`, 7 overall limitations, job `succeeded 1/1`. Ledger đủ: `ocr`, `retrieval`, `llm_generation`, `backend_validation`.

**Tái hiện không Gemini (`test_case_b_risk_clauses.py`, AI core + Report Bridge + validation backend thật, mô hình giả "hoàn hảo" chọn đúng 5 câu rủi ro):**

| # | Điều khoản Case B | Mong đợi (pipeline cho mô hình hoàn hảo) | Kết quả mô hình hoàn hảo | Live B |
|---|---|---|---|---|
| 1 | Điều 2: không hoàn cọc mọi trường hợp | finding `deposit`, quote verified | **có**, `deposit`, verified | **không thấy finding `deposit`** |
| 2 | Điều 3: tăng giá không báo trước | `rent_and_fees` | có, quote *uncertain* | có, *uncertain* |
| 3 | Điều 4: đơn phương chấm dứt không báo trước | cùng finding điều 4 | có (gộp với #4), *uncertain* | có (`other`, *uncertain*) |
| 4 | Điều 4: phạt sáu tháng tiền thuê | cùng finding điều 4 | có (`compensation` + `termination` → `other`) | (gộp) |
| 5 | Điều 5: chủ nhà vào phòng khi vắng mặt | `other` (privacy) | có, verified | có (`other`, verified) |

Kết luận từ tái hiện: pipeline **giữ đủ cả 5 rủi ro khi mô hình chọn đúng** (4 finding vì #3 và #4 cùng một điều). Live B thiếu **đúng finding Điều 2 (đặt cọc)**.

**Variant mô hình trích dẫn Điều 2 không đúng nguyên văn** (nguồn bị từ chối `AI_RISK_ITEM_REJECTED`): ra đúng hình dạng live (3 finding cùng loại, **7** overall limitations, thêm dòng "1 điều khoản chưa được sàng lọc đầy đủ" và cờ kiểm tra). Mô hình hoàn hảo cho 6 limitations. Đây là bằng chứng gián tiếp rằng live có ≥1 điều khoản "chưa sàng lọc đầy đủ", **nhưng không chứng minh nguyên nhân**: bỏ sót của mô hình, trích sai nguyên văn, hoặc OCR đổi chữ đều cho cùng hình dạng. **Root cause việc mất finding Điều 2: INCONCLUSIVE.** Không có lỗi pipeline nào được chứng minh (không mất, không hạ mức ở bước nào khi mô hình chọn đúng).

**Phân biệt các khả năng:**
- *Không phát hiện điều khoản / có phát hiện nhưng bị loại*: cả hai khả dĩ cho Điều 2; không phân biệt được từ `live_B.json`. Điểm mù của chính pipeline: điều khoản có rủi ro bị loại **không có finding riêng**, chỉ được nhắc ở mức tổng ("N điều khoản chưa sàng lọc đầy đủ"), không nói điều khoản nào.
- *Thiếu evidence pháp luật*: có, 100% (xem 10.4); điều này chỉ làm finding không có tham chiếu, **không** làm mất finding.
- *Severity cao bị policy hạ*: **không có hạ**; AI core không chấm điểm. `attention_level` chỉ có `clarify_before_signing` / `human_review_needed`, Report Bridge ánh xạ cả hai thành `informational` và overall `undetermined` ("any graded mapping is an owner decision"). Đây là quyết định sản phẩm, không phải lỗi.
- *OCR làm mất thông tin*: không có bằng chứng; OCR của B ghi nhận đủ 3 finding trên đúng các điều 3–5.
- `input_quality=degraded`: **VERIFIED**, do dòng tiêu đề trước "Điều 1" (`analysed_completely` yêu cầu điều đầu ở block 0 offset 0). Test: cùng hợp đồng **không có tiêu đề** → `acceptable`, status `completed`. Mọi hợp đồng thật có tiêu đề/thông tin hai bên trước Điều 1 sẽ luôn `needs_attention`.
- `quote_status=uncertain` ở 2/4 finding: quy tắc đơn vị-câu của `verify_quote` ("quote phải là trọn một đơn vị phát biểu"); dùng riêng câu rủi ro thay cho cả điều khoản cũng chỉ cải thiện một phần (3/5 vẫn *uncertain*). Văn bản vẫn nguyên văn (`appears_verbatim`). Không đổi.

**Ranh giới được giữ & pin bằng test:** rủi ro dựa trên nội dung hợp đồng được hiển thị; mọi finding mang `UNVERIFIED_BASIS`; không `legal_references`; không có tên văn bản pháp luật nào được sinh ra; Điều 2 bị loại → báo cáo vẫn nói chưa sàng lọc đầy đủ; severity không được nâng.

**Đã sửa (nhỏ, kỹ thuật):** `scripts/mvp_real_ai_e2e.py` ghi thêm `limitation_codes` (các mã cờ liệt kê cố định như `AI_RISK_ITEM_REJECTED`, `ISSUE_ANCHOR_ONLY_IN_TITLE` mà báo cáo đã in trong limitations; không kèm văn bản) để lần live sau biết cờ nào gây "chưa sàng lọc đầy đủ". Không sửa pipeline/policy/citation/migration/corpus.

**Test:** `test_case_b_risk_clauses.py` (9 test: 5 rủi ro vào báo cáo, quote nguyên văn cho từng câu, không chấm điểm/không trích dẫn, tiêu đề → degraded và không tiêu đề → completed, trích sai nguyên văn → không bịa và có công bố, 7 limitations), `test_mvp_real_ai_e2e_tools.py` (+1). Cùng AI core (screening, presentation, Gemini risk selection/reasoning, Legal RAG MVP), bridge, policy, adapter: **410 passed, 6 skipped** (môi trường ACL siết chặt); Ruff, compileall sạch. Không chạy full suite, không gọi Gemini.

**Quyết định sản phẩm còn thiếu (owner):**
1. **Hiển thị điều khoản bị loại**: một điều khoản có tín hiệu rủi ro nhưng bị loại/chưa sàng lọc hiện không có finding; cần finding "điều khoản này chưa được sàng lọc đầy đủ — hãy đọc kỹ" gắn nguyên văn điều khoản (không phán xét).
2. **Xếp mức ưu tiên dựa trên nội dung hợp đồng** (không phải kết luận pháp luật): ví dụ ánh xạ `risk_type` (`deposit_terms`, `termination_exit`, `penalty_or_compensation`, `entry_privacy`, `price_change`) sang nhãn "nên hỏi lại ưu tiên" thay cho `informational` đồng loạt.
3. **Tiền sảnh hợp đồng** (tiêu đề, thông tin hai bên) có được coi là phần đã phân tích hay không, để `completed` đạt được.
4. **Quy tắc `uncertain` của quote** và việc có nên hiển thị cả điều khoản hay chỉ câu rủi ro.
5. Citation đã xác minh (mục 10.4).

**Bước nhỏ nhất để Case B hữu ích cho người thuê trọ:** quyết định (1): thêm finding cho điều khoản có tín hiệu rủi ro nhưng bị loại, kèm nguyên văn và câu "chưa được sàng lọc đầy đủ, hãy đọc kỹ/hỏi lại". Cần chạy lại Case B để xem `limitation_codes` xác định Điều 2 bị bỏ sót hay bị từ chối; không cần chạy lại trước khi owner quyết định.

## 11. Coverage Ledger v1.1 (2026-11-07, VERIFIED_LOCAL, synthetic, không Gemini)

Report `schema_version` 1.1 thêm `coverage` (trạng thái sàng lọc từng điều khoản đã trích, nằm trong artifact có digest).
Case B: Điều 2 (đặt cọc) hiển thị `risk_rejected` / `incomplete` / `items_rejected` thay vì biến mất. Bật bằng
`REVIEW_SCHEMA_VERSION=1.1` **sau** worker tương thích và migration 0019; mặc định vẫn 1.0. Thứ tự, rollback và kiểm
chứng: [COVERAGE_LEDGER_DEPLOYMENT.md](COVERAGE_LEDGER_DEPLOYMENT.md). Chưa áp dụng Cloud, chưa chạy với model thật.
