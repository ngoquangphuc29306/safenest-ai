# Bàn giao Backend MVP — prototype local, chưa nghiệm thu production

> Đồng bộ P0-A **2026-11-02**, nhánh `feat/backend-mvp-completion-dev`, source HEAD `ec9d104`.
> Có **53 operations / 43 paths**, report `1.0`, worker mặc định **v2 / `_no_references`**.
> [Final handoff](MVP_FINAL_HANDOFF.md) phân biệt kết quả kiểm thử P0-A, checkpoint cũ và blockers.
> Exact DTO/policy prototype chưa tự được duyệt. Không commit/push hoặc thay PR trong lượt P0-A.

Lịch sử: vòng 2026-10-29 trên nền dev `4019ddb` có 548 pytest/70 assertions và chain đến 0009;
[MVP_IMPLEMENTATION](MVP_IMPLEMENTATION.md), [MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md)
và [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md) giữ bằng chứng theo thời điểm đó. Các số này không là
kết quả chạy mới của P0-A. Sáu tài liệu local được bảo vệ ở repo gốc/worktree không bị sửa.

## Phần baseline và phần cần duyệt

Baseline: endpoint/account role/ownership, immutable listing versions, ba luồng xác minh
độc lập, private contracts, job queue, xóa chặn đọc ngay, và D-15 schema ba tầng.
Code triển khai các nguyên tắc đó; **exact DTO, replay 200, UUID-v4 key, lịch sử/phân trang,
profile role activation, media proxy/archive, bucket và quota mới vẫn là lựa chọn prototype**.
Việc có code/test không tự phê duyệt các điểm P trong [review proposal](../api/REVIEW_API_PROPOSAL.md).

Các API review, verification và media mặc định tắt. Mở cờ không thay thế việc phê duyệt,
áp dụng migration hay chuẩn bị bucket. Thiếu cấu hình bắt buộc khi bật thì startup thất bại;
API chưa bật trả `503 / FEATURE_NOT_ENABLED`. Đừng dùng cấu hình cloud cho bộ thử local.

| Scope | Flag mặc định | Cấu hình phải chọn rõ khi bật |
| --- | --- | --- |
| Contract metadata/history/review/deletion | `MVP_REVIEW_API_ENABLED=false` | `REVIEW_CORPUS_VERSION`; `REVIEW_IP_REQUESTS/IP_WINDOW_SECONDS`, `REVIEW_USER_REQUESTS/USER_WINDOW_SECONDS` đều dương |
| Identity/rental case, file content, badge | `MVP_VERIFICATION_API_ENABLED=false` | `VERIFICATION_PRIVATE_BUCKET`; IP/user requests và window dương trong scope `VERIFICATION_` |
| Owner media, public images | `MVP_LISTING_MEDIA_API_ENABLED=false` | `LISTING_MEDIA_PRIVATE_BUCKET`; IP/user requests và window dương trong scope `LISTING_MEDIA_` |

`POST /contracts` không phụ thuộc review gate. Account, listings, room list/detail và contact
giữ quy tắc Auth/role/owner/consent của chúng. Bucket contracts, verification và media phải
riêng biệt, private. Slot mặc định của verification/media là 1/user, 2/process, busy retry 2s;
đây là giá trị implementation, không tự chốt policy mới. Không sao chép quota upload sang review.
Một số router kiểm feature gate trước Auth; disabled endpoint không nhất thiết trả 401 trước 503.

## Frontend: xác thực và quy ước HTTP

Frontend đăng nhập bằng **Supabase Auth với anon/publishable key** và gửi
`Authorization: Bearer <access_token>` tới FastAPI. Không gửi service-role key; không gửi
owner/role từ form. Backend gọi Auth để xác minh user, sau đó đọc role từ database.
Supabase đảm nhận sign-up/sign-in/refresh/sign-out; không có API mật khẩu song song.
Admin chỉ được cấp bằng quy trình quản trị kiểm soát, không qua `POST /me/roles`.

Trong `/docs`, Authorize nhận access token; không điền mật khẩu hoặc key vào request upload.
Không chụp/chia sẻ token, không lưu trong log/tracking. CORS dùng danh sách origin cụ thể
qua `CORS_ORIGINS`, không cookie credentials/wildcard; expose `Retry-After` và `Location`.
Chạy local bằng `uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers`.
Limiter chỉ dev một process, restart/reload reset, không dùng chung nhiều instance.

Lỗi có dạng sau (request_id do backend tạo, không phải ID dữ liệu hoặc token):

```json
{"error":{"code":"RESOURCE_NOT_ACCESSIBLE","message":"The requested resource is unavailable.","request_id":"00000000-0000-4000-8000-000000000001","details":{}}}
```

`request_id` được tạo cho từng error response; hiện chưa có request→worker tracing xuyên suốt.
`details` hiện là `{}`, không chứa input/SQL/provider body hoặc validation lỗi từng trường.
Xem [runtime error codes](../api/API_CONTRACT.md#9-standard-http-status-codes); business review
error nằm trong polling JSON, khác lỗi HTTP. 401 có `WWW-Authenticate: Bearer`, 429 có positive `Retry-After`.

| HTTP | Ý nghĩa cho UI |
| --- | --- |
| 401 | Thiếu/sai user token; đăng nhập lại qua Auth |
| 403 | Danh tính hợp lệ nhưng thiếu role/quyền thao tác |
| 404 | Không tồn tại hoặc không thuộc quyền truy cập/công khai; không phân biệt để dò ID |
| 409 | State conflict, idempotency conflict hoặc upload chưa ready |
| 413 / 415 / 422 | Quá dung lượng / sai nội dung file / input không hợp lệ |
| 429 | Hiển thị chờ theo `Retry-After` số giây dương, không tự retry upload liên tục |
| 500 / 503 | Lỗi hệ thống/dependency, không chuyển thành danh sách rỗng hay kết quả AI giả |

`GET /health` vẫn hoạt động. UUID/timestamp theo OpenAPI; tiền VND là số nguyên,
không đổi `deposit_vnd=null` thành 0. `area_m2` có thể là chuỗi decimal JSON theo Pydantic.

## Nhóm endpoint và DTO

Prefix tất cả endpoint bên dưới là `/api/v1`. Schema chính xác nằm trong `/docs` hoặc
[OpenAPI snapshot](../api/schemas/backend-mvp.openapi.json), không tự suy tên trường.
`GET /health` ở root, ngoài prefix, không kiểm database/worker readiness.

Đối chiếu router/service và artifact tại `ec9d104`:

| Nhóm source router | Operations | Request DTO chính | Response DTO chính |
| --- | --- | --- | --- |
| Accounts | 3 | `ProfilePatch`, `RoleActivation` | `Profile` |
| Public room discovery | 2 | `RoomFilters` query, listing UUID | `RoomPage`, `Room` |
| Contact | 1 | listing UUID, bearer | `ContactResponse` |
| Landlord listings + admin moderation | 15 | `ListingDraft`, `ListingPatch`, `ModerationDecision`, `AdminReason` | `ManagedListing`, `ListingPage`, `VersionPage`, `ManagedVersion`, `ModerationQueue`; decisions/archive 204 no body |
| Verification + public badges | 18 | path UUIDs/admin query `type`; `VerificationDecision`, `ReopenVerification`; multipart `file` | `VerificationCase`, `VerificationPage`, `UploadedFile`, `PublicVerification`; content bytes |
| Listing media | 5 | path UUIDs, pagination; multipart `file` | `UploadedFile`, `OwnerMediaPage`, `PublicImagePage`; content bytes |
| Contract upload | 1 | multipart `file` | `ContractCreated`, HTTP 201 |
| Contract review/history/deletion | 7 | explicit `{}` + UUID-v4 key; path UUIDs/pagination | `ReviewAccepted`, `ContractReviewResponse`, `ContractPage`, `ReviewPage`, `DeletionAccepted`, `DeletionResponse` |
| Health | 1 | Không | `{"status":"ok"}` |

Tổng 53 operations trên 43 paths, không tính `/docs` hoặc `/openapi.json` là business API.
Models và response MIME/status chính xác ở artifact; có endpoint không đồng nghĩa mọi tổ hợp
quyền/DB/provider/browser đã nghiệm thu. Không thêm endpoint trong đợt đồng bộ tài liệu.

| Nhóm | Endpoint đã có trong code | Quy tắc chính |
| --- | --- | --- |
| Account | GET/PATCH `/me`, POST `/me/roles` | Chỉ profile của mình; role body chỉ tenant/landlord, extra fields bị từ chối |
| Phòng public | GET `/rooms`, `/rooms/{listing_id}` | Giữ API cũ, current approved + visible + không admin block; không phone/địa chỉ chi tiết/tọa độ |
| Liên hệ | GET `/rooms/{listing_id}/contact` | Cần Auth, current public + consent; 20 lượt đủ điều kiện/account/giờ theo baseline; lookup lỗi không tính |
| Chủ trọ | GET/POST `/landlord/listings`, GET/DELETE `/{id}` | Kiểm tra landlord/owner; DELETE là archive, không xóa vật lý hoặc xóa audit |
| Phiên bản | GET/POST `/landlord/listings/{id}/versions`, PATCH `/{id}/versions/{vid}`, POST `/{id}/versions/{vid}/submit` | GET phân trang newest first; chỉ draft sửa nội dung/ảnh/phí; gửi version mới khi snapshot cũ bất biến |
| Hiển thị | POST `/landlord/listings/{id}/hide` hoặc `/show` | Không xóa admin block, không tự publish bản chưa approved |
| Admin tin | GET `/admin/listing-versions`, GET `/{vid}`, POST `/{vid}/moderation` | `approved/rejected/needs_more_info`; non-approve có reason; 204 khi quyết định thành công |
| Admin block | POST `/admin/listings/{id}/emergency-hide` hoặc `/emergency-unhide` | Body `{"reason":"..."}`, audit; unhide không tự thay landlord visibility |
| Identity | POST/GET `/landlord/verification-cases`, GET `/{case_id}`, POST `/{case_id}/documents`, POST `/{case_id}/submit` | Không nhận owner/status/count; đúng case của người dùng |
| Rental evidence | Các endpoint tương đương dưới `/landlord/listings/{listing_id}/verification-cases` | Luôn xác minh cả listing ID lẫn case ID và owner |
| Admin evidence | GET `/admin/verification-cases?type=identity&status=pending`, GET `/{id}?type=...`, POST `/{id}/decision?type=...`, POST `/{id}/reopen?type=...` | Type bắt buộc; decision có reason khi cần; không reset count |
| Evidence content | GET `.../verification-cases/{case}/documents/{file}/content` cho chủ trọ; admin path tương ứng thêm `?type=...` | Proxy bytes private, no-store/nosniff, filename server cố định; admin read có audit |
| Badge public | GET `/rooms/{id}/verification` | Hai boolean identity/rental, không trả hồ sơ/chứng từ/ghi chú |
| Ảnh upload | POST `/landlord/listings/{id}/media` | Multipart `file`, JPEG/PNG thực, tối đa 5 MiB — **đề xuất** |
| Ảnh preview | GET `/landlord/listings/{id}/media/{media_id}/content` | Chủ sở hữu; media UUID khác UUID của ảnh trong snapshot |
| Ảnh public | GET `/rooms/{id}/images`, GET `/rooms/{id}/images/{image_id}/content` | Chỉ assets ready gắn đúng current public version; URL tương đối API, không public Storage URL |
| Contracts | POST `/contracts`, GET `/contracts`, GET `/contracts/{id}`, DELETE `/contracts/{id}` | Upload cũ giữ nguyên; reads/history/deletion nằm dưới review feature gate |
| Review | POST `/contracts/{id}/reviews`, GET `/reviews/{review_id}`, GET `/contracts/{id}/reviews` | Async và owner-only; status/report chung một GET |
| Deletion polling | GET `/deletion-requests/{id}` | 202 chỉ là đã nhận; completed sau cleanup thành công, failed cần vận hành xử lý |

Owner/admin lists dùng `limit=20` mặc định, 1–100; offset 0–10000; `has_more` bằng đọc
thêm một hàng, thứ tự timestamp+UUID ổn định. Owner listing list trả cards không chứa
snapshots; detail chứa 10 versions mới nhất + `versions_has_more`. GET `/{id}/versions`
phân trang theo version_number giảm dần; đây là exact DTO prototype mới cần duyệt.
Legacy ảnh demo chỉ là metadata: không có asset ready thì API ảnh riêng không phát nội dung.

Ví dụ tạo listing (dữ liệu giả, `owner_id` không được nhận):

```json
{"title":"[DEMO] Room","address_line":"[DEMO] private address","province":"[DEMO] Province","rent_vnd":3000000,"deposit_vnd":null,"area_m2":"20.50","availability":"available","images":[],"costs":[{"cost_type":"water","disclosure_status":"unknown","amount_vnd":null}]}
```

Upload media trước, lấy `file_id` làm `media_id` trong PATCH draft, ví dụ
`{"images":[{"media_id":"00000000-0000-4000-8000-000000000002","display_order":0,"alt_text":"[DEMO]"}]}`.
Server từ chối media của listing khác hoặc chưa ready. Gỡ ảnh khỏi draft không xóa bytes của
snapshot đã nộp. Archive giữ ảnh/audit; chính sách purge tin/media vẫn chờ nhóm chốt.

Verification dùng private bucket khác contracts và ảnh; PDF/JPEG/PNG thực, tối đa
20 MiB/file, tối đa 30 metadata documents/case — **giới hạn file mới là đề xuất**.
Draft/needs_more_info mới upload; submit cần file ready **mới cho lần nộp tiếp theo**, không
có file pending, tối đa ba lần. Reopen giữ count; count=3 thì không được nộp lần 4.
`verified` vẫn là active case để tránh nhiều chứng nhận đang hiệu lực. Sau rejected/cancelled,
new case là case mới; policy tái nộp mới cần nhóm review. Reviewer không tự duyệt case của mình.
Listing moderation `needs_more_info` hiện được ghi là decision/audit với snapshot `rejected`;
chủ trọ tạo version mới. Không PATCH bản pending/approved/rejected để bổ sung nội dung.

## Review: thử và tích hợp

POST body bắt buộc `{}`, `Content-Type: application/json`, `Idempotency-Key` là UUID v4
mới cho mỗi ý định phân tích. Retry cùng thao tác dùng lại key; không thay key khi timeout.
Mới tạo trả 202; replay 200, cùng review ID; response gồm `review_id`, `contract_id`,
`status`, `status_url`; `Location=status_url`. Đây là exact HTTP prototype cần duyệt.
Không gửi model/corpus/owner/Storage path từ browser.

`ContractCreated` chỉ có `contract_id`, `original_filename`, `detected_content_type`,
`size_bytes`, `deletion_status`, `created_at`. `upload_status=ready` là metadata nội bộ,
không phải trường HTTP response. GET contract không trả bytes/raw OCR hoặc download URL.
GET `/contracts/{id}/reviews` trả `ReviewPage`, GET `/contracts` trả `ContractPage`;
admin role không tự cấp quyền đọc hợp đồng/report của user khác.

Poll GET status_url; chưa có callback/webhook. Tôn trọng backoff UI được nhóm chọn, không
spam polling. `queued/processing/cancelled/failed` có report null; unreadable needs_attention
có `DOCUMENT_UNREADABLE`, report null; degraded usable needs_attention có report.
Failed schema sau một regeneration là `SCHEMA_VALIDATION_FAILED`, không lưu candidate lỗi.
Không tự yêu cầu user chia file chỉ vì LLM trả sai schema.

DELETE contract trả 202 + deletion ID/status URL. Reads và tạo review bị chặn ngay bằng
404 sau acceptance. Không hiển thị “đã xóa hoàn toàn” khi mới nhận 202. Idempotency keys
lưu hash, chưa tự expire (đảm bảo ít nhất 24h); ledger UUID/owner/state tối thiểu còn lại.

## AI: giao diện hiện có và giới hạn

Runtime: `app/schemas/reviews.py`; artifact chia sẻ:
[contract_review-1.0.json](../ai/schemas/contract_review-1.0.json). Test kiểm tra artifact
khớp runtime; không dùng JSON mẫu làm kết quả AI thật.

Report schema 1.1 (Coverage Ledger, chưa bật mặc định): đọc `report.schema_version`; với `1.1` có thêm `report.coverage` mô tả trạng thái sàng lọc của từng điều khoản đã tách (không phải xác minh pháp lý, không khẳng định OCR đọc đủ). Hợp đồng: [contract_review-1.1.json](../ai/schemas/contract_review-1.1.json), [API contract §8.4a](../api/API_CONTRACT.md).

- `AIAdapter.analyze(context, regeneration=False)` trả `PipelineOutput(candidate, evidence)`.
- Context chứa IDs do server tạo, corpus server pin, source bytes/type, deadline và work_dir.
  Đây là dữ liệu private trong RAM, không ghi log/telemetry.
- Candidate chỉ theo `LLMCandidateReport`, không được tạo review/finding IDs, trạng thái,
  quote_status hay tự cấp nguồn pháp luật. Evidence do extraction tin cậy tạo, tách khỏi LLM.
- Nhóm AI dùng `ExtractionOrchestrator.extract` của dev và bridge `extraction_evidence`;
  các trang có uncertainty không được xác minh quote chỉ vì text match. Không gọi persistence
  helper `ContractExtractionService` từ adapter: đường này chưa có journal/lease cho artifact.
- Có `ExtractionReviewAdapter` + `GeminiExtractorFactory` giữ nguyên orchestrator. Bounded
  session dùng lại cache OCR trong regeneration, không upload artifact thứ hai. Legacy
  persistence bị chặn trước IO khi review flag bật; không sửa thuật toán OCR/Gemini.
  Wiring và trách nhiệm chi tiết: [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md).
- Worker xác minh quote bằng NFC + khoảng trắng và exact text; tìm không ra là uncertain,
  còn kiểm complete context/token/numeric/negation coverage, không dùng substring hoặc fuzzy
  match đơn thuần để verified. Chưa có pipeline chứng minh absent để gán unavailable.
  Candidate prose có lớp admission cho legal claims trước report assembly/persistence.
  Đây là guard hữu hạn có regression, không chứng minh semantics/pháp luật tuyệt đối đúng.
- Backend resolver được inject qua `ContractWorker(..., resolve_references=...)`, chỉ trả
  nguồn verified-active đúng corpus. CLI hiện mặc định **không có nguồn**, không bịa trích dẫn.
  Wiring resolver/encoder/hybrid chỉ thực hiện sau khi AI chốt pipeline.
- Regeneration nhiều nhất một lần; không truncate findings. Job retries bounded, khác với
  regeneration schema. Không persistence hoặc ghi DB lifecycle từ adapter; worker token/lease
  quyết định kết quả nào được chấp nhận. SDK timeout DB 10s/Storage 20s, prototype lease 180s,
  AI deadline 60s, max job attempts 3; chưa phải SLA production.
  Parent-owned provenance được lưu qua instrumentation/ACK và migration 0014; report và
  accepted provenance được finish nguyên tử. B4-B1 isolated child + bounded ACK foundation
  không có nghĩa whole-lifecycle deadline đã đóng hoặc ACK repository mới đã nối vào worker.
- Mọi file tạm phải nằm trong context.work_dir. Có OS locks cha/con, watchdog khi cha chết,
  journal chỉ UUID/timestamp; cleanup sau success/timeout. Recovery stale 2h lúc worker startup.
  DELETE kiểm tra/dọn workspace cùng contract trước completion; active/unknown workspace chặn
  hoàn tất, không nhả an toàn giả. Tất cả worker trên một máy phải cùng account/temp root.
  Nếu service account không ghi được OS temp, cấu hình server-only `AI_WORKSPACE_ROOT`
  là absolute private directory kết thúc bằng `safenest-ai-workspaces`, dùng thống nhất cho
  worker/recovery/API cùng máy. Không đổi ACL hoặc tự chuyển root khi gặp PermissionError.
  Nhiều máy cần shared scratch inventory/tombstone và kiểm thử riêng; chưa hỗ trợ production.

Mock deterministic luôn ghi `[DEMO]`/`MOCK AI`, không OCR/RAG/LLM, risk undetermined.
Mock chuẩn trả `needs_attention`, degraded report, không có findings/citation thật.
Phase 1/B1/B2/Phase 2A/B3 là core/prototype riêng; production CLI chưa nối registry/resolver/v3.
Real AI DTO/runtime và BKAI-vs-Gemini corpus pipeline còn **BLOCKED — AI TEAM DEPENDENCY**.
Chạy worker có chủ đích, **chỉ sau setup Supabase LOCAL độc lập** và cấu hình loopback:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_contract_worker --allow-demo
```

Mặc định một cycle; thêm `--loop` để chờ đến Ctrl+C. Demo worker từ chối hostname cloud.
Real AI yêu cầu `--allow-real-ai` và `AI_ADAPTER_FACTORY=app.integrations.ai.<module>:<factory>`
đã review; không được bật trước privacy/provider/AI approval. Không có real pipeline mặc định.

Recovery local không dùng Supabase, dry run mặc định:

```powershell
.\.venv\Scripts\python.exe -m scripts.recover_ai_workspaces
```

`--apply` chỉ dọn workspace được nhận dạng, cũ hơn 2h, cả hai OS locks free. Không xóa thư mục
không nhận dạng hoặc đang chạy. Không in path/nội dung/ID tài khoản. Disk ACL, power-loss recovery,
backup/tombstone reconciliation, provider retention và expiry ngoại lệ vẫn phải nghiệm thu.

## Database và chạy kiểm thử an toàn

Chain Backend hiện có: **0001 → 0002 → 0003_contract_extractions → 0004_account_listing_api →
0005_contract_review_lifecycle → 0006 → 0007 → 0008 → 0009 → 0010 → 0011 → 0012 → 0013 → 0014**.
Đối chiếu catalog/schema và lịch sử migration trước, không chạy lại migration đã có.
`drafts/0003_legal_vector_corpus.sql` **không thuộc chuỗi này**, giữ DRAFT, không tự deploy.
Citation ledger Phase 2A/registry loader cũng là SQL draft, không tự promote hoặc bật worker v3.
`dev` có `0004_legal_rag_storage` / `0005_legal_rag_lexical_search` khác nghĩa với Backend. Trong nhánh tích hợp AI, hai tệp này được đổi tên (chỉ trong Git, SQL không đổi) thành `0015_legal_rag_storage` / `0016_legal_rag_lexical_search` (xem `backend/migrations/README.md`); lịch sử thực thi trên DB vẫn **UNVERIFIED**.
**BLOCKED — TEAM SCHEMA APPROVAL** (đối chiếu lịch sử/checksum) trước combined-dev deployment. Phúc/Lead/DB owner phải
chốt per-target filename/checksum/history; danh sách trên không phải phép chạy lại SQL trên shared dev.
Không sửa/chạy lại migration cũ để cài prototype. Database owner thực hiện DDL sau review;
app startup không tự migrate. Không dùng bootstrap Auth tối giản hoặc smoke trên hosted.

Kiểm thử có mock từ `backend`, không `.env` hoặc dịch vụ từ xa:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

SQL smoke cần **fresh named disposable local DB** và `safenest.test_environment=disposable_local`,
psql `ON_ERROR_STOP=1`, kiểm tra exit code. Các smoke 0004–0007 không dành cho database có dữ liệu.
Rollback/post-check phải thấy fixture/probe roles bằng 0. Tool concurrency clone DB validation
rồi xóa đúng clone; fixture có commit liên phiên, không gọi đó là rollback.
Lệnh PowerShell đầy đủ: [MVP_LOCAL_VALIDATION](MVP_LOCAL_VALIDATION.md).

Checkpoint lịch sử 2026-10-29 có [70 assertion HTTP/local services và offline recovery](MVP_VALIDATION_STATUS.md),
548 pytest và SQL/process tests riêng. Upload PDF/JPEG/PNG, compensation, lease/token,
idempotency, private access và source/derived deletion đã được thử bằng dữ liệu giả.
Không suy ra cloud, actual Gemini/RAG/LLM hoặc toàn bộ production behavior đã đạt.

## Điều kiện trước bàn giao dùng dữ liệu thật

1. Trưởng nhóm/Frontend duyệt exact DTO/feature gates, activation/archive/media policies,
   privacy/retention/admin access và danh sách P1. Reports vừa xuất hiện ở P0 moderation vừa
   ở danh sách P1; chưa tự chọn thêm module reports khi chưa có scope xác nhận.
2. AI xác nhận revision BKAI 768, segmenter/version, chunking, corpus/effective dates/hybrid,
   resolver và semantic claims validation. D-16 đã bị dùng lại cho OCR trên dev; cần quyết định
   ID riêng cho embedding, không xóa OCR hoặc suy rằng BKAI là tên khác của Gemini.
3. Review giới hạn tài nguyên tin/pagination đã có; migration 0009 và công cụ recovery cho
   pending upload chỉ offline local, xem [runbook](MVP_RECOVERY_RUNBOOK.md). Legacy extraction
   persistence và cleanup_required không rõ nguồn gốc chưa tự recovery; purge/retention
   chứng từ và ảnh vẫn cần policy được duyệt.
4. Giữ và mở rộng full-service LOCAL tests đã đạt; bổ sung mọi tổ hợp filter/sort/load,
   network/proxy disconnect và Linux locks/process behavior bằng CI thực tế. Không dùng
   dữ liệu thật để thay cho fixture khi chưa phê duyệt.
5. Production: shared rate counter, shared scratch inventory, backup restore/tombstones,
   legal retention exceptions/provider data settings, alert/retry runbook. Chưa đánh dấu đạt.
6. Review diff/secrets và xin phép trước commit/push; không đưa sáu file local được bảo vệ
   ở repo gốc/worktree vào PR. Draft PR #4 đã tồn tại; tại checkpoint audit, HEAD `ec9d104`
   chưa có Backend CI run do conflict với dev, không phải bằng chứng Ubuntu PASS.

## Bàn giao vòng hoàn thiện

Ví dụ HTTP đã quan sát với dữ liệu giả, UUID/timestamp đã thay và không có token:
[backend-local.synthetic.json](../api/examples/backend-local.synthetic.json). Schema có test;
xem integration audit cho multipart/Bearer, decimal area, polling và lifecycle UI.

Xem [MVP_FINAL_HANDOFF](MVP_FINAL_HANDOFF.md) cho bảng trạng thái bảy module, P0/P1/P2,
cấu hình, quy tắc SCHEMA_VALIDATION_FAILED đã duyệt và các approval còn thiếu.
Chuỗi mới có **0009 sau 0008**, không sửa SQL cũ. API/OpenAPI không đổi bởi recovery:
đây là công cụ bảo trì offline, không endpoint cho Frontend. Lỗi ValidationError của trusted
resolver/report assembly được phân loại PIPELINE_ERROR, không regeneration như candidate LLM.

## Checkpoint lịch sử: integration audit 2026-10-29

Kết quả của vòng đó: **548 pytest**, **70 assertion local**, OCR adapter + app-only restore và
OpenAPI audit. Xem [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md) cho scope, bằng chứng,
legacy-mode guard và các blocker còn lại. Không suy ra Gemini/cloud/production đã đạt.
