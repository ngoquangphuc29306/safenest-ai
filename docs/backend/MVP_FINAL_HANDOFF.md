# Backend MVP — bảng nghiệm thu và bàn giao cuối vòng local

> Cập nhật sau audit: [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md) mô tả protocol v2,
> scratch recovery và media ID; các số 548/70 và 0001–0009 bên dưới là checkpoint lịch sử.

Ngày 2026-10-29, worktree `backend-mvp-dev`, nhánh `feat/backend-mvp-completion-dev`, nền
`4019ddb`. Chưa commit/push/PR mới; không thay cloud, migration cũ hoặc các file local bảo vệ.
Đây là **integration-ready cho prototype LOCAL có điều kiện**, không phải Backend MVP 100%.
Vòng audit mới: **548 pytest + 70 assertion local**; [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md)
ghi OCR adapter, logical restore, examples/OpenAPI và [phân nhóm commit](MVP_COMMIT_PLAN.md).

## Bảy module và phạm vi nghiệm thu

DONE = code + test + bằng chứng đạt yêu cầu cụ thể; PARTIAL = đã triển khai nhưng chưa đủ
nghiệm thu toàn module; BLOCKED = cần quyết định/quyền/dịch vụ; OUT OF SCOPE = ngoài scope.
Không đánh đồng một test đạt với toàn bộ module DONE.

| Module | Ưu tiên | Trạng thái module | Phần DONE có bằng chứng | Phần còn thiếu / người xác nhận |
| --- | --- | --- | --- | --- |
| Authentication / Authorization | P0 | PARTIAL | JWT qua Auth thật local; role database, IDOR/admin denial; private table/Storage denial, profile và role activation; mock auth failure coverage | Frontend/nhóm trưởng duyệt self-activation và admin provisioning; Google OAuth/deployed JWT/proxy chưa integration-test |
| Listings / Rooms | P0 | PARTIAL | Owner drafts/versions/submit, snapshots/public projection, media proxy/archive/contact; ba phòng test rent tie, ba sort, pagination và rent/deposit/area/district/amenities filters; SQL + HTTP local | Exact DTO/filter UI, media/archive/purge policy cần duyệt; chưa mọi tổ hợp sort/filter hoặc 10-user load/p95 |
| Landlord Verification | P0 | PARTIAL | Identity/rental tách biệt, private evidence, submit ba lần/reopen giữ count, badges chỉ boolean, admin read audit; SQL + HTTP local | Bucket/limits/retention/active-case/reviewer policy và purge chứng từ cần trưởng nhóm duyệt; chưa có production eKYC, không bảo đảm quyền sở hữu nhà |
| Admin Moderation | P0 | PARTIAL | Queue/snapshot/decision, emergency block độc lập visibility, verification decisions/audit; thiếu role hoặc self-review bị chặn | Reports có mặt ở mô tả admin P0 lẫn backlog P1, chưa chốt selection; không tự triển khai report management |
| Contract Review System | P0 | PARTIAL | Upload, owner list/detail/history, create/poll/delete, hashed idempotency, claim/lease/retry/fence, bounded child + workspace cleanup, source/derived deletion; local mock và real services | Recovery mới chỉ offline local; backup restore/tombstone drill, shared inventory/rate counter, purge policy còn thiếu; cloud không triển khai |
| AI Integration Adapter | P0 interface | PARTIAL | D-15 ba tầng Pydantic/JSON Schema, deterministic MOCK ghi rõ không pháp lý, Gemini OCR/PyMuPDF bridge, schema/timeout/retry tests | Actual provider/RAG/LLM/semantic assessment/nguồn luật và evaluation 20–30 hợp đồng cần AI; legacy persistence không có durable journal và không nối vào worker |
| Legal Vector Corpus | P0 interface / schema draft | BLOCKED | SQL vector768/exact cosine/ACL/RLS/verified_active đã thử local; repository pin revision/pipeline và cap completeness | AI chốt revision/segmentation/chunking/hybrid/effective dates/corpus/legal review; trưởng nhóm giải quyết trùng D-16 và cho phép rollout draft |

P1 chưa được chọn (booking, ratings/reviews của phòng, reports, estimator, near-school/map)
là **OUT OF SCOPE của lượt triển khai**; không biến chúng thành DONE hoặc tự chọn thay nhóm.
P2 payments/escrow/chat/native app/flood prediction là OUT OF SCOPE. Review hợp đồng P0
khác tính năng đánh giá phòng P1. Nguồn đối chiếu: [PRD](../product/PRD.md),
[AC](../qa/ACCEPTANCE_CRITERIA.md), [Decision Log](../architecture/DECISION_LOG.md).

## Những gì mới trong lượt hoàn thiện

- Recovery pending upload có journal/lease/token, bounded retry và giữ nguyên ready/unknown
  cleanup conflicts; migration **0009**, không sửa 0001–0008. Chỉ offline local, không cron.
- Công cụ dry-run/apply, safety guards và test; mở rộng harness full Auth/PostgREST/Storage
  cho claim đồng thời, crash giữa Storage remove và DB finish, rerun và consistency.
- Ba fixture discovery riêng kiểm chứng multi-record pagination, ba sort/tie-break UUID,
  filters/null deposit, HTTP422/request_id và CORS/error expose headers.
- [Runbook recovery/backup](MVP_RECOVERY_RUNBOOK.md), bảng nghiệm thu này và cập nhật PR
  draft/changeset. Không thay API upload, không thêm endpoint giả hoặc dependency.
- VS Code **0 Problems do người dùng xác nhận** ở yêu cầu hiện tại. Không tự sửa file local
  bảo vệ hoặc quy kết từng diagnostics cũ khi không có message/source tương ứng.

Bằng chứng mới nhất và các giới hạn được ghi tại [MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md).

## Frontend: bắt đầu tích hợp

1. Dùng môi trường LOCAL tách biệt, migration tuần tự 0001–0009 chỉ phần chưa áp dụng.
   Vector draft 0003 không thuộc chuỗi deploy; không chạy lại migration hoặc seed cũ.
2. Lấy key/project local bằng cơ chế riêng, tạo tài khoản test qua Auth; không chèn auth.users
   trên hosted, không đưa credentials vào repo. Đặt flags/quota/bucket rõ ràng như handoff.
3. Chạy từ backend: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers`.
   Với env đã cấu hình trong terminal, dùng `PYTHON_DOTENV_DISABLED=1` để không nạp .env.
4. `/docs` và [OpenAPI artifact](../api/schemas/backend-mvp.openapi.json) là exact DTO hiện
   có; [handoff](MVP_FRONTEND_AI_HANDOFF.md) có bảng endpoint, payload listing/media/review,
   lỗi, Bearer token và pagination. Frontend không gửi owner/role/storage path/model.
5. CORS origin phải khớp, ví dụ `http://localhost:5173`; Bearer user access token, không dùng
   service key. API gửi JSON trừ multipart upload, binary content proxy không JSON.
6. `deposit_vnd=null` giữ nguyên null; draft/blocked/private không hiển thị. 202/replay200
   review và DELETE202 là async acceptance, không phải kết quả phân tích/xóa hoàn tất.
   Error envelope có request_id, Retry-After cho 429; chưa có tracing xuyên worker.

Danh sách cấu hình không chứa secrets nằm tại [backend/.env.example](../../backend/.env.example):

| Nhóm | Cấu hình cần thống nhất |
| --- | --- |
| App/Auth/Storage | APP_ENV, CORS_ORIGINS, SUPABASE_URL, public Auth key, service key server-only, SUPABASE_PRIVATE_BUCKET=contracts |
| Upload | PREAUTH_IP_*, UPLOAD_*, RATE_LIMIT_MAX_KEYS; dev một process |
| Review | MVP_REVIEW_API_ENABLED, REVIEW_CORPUS_VERSION, REVIEW_IP_*/USER_*, lease/attempt/deadline |
| Verification/media | MVP_VERIFICATION_API_ENABLED / MVP_LISTING_MEDIA_API_ENABLED, private buckets riêng, quota và concurrency từng scope |
| Worker | AI_WORKSPACE_ROOT absolute private, API/worker/recovery cùng root/account; AI_ADAPTER_FACTORY chỉ factory đã review |
| Real OCR/AI | GEMINI_API_KEY/MODEL và OCR bounds; không cần key AI cho MOCK; model/pipeline revision không để browser quyết định |

## AI: ranh giới hợp đồng đã duyệt và phần cần đối chiếu

**Đã duyệt:** D-15/AI contract §6/API §8.4–8.5 chốt tối đa 30 findings, không truncate,
regeneration tối đa một lần, vẫn sai thì failed/SCHEMA_VALIDATION_FAILED/report=null,
không lưu candidate lỗi và không yêu cầu user chia file vì LLM trả sai schema.
Không ghi quy tắc này thành quyết định đang mở.

**Đã tách lỗi trong code:** chỉ candidate không hợp lệ mới được regeneration; ValidationError
từ trusted resolver/report assembly thành PIPELINE_ERROR, không dùng regeneration để sửa
metadata hạ tầng. Unit test kiểm tra nguồn sai corpus và metadata resolver lỗi.

**Cần AI/Backend xác nhận:** adapter thực tế phải tuân thủ cờ regeneration và phản hồi sửa
schema; chốt mapping lỗi structured-output của provider trước khi candidate được trả về.
Chưa có test liên repo với adapter Gemini/RAG/LLM thực hoặc fixture
do AI cung cấp. Timeout job retry khác regeneration; không tăng chúng âm thầm.

CLI worker không có callback/webhook; job claim, finish/retry bằng RPC và GET polling/history
là đường tích hợp đã triển khai. Không khai báo callback endpoint hoàn thành. AIAdapter chỉ
sinh candidate + trusted extraction evidence, không tự ghi job/report vào DB; kết quả bị
fence nếu token cũ hoặc contract đã thu hồi. MOCK không có nguồn luật và luôn nói rõ giới hạn.

D-16 trên dev là Gemini Vision OCR, trong lịch sử embedding/AGENTS lại dùng cùng ID.
Giữ nguyên quyết định OCR; BKAI768 đã được người dùng chọn nhưng cần trưởng nhóm cấp ID
riêng và AI chốt revision/pipeline trước rollout vector. Không đổi tên model hay rewrite lịch sử.

## Điều kiện trước PR và nghiệm thu 100%

- Review [changeset](MVP_CHANGESET.md) và [PR body theo template](MVP_PR_DRAFT.md), tách commit
  theo nhóm nhưng mỗi commit phải import/test độc lập. Báo diff trước push/PR như yêu cầu;
  không stage ba tài liệu bảo vệ. Chưa tạo commit tự động trong lượt bàn giao.
- Trưởng nhóm/Frontend duyệt exact DTO/P items, role activation, reports scope, quotas,
  media/proof/archive/retention/admin policies. Feature gates không thay approval.
- AI cung cấp adapter thực + corpus verified/pipeline/version, fixture/evaluation và
  source/quote semantics; giữ mocks khi chưa có, không đánh dấu AI production DONE.
- App-only logical restore/tombstone local đã đạt; Ops vẫn phải nghiệm thu full project/Auth/
  independent ledger/provider data handling, deployed storage/RLS, shared
  counters/inventory, Linux locks/process termination và crash/power-loss behavior.
- CI GitHub của commit mới cần chạy đạt; benchmark/load và bộ acceptance còn thiếu phải có
  bằng chứng. Local unit + HTTP không chứng minh cloud/production hoặc toàn bộ MVP 100%.
