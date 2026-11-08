# Backend MVP — bảng nghiệm thu và bàn giao cuối vòng local

> P0-A handoff synchronization, **2026-11-02**, source HEAD `ec9d104` trên
> `feat/backend-mvp-completion-dev`, worktree `backend-mvp-dev`. Không đổi API/code/SQL/flags,
> không commit/push/merge hoặc thay PR trong đợt này. Protected docs/audits/helpers giữ nguyên.

Backend có **53 operations trên 43 paths**, report version `1.0`, default worker **v2 /
`_no_references`**. Có thể chuẩn bị tích hợp FE bằng fake AI/local có điều kiện; chưa nghiệm thu
toàn bộ Backend MVP, real AI, Frontend E2E hoặc production. Chi tiết DTO/flags/HTTP tại
[MVP_FRONTEND_AI_HANDOFF](MVP_FRONTEND_AI_HANDOFF.md) và [OpenAPI](../api/schemas/backend-mvp.openapi.json).

Checkpoint 2026-10-29 trên nền `4019ddb` có **548 pytest / 70 local assertions**:
[MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md). Đó là lịch sử, không phải kết quả P0-A.
Các checkpoint provenance/B3/B4-B1 được phân biệt ở mục bằng chứng bên dưới; không cộng các tập chồng lặp.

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
| Contract Review System | P0 | PARTIAL | Upload, owner list/detail/history, create/poll/delete, hashed idempotency, v2 claim/lease/retry/execution fence, report/provenance atomic finish (0014), bounded child + workspace cleanup, source/derived deletion; local mock và real services | Whole-lifecycle bounds/Linux chưa đủ bằng chứng; recovery offline, restore chỉ app-only với selected bytes/tombstone; shared topology/retention policy và cloud chưa nghiệm thu |
| AI Integration Adapter | P0 interface | PARTIAL | D-15 ba tầng Pydantic/JSON Schema, deterministic MOCK ghi rõ không pháp lý, Gemini OCR/PyMuPDF bridge, schema/timeout/retry tests | Actual provider/RAG/LLM/semantic assessment/nguồn luật và evaluation 20–30 hợp đồng cần AI; legacy persistence không có durable journal và không nối vào worker |
| Legal Vector Corpus | P0 interface / schema draft | BLOCKED | SQL vector768/exact cosine/ACL/RLS/verified_active đã thử local; repository pin revision/pipeline và cap completeness | AI chốt revision/segmentation/chunking/hybrid/effective dates/corpus/legal review; trưởng nhóm giải quyết trùng D-16 và cho phép rollout draft |

P1 chưa được chọn (booking, ratings/reviews của phòng, reports, estimator, near-school/map)
là **OUT OF SCOPE của lượt triển khai**; không biến chúng thành DONE hoặc tự chọn thay nhóm.
P2 payments/escrow/chat/native app/flood prediction là OUT OF SCOPE. Review hợp đồng P0
khác tính năng đánh giá phòng P1. Nguồn đối chiếu: [PRD](../product/PRD.md),
[AC](../qa/ACCEPTANCE_CRITERIA.md), [Decision Log](../architecture/DECISION_LOG.md).

## Checkpoint lịch sử: vòng hoàn thiện 2026-10-29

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

[MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md) giữ bằng chứng của vòng đó;
không dùng chữ “đã chạy local” trong checkpoint cũ như một lượt kiểm thử P0-A mới.

## Bằng chứng và mức độ nghiệm thu

| Nguồn/checkpoint | Đã quan sát ở thời điểm đó | Giới hạn |
| --- | --- | --- |
| Provenance 0014 — [AI_PROVENANCE](AI_PROVENANCE.md) | 814 pytest; 29 SQL files; 102 HTTP regression assertions; 13 provenance checks ở lượt riêng | Historical local/fake provider; SQL files gồm bootstrap/smokes/draft, không phải 29 migrations; không cộng các tập |
| B3 — [TRUSTED_LEGAL_RESOLVER_B3](TRUSTED_LEGAL_RESOLVER_B3.md) | 1119 pytest; 116 synthetic full-stack protocol checks; owned cleanup | Test-driver finalization v3, không production ContractWorker v3; synthetic corpus/policy, không real AI |
| B4-B1 — [WORKER_SECURITY_FOUNDATION_B4_B1](WORKER_SECURITY_FOUNDATION_B4_B1.md) | Windows 1167 PASS/0 FAIL/0 SKIP, 1 warning; targeted 190 có chồng lặp; Docker ACK 19 checks | Checkpoint cũ, không kết quả chạy mới P0-A; không Ubuntu hoặc toàn lifecycle/v3 proof |

Không dùng Python CI thay SQL/services tests. CI của `ec9d104` chưa có run tại checkpoint audit:
PR #4 đang Draft/conflict với `dev`; CodeRabbit SKIPPED không phải Backend CI PASS. P0-A không
giải quyết conflict, chạy Git từ xa hoặc thay workflow/PR. Ubuntu vẫn chưa được nghiệm thu.

### P0-A: kết quả chạy mới ngày 2026-11-02

Source/test/SQL/schema giữ nguyên HEAD `ec9d104bc8697bc258bab751da4d1b84b7533949`;
chỉ bốn tài liệu bàn giao được chỉnh. Môi trường: Windows, Python 3.12.10 trong `.venv`;
dotenv tắt trước import, không kế thừa credentials của ứng dụng/provider. Kết quả sau đây
là lượt chạy mới, không sao chép checkpoint 1167 của B4-B1:

| Kiểm tra | Kết quả mới | Phạm vi |
| --- | --- | --- |
| Full pytest | **1167 PASS, 0 FAIL, 0 SKIP**, 1 warning | Fake adapters/process tests; không thay cho services/AI thật |
| Targeted regression | **147 PASS, 0 FAIL, 0 SKIP**, 1 warning | Lifecycle, worker, provenance, AI/OCR bridge, child authority, cancellation, recovery, OpenAPI; là tập con của full suite |
| Ruff / pip check | **PASS / PASS** | Không thêm hoặc đổi dependency |
| Compile / import | **185 files / 8 modules PASS** | Compile trong bộ nhớ; không gọi provider hoặc tạo Supabase client |
| Runtime OpenAPI | **PASS: 43 paths / 53 operations** | Khớp artifact tracked; report `1.0`, năm content routes binary |
| SQL local | **29 files PASS** | Bootstrap, Backend migrations 0001–0014, smokes đúng thứ tự lịch sử và vector draft/smoke trong DB validation riêng; thêm upgrade checks 0012/0014 |
| HTTP + local services | **103 assertions PASS** | Auth/JWT, PostgREST, private Storage, ownership/admin, upload, v2 mock worker, deletion/recovery; không cộng vào số pytest |
| Cleanup | **PASS** | Stack mới được dọn; container cũ được giữ nguyên ID; không còn container thuộc project mới |

Warning trong mỗi lượt pytest là Starlette/httpx TestClient deprecation; không tắt test hoặc
đổi dependency để che warning. Không có Ubuntu/GitHub Actions run mới trong đợt P0-A.

Services harness dùng project mới hoàn toàn, loopback/Docker local, synthetic Auth users và
private buckets riêng. Có actual Windows child spawn, mock report `needs_attention`, PDF text
extraction bằng PyMuPDF với mock candidate, hai worker tranh claim, idempotency 202/200/409,
lease expiry/stale token, deletion chặn đọc ngay, late worker bị fence và offline upload recovery.
Report/provenance SQL assertions thuộc smoke 0014; không coi tất cả 103 assertions là những
kiểm chứng độc lập về mọi tổ hợp provenance. Restore chỉ là logical app-only + selected bytes
và tombstone replay, không phải full Auth/Storage disaster recovery hay multi-host proof.

SQL fixtures có rollback/post-check theo từng smoke; Auth/Storage fixtures có commit để thử
HTTP thật rồi bị xóa cùng disposable stack. Không mô tả toàn bộ services fixtures là rollback.
Harness giữ nguyên assertions/runtime; chỉ chuyển output JSON ví dụ đã chuẩn hóa sang thư mục
ignored, giữ file ví dụ tracked nguyên hash. Không chạy citation/registry/v3 SQL drafts hoặc
promote vector draft, không bật resolver/v3, không gọi cloud hoặc AI thật.

Evidence mới nằm local tại `backend/tmp/p0-a-handoff-ec9d104/` (ignored): JUnit full/targeted,
process results, quality/OpenAPI, services assertion list, validation report và hash manifest.
Các artifacts này không là GitHub links hoặc tài liệu đã commit. Hash của 61 protected files
và 223 source/test/SQL/schema/example files được đối chiếu trước/sau; index không stage.
Chưa phát hiện runtime defect mới trong các ca vừa chạy; không suy rộng sang semantic AI,
whole-lifecycle bounds, Linux descendants hoặc các policy chưa được nhóm duyệt.

## Frontend: bắt đầu tích hợp

1. Dùng môi trường LOCAL tách biệt, Backend chain 0001–0014 theo tên đầy đủ trong
   [handoff](MVP_FRONTEND_AI_HANDOFF.md#database-và-chạy-kiểm-thử-an-toàn), chỉ phần chưa áp dụng.
   Vector/citation/registry drafts không thuộc production chain. Không chạy lại SQL/seed cũ.
   Collision Backend0004/0005 với Legal RAG0004/0005 trên dev còn chờ Phúc/Lead/DB owner;
   chưa có quyền tự renumber/reconcile hoặc coi hai schema compatible.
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
   Error envelope có UUID request_id cho mỗi lỗi, details rỗng, Retry-After cho 429;
   chưa có tracing xuyên worker. Gate off503 FEATURE_NOT_ENABLED phải có UI riêng.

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
Mock chuẩn cho degraded `needs_attention`, risk `undetermined`, không phân tích hợp đồng và
không tạo verified citations. Phase 1/B1/B2/2A/B3 không tự nối vào worker/CLI; v3/B4-B2/B5
không là yêu cầu tự triển khai của P0-A. Real AI còn **BLOCKED — AI TEAM DEPENDENCY** về
candidate/evidence DTO, OCR runtime/retry/provenance, model/corpus và nguồn luật đã duyệt.

Quote context/negation và legal-claim admission đã có regression; đây là guard hữu hạn,
không bảo đảm mọi diễn đạt pháp lý đúng. Max một candidate regeneration/no truncate và
failed/SCHEMA_VALIDATION_FAILED/null sau exhaustion là D-15 đã duyệt, không phải policy mở.

D-16 trên dev là Gemini Vision OCR, trong lịch sử embedding/AGENTS lại dùng cùng ID.
Giữ nguyên quyết định OCR; BKAI768 đã được người dùng chọn nhưng cần trưởng nhóm cấp ID
riêng và AI chốt revision/pipeline trước rollout vector. Không đổi tên model hay rewrite lịch sử.

## Điều kiện còn lại trước bàn giao và nghiệm thu

- Review diff/evidence của batch mới trước cấp quyền commit/push. Draft PR #4 đã tồn tại;
  changeset/commit-plan cũ là lịch sử, không chỉ dẫn tạo lại PR hoặc lặp chuỗi commit.
  Không stage sáu tài liệu local bảo vệ ở repo gốc/worktree hoặc hai audit untracked.
- Trưởng nhóm/Frontend duyệt exact DTO/P items, role activation, reports scope, quotas,
  media/proof/archive/retention/admin policies. Feature gates không thay approval.
- AI cung cấp adapter thực + corpus verified/pipeline/version, fixture/evaluation và
  source/quote semantics; giữ mocks khi chưa có, không đánh dấu AI production DONE.
- App-only logical restore/tombstone local đã đạt; Ops vẫn phải nghiệm thu full project/Auth/
  independent ledger/provider data handling, deployed storage/RLS, shared
  counters/inventory, Linux locks/process termination và crash/power-loss behavior.
- CI GitHub của commit mới cần chạy đạt; benchmark/load và bộ acceptance còn thiếu phải có
  bằng chứng. Local unit + HTTP không chứng minh cloud/production hoặc toàn bộ MVP 100%.

Ưu tiên tiếp: current handoff + v2 mock acceptance; riêng dev integration phải có schema/history
approval và single OCR retry/provenance design. Reports/near-school/cost-unit taxonomy cần scope
decision, không tự thêm feature P1. Minimal observability và total lifecycle hardening cần batch
riêng; không tăng lease180 hoặc tự kích hoạt real resolver/v3 để vượt nghiệm thu.
