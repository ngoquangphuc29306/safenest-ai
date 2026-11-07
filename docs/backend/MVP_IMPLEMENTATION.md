# Backend MVP — kiểm toán và checkpoint triển khai

Ngày **2026-10-29**. Nguồn code: `.worktrees/backend-mvp-dev`, nhánh
`feat/backend-mvp-completion-dev`, nền `origin/dev` **4019ddb**. Đây là prototype local,
**chưa nghiệm thu toàn bộ MVP**, chưa triển khai cloud hoặc commit/push/PR mới.
Hướng dẫn tích hợp và exact DTO: [MVP_FRONTEND_AI_HANDOFF](MVP_FRONTEND_AI_HANDOFF.md).
Lặp lại PostgreSQL local: [MVP_LOCAL_VALIDATION](MVP_LOCAL_VALIDATION.md).
Kết quả tiếp nối: [MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md): **548 pytest** và
**70 assertion HTTP/local services + recovery** đạt; [PR draft local](MVP_PR_DRAFT.md).
Bảng nghiệm thu bảy module mới nhất và các approval: [MVP_FINAL_HANDOFF](MVP_FINAL_HANDOFF.md).

## 1. Nền đã có, được giữ lại

- Week 1 có FastAPI, Auth user-token verification, public rooms list/detail, private contract
  upload, limiter một process và CI. Supabase/realtime/storage3 2.33.0, websockets 15.0.1.
- Read-only GitHub cho thấy PR #1 đã merge; PR #3 OCR cũng đã merge. Dev 4019ddb đã có
  PyMuPDF/Gemini extraction, schemas/tests, migration tuần tự `0003_contract_extractions.sql`.
  Giữ nguyên implementation OCR và requirements của nhóm AI, không viết lại pipeline.
- Worktree checkpoint c3c4d72 tại `.worktrees/backend-mvp-completion` chỉ là bản dự phòng.
  Code được tích hợp lại trên dev để không bỏ sót OCR hoặc tạo trùng contract_extractions.
- Worktree gốc vẫn `feat/backend-db-storage`; ba file local BACKEND_GUIDE, ROOMS_API,
  TEST_ACCOUNT_LOGIN không bị sửa/stage/reset/copy vào nhánh mới. Không đọc .env thật.
- Migration 0001/0002/0003 tuần tự và vector draft/smoke cũ không bị sửa.

## 2. Kiểm toán bảy module — nền và code local

| Module | Ưu tiên | HEAD nền → phần vừa triển khai | Trạng thái nghiệm thu / thiếu gì |
| --- | --- | --- | --- |
| Authentication / Authorization | P0 | Auth JWT đã có → profile GET/PATCH, tenant/landlord activation, stored roles, owner checks, CORS/error safeguards | Local SQL + mock + full Auth/REST HTTP đạt; activation/DTO/admin provisioning policy và cloud rollout cần duyệt |
| Listings / Rooms | P0 | Public rooms đã có → owner create/list/detail/version/edit/submit/hide/show, contact consent/quota, media/private proxy, archive, bounded cards/version pages | Local SQL + HTTP/Storage thật đạt; exact DTO và media/archive/purge policy cần duyệt |
| Landlord Verification | P0 | Thiết kế → identity/rental cases, private file journal/compensation, submit≤3, admin decisions/reopen, public booleans, audit | Local SQL + HTTP/Storage thật đạt; feature mặc định tắt, bucket/quota/retention/reviewer policy và cloud rollout chưa duyệt |
| Admin Moderation | P0 | SQL nền → admin queue/snapshot, decisions, emergency block, verification decisions/read audit | PARTIAL: role/ownership/audit local đạt; report-handling chờ xác nhận P0 hay P1, chưa tự thêm reports module |
| Contract Review System | P0 | Upload + extraction helper đã có → review/status/history, idempotency queue, lease/retry/fence, deletion/polling, worker và local crash recovery | PARTIAL: local mock + SQL/process + HTTP/Storage worker/deletion/recovery pending đạt; shared scratch, backup restore/retention exceptions chưa nghiệm thu |
| AI Integration Adapter | P0 interface | OCR dev giữ nguyên → provider-independent protocol, deterministic MOCK, D-15 Pydantic/JSON Schema, bounded child, OCR uncertainty bridge | Interface có test; actual RAG/LLM/resolver và semantic/legal evidence assessment thuộc nhóm AI, không giả làm đã hoàn tất |
| Legal Vector Corpus | P0 interface / DRAFT schema | Draft/smoke trước → exact-cosine repository pin model/revision/pipeline/corpus, whitelist view, cap full corpus | Local vector SQL đạt; encoder/segmenter/hybrid/effective dates/ingest và DRAFT rollout chờ AI/trưởng nhóm |

Code mới có test; không có endpoint production được nghiệm thu chỉ từ mock. Các helper
chưa expose HTTP được ghi rõ (ví dụ extraction persistence helper cũ chưa tích hợp worker).
P1: đặt lịch, đánh giá, reports, estimator, gần trường, metadata bản đồ/ngập **chưa được
nhóm trưởng chọn**, không tự triển khai. P2: payment/escrow/chat/mobile/AI flood prediction
**NOT DUE**. API review đã vượt phạm vi Week 1 theo yêu cầu MVP mới, không sửa checklist
Week 1 thành chứng nhận MVP.

## 3. Code mới và phân chia trách nhiệm

- Router/schema/service/repository giữ cấu trúc repo. Actor từ Auth, role từ DB; không nhận
  owner/role/status/pointer/path từ body. SQL RPC kiểm tra lại role/ownership trong transaction.
- Owner listing list là cards; detail chứa 10 versions mới nhất + versions_has_more; endpoint
  GET listing/{id}/versions phân trang ổn định. Không trả full history vô hạn trong mọi list.
- Snapshot đã nộp bất biến. needs_more_info là quyết định audit với snapshot rejected, sửa
  qua version mới. Landlord show không xóa admin block. Archive gỡ public pointer, withdraw
  pending/approved, giữ audit; không phải physical data deletion.
- Media chỉ nhận ID đã được server đăng ký đúng listing và ready. Private bucket khác chứng từ/
  contracts. Public proxy lấy image theo current public version, không nhận version/path tùy ý.
- Verification identity và rental độc lập, FK thực với owner/listing, một active case theo scope,
  counter 0..3, reopen giữ counter. Mỗi lần submit cần evidence mới ready, không pending upload.
  Owner/admin file proxy no-store/nosniff; admin đọc có audit; public chỉ có hai boolean.
- PrivateFileUploader dùng parser thực có deadline, đọc chunk có giới hạn, journal pending→ready.
  Lỗi finalize/storage block metadata trước compensation; cleanup lỗi giữ cleanup_required và
  log file UUID, không log nội dung/path/raw exception. Journal pending cần runbook/reconciler
  vận hành trước dữ liệu thật, không tự coi partial upload là thành công.
- Review prototype mặc định tắt. JSON tạo review {}, UUID-v4 idempotency key, new 202/replay
  200, status_url/Location, bounded histories; exact P details chưa được nhóm phê duyệt.
  D-15 ba tầng/enum/nullability/30 findings/max one schema regeneration được enforce; không truncate.
- Worker độc lập, không HTTP background task; queue claim SKIP LOCKED, token/lease fencing,
  bounded retries. Xóa block reads ngay, obsolete jobs, đợi quiescence, dọn scratch/object trước
  purge DB. Extraction table 0003 được tái sử dụng, thêm same-contract FK/path/parent guard;
  không tạo bảng extraction thứ hai.
- Bounded adapter chạy spawn child, timeout terminate/join; parent death có watchdog dừng con.
  Managed workspaces có manifest UUID/timestamp fsync, OS locks parent/child + root lock chống
  race startup/cleanup, không dùng PID/age làm bằng chứng duy nhất. Recovery dry-run mặc định;
  worker startup dọn known inactive older-than-2h. Deletion dọn theo contract và không complete
  nếu workspace còn active hoặc không nhận dạng. Chỉ đã chứng minh cùng máy/shared temp root.
- Giữ download tương thích caller OCR, thêm expected_size/injected client cho worker; không
  có hai method download ghi đè nhau. Adapter chỉ dùng pure extraction, không persistence helper.
- Quote chỉ verified khi exact NFC/whitespace match trên trang không uncertainty. Không thấy
  quote là uncertain; chưa có automatic proof of absence hoặc legal correctness. References
  chỉ qua trusted backend resolver; CLI hiện trả không nguồn khi resolver chưa được duyệt.
- Exact corpus interface chỉ đọc verified-active view, BKAI768/pipeline pinned, cap 1000 rows,
  count completeness, cosine ổn định; không download model, encode, RAG hoặc gọi AI thật.
- JSON transport cap 256KiB, review body 2KiB, IP/Auth/quota trước multipart; slot được giữ đến
  thread/subprocess/form cleanup thật sự kết thúc, kể cả disconnect. Limiter chỉ một process.
  CORS origins cụ thể, Retry-After/Location exposed; unexpected errors không in input/provider.

## 4. Database mới và quyền

Chuỗi tuần tự sau review: **0001 → 0002 → 0003_contract_extractions → 0004 → 0005 →
0006 → 0007 → 0008 → 0009**. Chỉ áp dụng phần chưa có sau đối chiếu catalog/lịch sử.

| Migration mới | Đối tượng / mục đích |
| --- | --- |
| 0004_account_listing_api.sql | Profile/role and listing/admin/contact RPCs; listing_media metadata |
| 0005_contract_review_lifecycle.sql | Reviews, jobs, hashed idempotency, deletion ledger, audit; ALTER extraction và upload guard bằng migration mới |
| 0006_landlord_verification.sql | Hai bảng cases, documents, verification audit, role/owner checked RPCs và public badge projection |
| 0007_listing_media_archive.sql | Archive guard/marker; media journal/finalization/read proxy RPCs |
| 0008_bounded_listing_reads.sql | Owner cards và bounded detail/version pages; không thay public rooms API |
| 0009_upload_recovery.sql | Journal/lease service-only cho offline pending upload recovery; không tự nhận unknown cleanup_required |

New private tables default-deny RLS; verification/review lifecycle không cấp DML trực tiếp
cho ứng dụng. RPC SECURITY DEFINER có search_path rỗng, EXECUTE chỉ service_role; private
helpers bị revoke. service_role bypass RLS không thay thế backend actor checks. listing_media
giữ SELECT metadata cho service theo 0004, ghi chỉ qua RPC. Không mở anon/authenticated
đọc chứng từ, contracts, review hoặc legal corpus base table.

Vector draft tên lịch sử 0003 là file riêng, **không nằm chuỗi deploy** và không được tự
đánh số lại/áp dụng cloud. User đã chốt BKAI 768; dev D-16 hiện dành OCR, khác lịch sử
D-16 embedding/AGENTS. Cần nhóm trưởng cấp decision ID riêng, không xóa OCR hoặc coi model
cũ/dangvantuan/dek21 là alias. Schema/revision/segmenter/quyền rollout vẫn cần review.

## 5. Bằng chứng kiểm thử

- Python **3.12.10**, .venv sạch riêng trong worktree dev, cài đúng requirements hiện có:
  Supabase/realtime/storage3 2.33.0, websockets 15.0.1, google-genai 2.33.0, PyMuPDF 1.27.1.
  Không thêm dependency runtime. Ruff/pip check đạt ở vòng kiểm tra gần nhất.
- Checkpoint trước: **475 pytest passed**, trước verification/media là 432. Vòng tiếp nối
  493 passed; vòng hoàn thiện mới **548 passed**, Ruff/pip check đạt. Tách SDK mock, local
  processes, PostgreSQL và full HTTP; [70 assertion local services/recovery](MVP_VALIDATION_STATUS.md)
  đạt, chuỗi 0001–0009 và 19 SQL files đạt trên stack disposable mới, không gọi cloud.
- Docker local đúng container supabase_db_safenest-vector-scratch, PostgreSQL **17.11**,
  pgvector **0.8.2**. DB gốc postgres chỉ được đọc metadata, không migrate/tạo fixture.
- Vòng v1 tìm ambiguous contract_id trong new 0005; r2/r3 tìm/fix whole-row dynamic SQL
  trong new 0006. Fixture rollback khi lỗi. Không sửa migration cũ để vượt test.
- Vòng cuối DB mới **safenest_mvp_validation_20261029_80317440_r4**: bootstrap Auth tối giản
  ID-only + schema extensions (mirror local Supabase USAGE), chuỗi 0001–0008 áp dụng đạt.
  Smoke 0001/0004/0005/0006/0007/0008 đạt; draft vector và smoke nguyên bản đạt.
  Các validation DB v1/r2/r3/r4 được giữ lại có chủ đích, không tự drop database có sẵn.
- SQL cover owner/role, draft immutability/costs, consent/moderation, key replay/conflict,
  state matrices, retry/stale lease, deletion block/purge, ACL và NOBYPASSRLS row probe,
  submission3/reopen, document case-type UUID collision, media eligibility/archive,
  bounded versions, exact cosine/FK/vector constraints, view ACL/verified_active và rollback.
  ACL denial khác với lọc hàng: probe có SELECT tạm trong transaction để test RLS thực.
- Multi-session tool chạy với r4, clone mới riêng: overlapping idempotency chỉ một review/job,
  SKIP LOCKED, expired-lease recovery/stale token, delete-vs-finish đều đạt. Clone đã được
  xóa trong finally và xác nhận không còn. Fixture cần commit liên phiên, không gọi là rollback.
- Mock tests kiểm tra Auth, owner/role/IDOR, schemas/envelopes, retry/compensation, quotas,
  body gates, privacy responses, artifact drift; real process tests cover child timeout,
  parent termination/watchdog/locks/recovery và disconnect giữ slot đến form cleanup.
- Một cảnh báo Starlette TestClient/httpx deprecation hiện có; không đổi hàng loạt dependencies.
  Chưa có GitHub Actions cho code mới vì chưa commit/push/PR. CI của HEAD Week1 trước đó
  thành công không chứng minh code này đã xanh trên Linux.
- Rà soát diff/linked files, mẫu credentials và whitespace bao gồm file untracked; không
  phát hiện secret pattern. Không coi regex scan là chứng nhận tuyệt đối không có secret.
  Protected local SHA-256 trùng checkpoint; migration cũ/upload service/router không đổi.
  Phiên công cụ không expose Supabase MCP; SDK ứng dụng/tài khoản Auth không phải MCP,
  không tự cấu hình hoặc gọi cloud để kiểm tra kết nối.

## 6. Giới hạn và chờ quyết định

**Chưa thể đánh dấu toàn bộ P0 Done hoặc dùng dữ liệu nhạy cảm production.**

1. Exact HTTP/schema P items, tenant/landlord self-activation, needs_more_info mapping, archive,
   private buckets/limits/quota, active verification/reviewer/retention và P1 scope cần nhóm duyệt.
   Reports ở cả danh sách P0 moderation và P1 chưa có selection rõ.
2. Full Auth/PostgREST/Storage end-to-end LOCAL đã đạt bằng stack mới, không dùng r4 ID-only
   làm Auth stack. Chưa suy ra cloud, load/multi-instance, đầy đủ sort/filter combinations.
3. Legal model revision/segmenter/chunking/hybrid/effective dates/ingest, trusted resolver và
   đánh giá semantic/legal claims cần nhóm AI. Không triển khai RAG/LLM thay nhóm AI.
4. Legacy extraction persistence helper chưa có durable upload journal/lease; không nối vào
   worker mới. Pending upload có 0009 + recovery offline local và [runbook](MVP_RECOVERY_RUNBOOK.md),
   không tự xóa unknown cleanup_required hoặc metadata để che partial failure. Retention/purge
   chứng từ, media/archive/audit chưa có policy duyệt.
5. Multi-instance rate counter/scratch inventory, filesystem ACL, Linux watchdog/locks, power
   loss, backup restore/tombstones, retention exceptions và provider retention chưa nghiệm thu.
6. Không triển khai P1 chưa chọn hoặc P2. Không tự coi code local là approval hoặc cloud migration.

## 7. Tiếp tục và PR

Đọc handoff/OpenAPI/artifact, giải quyết approval/pipeline ID, hoàn thiện các giới hạn trên
rồi mở rộng kiểm thử từ full Supabase LOCAL riêng đã đạt; không chuyển sang cloud để bỏ qua thiếu bằng chứng.
Đối chiếu grants/RLS bằng role thực và mock tests bằng dữ liệu giả, không reuse tài khoản thật.

Nhánh source là feat/backend-mvp-completion-dev; PR sau này nhắm dev, không sửa PR #1 đã merge.
Đề xuất reviewer xem theo bốn nhóm: account/listings; lifecycle/AI schema; verification;
media/archive/bounded reads. Các nhóm có migration dependencies nên phải review cả thứ tự.
Dùng PR template, ghi rõ mock/PG/process/HTTP bằng chứng và các checkbox approval còn thiếu.
Chỉ stage file thuộc worktree mới sau secret scan, không git add ., không ba file local bảo vệ.
Lượt này **chưa commit, push, tạo PR, merge hoặc chạy SQL lên cloud**.

## Final integration audit 2026-10-29

Kết quả mới nhất: **548 pytest**, **70 assertion local**, OCR adapter + app-only restore và
OpenAPI audit. Xem [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md) cho scope, bằng chứng,
legacy-mode guard và các blocker còn lại. Không suy ra Gemini/cloud/production đã đạt.
