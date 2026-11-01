# Phase 2B-B3 — disposable full-stack integration

B3 là harness local, dựa trên `34dcfe8271c130d690abde85671596ccbaaf77ce`.
Chỉ dùng users, PDF, sources, policy và embeddings synthetic. Không nối loader,
claim/finalization v3 vào production worker, không promote SQL và không triển khai B4/B5.
Đọc cùng [B1](TRUSTED_LEGAL_RESOLVER_B1.md), [B2](TRUSTED_REGISTRY_LOADER_B2.md),
[Phase 2A](TRUSTED_LEGAL_RESOLVER_PHASE2A.md) và [AI provenance](AI_PROVENANCE.md).

## Gate feasibility và database identity

Runner cũ `LocalMvpStack.sql()` dùng database `postgres`; B2 draft yêu cầu
`safenest_mvp_validation_<32 hex>`. Harness mới không sửa runner hoặc SQL cũ:

1. Tạo một PostgreSQL cluster/container mới, network internal mới và database UUID mới.
2. Bootstrap Auth/Storage bằng SQL có sẵn trong image, CHỈ trong database mới.
   Functions `auth.uid/role/email` được chuyển đúng owner `supabase_auth_admin`,
   tương đương bootstrap vendor `20211124212715_update-auth-owner.sql`.
3. HBA SCRAM chỉ cho subnet private của network mới; password/JWT keys sinh ngẫu nhiên
   trong memory. Không đọc `.env` hoặc cấu hình/credentials của scratch stack.
4. GoTrue `GOTRUE_DB_DATABASE_URL`, PostgREST `PGRST_DB_URI` và Storage `DATABASE_URL`
   cùng trỏ tới database mới. Đặt GUC `safenest.test_environment=disposable_local`
   tại database, để mọi connection thật đều nhận guard; không override guard trong RPC.
5. GoTrue chạy migrations Auth và Storage chạy migrations vendor của chính nó.
   Migrations ứng dụng 0001–0014, vector draft, Phase 2A draft, B2 draft được apply
   tường minh, đúng thứ tự vào database mới; không thay đổi nội dung file đã duyệt.

Feasibility probe đã tạo user qua Auth, private bucket qua Storage và gọi identity
RPC qua PostgREST; cả ba cùng database UUID. Database `postgres` trong cluster mới
không có `auth.users`, `storage.objects` hoặc bảng ứng dụng. Cluster/stack cũ không được dùng.
Role catalog là phạm vi toàn cluster mới; không nhầm việc tạo role bootstrap với
việc tạo bảng/data trong database `postgres` hay sửa cluster đang có.

## Topology và cô lập

```mermaid
flowchart LR
  T[SDK thật và FastAPI HTTP loopback] --> G[B3 gateway 127.0.0.1 cổng ngẫu nhiên]
  G --> C[Docker local exec — curl trong PG container]
  subgraph N[Network Docker internal riêng — không published ports]
    C --> A[GoTrue]
    C --> R[PostgREST]
    C --> S[Private Storage file backend]
    A --> D[PostgreSQL — database safenest_mvp_validation_UUID]
    R --> D
    S --> D
  end
```

Docker Desktop Engine 29.9.2 tại máy kiểm thử không tạo published port cho container
trong network internal, dù đã yêu cầu bind loopback; probe kiểm tra container vẫn running
và `NetworkSettings.Ports` rỗng. Harness giữ network internal thay vì mở egress.

Gateway Python test-only bind socket loopback trước khi nhận traffic; chỉ route ba
prefix `/auth/v1`, `/rest/v1`, `/storage/v1` tới host/port cố định trong network mới.
`curl` có sẵn trong image thực hiện HTTP thật; không mock service response ở luồng bình thường.
Keys/body truyền qua stdin pipes/process substitution, không qua argv hoặc file.
Không follow redirect, không dùng proxy môi trường, không route URL tùy ý; request
body bounded 24 MiB, metadata headers và binary PDF được giữ qua relay.

Đây không phải Kong/API-key gateway, TLS, reverse proxy production hoặc network
performance benchmark. Docker daemon/user Backend vẫn là trust boundary. Internal
network không phải sandbox chống một operator có quyền quản trị Docker/host.

## Ownership và cleanup

- Docker context phải đúng named pipe local; chỉ dùng bốn image đã có, pin tag/image ID.
  `--pull never`, không mount volume, không publish container ports, không download/install.
- Project/container/network/database có UUID riêng. Mỗi container mang ownership label;
  kiểm tra exact name/image ID/network/mount/port trước thao tác và trước cleanup.
- Kiểm tra toàn bộ resource trước xóa; foreign attachment hoặc identity không đúng thì
  fail closed. Không xóa gần đúng, `--all`, prune hoặc attach scratch stack.
- `finally` cleanup khi lỗi/KeyboardInterrupt; dừng gateway/API và chỉ xóa container/network
  của lần chạy đó. Directory local chỉ xóa khi resolved parent/owner marker đúng.
- Kiểm tra các container đã có trước lần chạy vẫn còn. Hard kill host/process hoặc
  Docker daemon mất kết nối có thể để resource lại; không tuyên bố crash cleanup được
  bảo đảm. Recovery nhiều host và cutover thuộc B5; không tự dọn resource không chứng minh owner.

## Kiểm thử và giới hạn bằng chứng

Harness dùng SDK Supabase 2.33.0 thật qua HTTP relay tới GoTrue/PostgREST/Storage:

- Hai user synthetic được tạo/sign-in qua Auth; invalid/missing JWT và IDOR API.
- Upload PDF qua FastAPI; service download đúng bytes, private anonymous access bị từ chối.
  Kiểm owner trong bảng contracts và server-generated path; không suy rằng cột
  `storage.objects.owner_id` phải bằng user khi upload bằng service-role.
- Identity RPC/cache refresh, catalog, RPC signatures/overloads, ACL bảng/cột/inherited
  privileges và RLS enabled. ACL denial khác với chứng minh RLS row predicate lọc dữ liệu.
- B2 snapshot từ PostgREST, identity/fencing/inventory/approval epochs, source/policy withdrawal.
- B1 parent recorder dùng ACK thật; test-only adapter có model/prompt identity synthetic.
  Text PDF được đọc local bằng PyMuPDF; candidate/risk/legal relevance vẫn là fixture,
  không OCR/Gemini/embedding/LLM thật. Source/chunk hashes không chứng minh legal correctness.
- Finalization v3 test-only; report/provenance/evidence atomic binding, concurrent replay,
  conflicting payload, legacy finish bypass bị chặn bằng SQLSTATE đã khai báo.
- Lost/malformed ACK và corrupted/truncated registry response được fault-inject SAU HTTP
  hoặc event persistence thật. Đây là lỗi transport mô phỏng, không phải service thật tự
  phát sinh response lỗi. Không tạo thêm regeneration budget hoặc accepted empty report.
- Timeout dùng row lock PostgreSQL thật; outage dùng stop/start container PostgREST riêng.
  Missing Storage object, expired lease, withdrawal và deletion không được publish kết quả.
- Deletion dùng RPC hiện hành, xóa Storage rồi purge ledgers; giữ tombstone và chặn late finish.

Python guard tests không gọi Docker/network. PostgreSQL catalog smoke là transaction
rollback-only; Auth/Storage/task fixtures khác được commit trong DB disposable để các
service đọc được, rồi purge hoặc xóa theo owned container. Không nói mọi fixture đều
rollback. Không cộng targeted/full pytest, số smoke files hay số assertion thành tổng độc lập.

Checkpoint local 2026-11-01: **116 full-stack checks PASS**, gồm catalog/ACL SQL smoke,
Auth/JWT, SDK/PostgREST, PDF/Storage, B1/B2/provenance/finalization và các fault scenarios
nêu trên; owned-container/network/directory cleanup PASS riêng. Runtime PostgreSQL
**17.11**, pgvector **0.8.2**; images GoTrue `v2.197.0`, PostgREST `v16.5`,
Storage API `v1.84.19` có sẵn được pin và kiểm image ID. Guard tests **34 PASS**;
targeted B3/B2/B1/OpenAPI **182 PASS** có chồng lặp, không cộng với full suite.
Full pytest **1119 PASS, 0 FAIL, 0 SKIP**; Ruff, pip check, compile/import và OpenAPI
consistency PASS. Hai test scripts vẫn là opt-in; full pytest không tự khởi chạy Docker.
Lượt full-stack cuối còn kiểm tra tráo lease/execution giữa hai job đang active hợp lệ,
user JWT không được claim v3 và validation-call ID giả bị database từ chối bằng `23514`.
Sau lượt chạy, kiểm tra Docker chỉ đọc không còn container/network mang label B3;
các container cũ vẫn còn. Không coi đây là bằng chứng đầy đủ về RLS row filtering,
hard-kill recovery, worker IPC production hoặc restore/cutover B5.

Khi kiểm thử đã sửa các lỗi của harness/fixture: bootstrap owner của auth functions,
metadata model/prompt của fake adapter, nullable finish-event metadata và assertions
đúng SQLSTATE/outcome (`23514`, `deleted`) của SQL đã duyệt. Job bị withdrawal phải
được đóng failed/null-report bằng RPC trước cleanup; chỉ release execution chưa đủ
để bỏ qua quiescence fence. Không sửa fence, SQL draft hoặc production logic để test qua.

## Chạy có chủ đích

Từ `backend`, terminal riêng:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m scripts.test_citation_fullstack --run
```

Không có `--run` chỉ in help. Không nhận cloud URL, container, network, project hoặc
database tùy chọn. Kết quả cuối và checkpoint được báo riêng sau khi chạy; không suy
từ pytest CI sang SQL/services hoặc AI end-to-end.

## Còn chờ

B4: bounded worker/IPC + parent deadlines + receipt/finalization v3 integration thật.
B5: drain/cutover, backout, multi-host recovery và restore với newer tombstone/withdrawal.
Lead/AI/legal reviewer/Ops còn phải duyệt sources, curator authority, applicability dates,
transitional provisions, BKAI revision/segmentation/chunking/ranking, retention và rollout.
Không nghiệm thu corpus thật, legal verification end-to-end, cloud hoặc production-ready.
