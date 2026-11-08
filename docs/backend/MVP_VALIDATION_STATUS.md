# MVP validation — bằng chứng mới ngày 2026-10-29

> Cập nhật sau audit: [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md) mô tả protocol v2,
> scratch recovery và media ID; các số 548/70 và 0001–0009 bên dưới là checkpoint lịch sử.

Worktree `backend-mvp-dev`, nhánh `feat/backend-mvp-completion-dev`, nền dev `4019ddb`.
Không commit/push/PR mới trong lượt chuẩn bị; không merge/force push hoặc truy cập Supabase cloud.

## Snapshot sau khắc phục pre-PR audit

| Kiểm tra cuối | Kết quả quan sát | Giới hạn |
| --- | --- | --- |
| Toàn bộ pytest | **586 passed**, 1 Starlette TestClient/httpx deprecation, 104.29s | Tăng **38** so với baseline 548; SDK/AI được giả lập trong default suite, có subprocess/OS lock/FS thật |
| Ruff / pip check | **PASS**, không có dependency hỏng | Không thêm dependency, không cài phần mềm |
| Auth/PostgREST/Storage local | **90 assertion PASS**, exit 0 | Dữ liệu giả, worker process thật; mock AI/PyMuPDF local, không Gemini/RAG/LLM thật |
| PostgreSQL local disposable | **23 SQL files PASS** | Bootstrap + 11 migrations + 9 smokes + vector draft/smoke; historical smoke ở schema version tương ứng |
| Crash/fencing | PASS | Upload os._exit trước reserve/trong Storage/sau ready; worker pause trước/trong/sau download, expire/cancel/resume; kill trong download + restart recovery; late activation sau ACK và ACK sau deletion có SQL assertion |
| OpenAPI/examples | PASS | Artifact khớp routes/DTO; 5 HTTP examples synthetic đã xuất và được default pytest kiểm tra |
| Docker cleanup | PASS | Không còn container/volume/network và project directory mang prefix stack HTTP thử; scratch gốc vẫn chạy |
| Bảo vệ local | PASS | Hash ba tài liệu gốc bảo vệ không đổi; migration 0001–0009 không đổi so với staged snapshot; không đọc .env thật |
| Rà soát nội dung | Không thấy mẫu credential | Đã scan 141 file; Windows path README dùng `<user>` placeholder; regex không phải chứng nhận tuyệt đối |

Chi tiết thay đổi/quyền và điều kiện drain worker v1 trước 0010: [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md).
Kết luận cho chuẩn bị **Draft PR: APPROVE có điều kiện review**, không phải quyền commit/push
hoặc phê duyệt rollout cloud/production. Từng commit trung gian chưa được dựng/test riêng.

## Checkpoint trước khắc phục audit (lịch sử)

| Kiểm tra | Kết quả quan sát | Giới hạn |
| --- | --- | --- |
| Default pytest | **548 passed**, 1 Starlette TestClient/httpx deprecation, 35.49s | 517 là checkpoint trước; thêm 31 test OCR/session/legacy gate/restore/examples/OpenAPI/engine guards. Suite không gọi dịch vụ từ xa |
| Ruff / pip check | Đạt | Không thêm dependency hoặc đổi runtime pins |
| Full HTTP/local services | **70 assertion đạt**, process exit 0; 5 ví dụ HTTP được xuất an toàn | TCP/Auth/REST/Storage, SQL, hai process OCR worker, offline recovery và app-only logical restore; không phải 70 endpoint hoặc AI thật |
| SQL local | 0001–0009 đạt trên DB full Auth; **19 SQL files** đạt trên DB template0 thứ hai | 1 bootstrap + 9 migrations + 7 smoke + vector DRAFT/smoke; dùng ON_ERROR_STOP=1 và kiểm tra exit code |
| Fixture/cleanup | Smoke rollback/post-check đạt; stack thử được stop --no-backup và dọn | Dữ liệu HTTP phải commit để các service thấy, sau đó xóa đúng toàn bộ stack do tool tạo; không gọi đó là rollback |
| Diff/secrets | Manifest phân nhóm được cập nhật; source/index được scan trước bàn giao, diff --check đạt | Regex scan không là chứng nhận tuyệt đối; staged snapshot chỉ để review, chưa commit/push |
| VS Code | **0 Problems do người dùng xác nhận**, không sửa SQL hoặc tài liệu bảo vệ để đạt kết quả đó | Không truy cập trực tiếp bảng Problems; phân tích 13 thông báo cũ là lịch sử, không khẳng định từng Source đã được agent xác minh |

Môi trường: Python 3.12.10, Supabase CLI 2.122.0, Docker context `desktop-linux` qua named
pipe local; PostgreSQL 17.11 và pgvector 0.8.2. Cổng core stack thử là 55321/55322,
project ID mới dạng `safenest-mvp-http-<random>`. Không reuse `safenest-vector-scratch`,
database postgres của scratch, tài khoản thật hoặc .env. Không ghi tokens/keys vào báo cáo.
Đọc Docker metadata cuối lượt: không còn container/volume/network mang prefix project HTTP;
scratch gốc vẫn chạy. Hash ba tài liệu local được bảo vệ trùng checkpoint, không bị sửa.

## Luồng thực sự đã thử qua HTTP/services

- Auth thiếu/sai token → 401; metadata tự khai admin không cấp quyền; non-admin → 403;
  tenant/landlord role activation và profile GET/PATCH dùng role từ DB.
- Owner create/read/patch/submit listing; chủ khác → 404; draft submitted không sửa phí.
  Admin queue/detail/approve, landlord show, public snapshot lọc địa chỉ/phone/tọa độ.
- Listing media upload/preview/private bucket, public proxy đúng version; admin block không
  bị landlord show vượt qua. Public GET ảnh bị chặn khi block.
- Contact chỉ khi consent; deposit null không được xem là 0. Owner cards/version history
  phân trang thật. Vòng mới thêm ba phòng riêng, hai phòng trùng rent, thử rent_asc/rent_desc/
  newest và tie-break listing UUID; limit=1 offset=0..3 có has_more true/true/false/false.
  Thử rent/area range, district, combined amenities+availability, NULL deposit khác 0;
  lỗi min>max HTTP422 có VALIDATION_ERROR/request_id UUID. Đây là tập fixture hữu hạn,
  chưa phải mọi tổ hợp filter/sort hoặc load/performance benchmark.
- Giữ upload đang chờ DB bằng advisory lock trên **stack thử**, request thứ hai cùng user
  trả 429 + Retry-After trước multipart; thả lock thì request đầu hoàn tất 201 và slot được trả.
  Không sleep để chờ quota. Disconnect shielding vẫn có test ASGI/thread riêng, chưa dùng
  TCP disconnect để suy ra mọi tình huống mạng/proxy đã đạt.
- Identity/rental case đúng chủ/listing; chứng từ chỉ owner/admin, người khác 404; admin đọc
  có audit. Ba lần nộp, needs_more_info yêu cầu file mới, reopen giữ count=3, lần 4 bị chặn.
  Public badge chỉ hai boolean, không hồ sơ/Storage path.
- Anon/authenticated bị chặn SELECT trực tiếp verification_documents; authenticated user
  khác không đọc raw Storage object. SQL smoke kiểm tra ACL riêng với RLS row probe
  NOBYPASSRLS; service_role bypass RLS không thay thế ownership ở backend.
- Fault injection trong **schema riêng của DB thử** chỉ thêm trigger từ chối ready update:
  Storage upload thành công nhưng finalize DB thất bại → 409, compensation xóa object và
  metadata; không trả 201. Không tắt trigger/RLS hoặc mở grants để vượt test.
- Upload PNG/JPEG/PDF hợp lệ → 201, detected MIME và bytes Storage đúng, kể cả tên/header
  không đáng tin. Text giả, rỗng, quá 20 MiB → 415/422/413; thiếu Auth → 401.
- Hai POST review đồng thời cùng key → một 202, một 200, cùng ID, chỉ một review/job.
  Dùng key cho contract khác → 409; người khác đọc contract/review → 404.
- Hai claim RPC đồng thời chỉ một worker nhận job; expire lease bằng fixture SQL có chủ đích,
  claim lại đổi token; token cũ không được finish. Worker sau đó chạy thật qua SDK/Storage.
- Mock AI luôn ghi MOCK/DEMO và risk undetermined, không giả làm phân tích pháp lý.
  PyMuPDF xử lý PDF synthetic vừa upload, bridge sang schema review; provider OCR bị thay
  bằng guard sẽ fail nếu bị gọi. Không gọi Gemini/LLM/encoder hoặc tải model.
- DELETE block reads ngay, worker dọn source PNG **và JSON extraction synthetic có metadata**,
  purge DB, polling completed. Không suy ra persistence helper OCR cũ đã có durable journal.
- Archive listing đúng owner, idempotent, gỡ public và không thể show trở lại. OpenAPI qua
  HTTP 200; artifact drift test nằm trong suite mặc định.
- CORS preflight thật từ origin local được cấu hình chấp nhận Authorization/content-type;
  response 401 giữ origin và expose Retry-After/Location cho Frontend.
- Sau khi HTTP server/worker đã dừng: ba fixture contract/media/rental document có pending
  metadata cũ và bytes synthetic. Hai recovery claim đồng thời chỉ một nhận; giả lập crash
  sau remove nhưng trước finish bằng expire lease trực tiếp, không sleep. Dry-run không
  claim/xóa; apply resume, remove idempotent cả object đã mất, discard đúng metadata.
  Cleanup_required không có recovery journal giữ nguyên cả metadata/object. Rerun candidates=0.
  Đây là offline local maintenance, không chứng minh cleaner chạy an toàn cùng uploader.
- Smoke 0009 kiểm tra ready/fresh/unknown cleanup bị giữ, claim/token/retry/expired lease/
  max attempts, private media/proof recovery, ACL cả cột, RLS NOBYPASSRLS và rollback role/fixture.
  PostgreSQL thật phát hiện fixture probe thiếu membership SET ROLE (42501); sửa membership
  riêng trong transaction rollback, không mở app grants. HTTP fixture identity case trùng
  (23505) đổi sang rental case của listing mới; không thay constraint để vượt test.

## Lỗi thật đã xử lý và cảnh báo còn lại

Worker thực gặp `PermissionError` tại thư mục temp của lượt trước: ngay cả đọc ACL cũng bị
từ chối trong môi trường hiện tại. Không thay ACL, không xóa hoặc đọc file bên trong thư mục
đó. Thêm cấu hình server-only `AI_WORKSPACE_ROOT` là đường dẫn absolute riêng kết thúc bằng
`safenest-ai-workspaces`; API/worker/recovery cùng máy phải dùng cùng giá trị. Stack thử dùng
thư mục thuộc project mới, worker/deletion vẫn phải vượt tất cả OS locks và cleanup guards.
Đây không phải bỏ kiểm tra hoặc nuốt PermissionError. Default lỗi vẫn dừng an toàn.

CLI worker giờ in phase cố định, loại exception và mã/status đã whitelist; không in raw
exception, filename, response body, token hoặc key. Unit tests kiểm tra lỗi không lộ path.
Local harness chỉ in filename logic/SQLSTATE/số dòng đã kiểm tra định dạng khi SQL lỗi,
không in statement hoặc CLI stdout chứa local credentials.
Trusted resolver/report assembly ValidationError được tách khỏi candidate validation:
PIPELINE_ERROR, không regenerate LLM hoặc lưu report lỗi. D-15 schema failure policy giữ nguyên.
Đọc [VS_CODE_DIAGNOSTICS](VS_CODE_DIAGNOSTICS.md) để xử lý dialect và hai lỗi Markdown riêng;
workspace gợi ý không tự cài extension, kết nối DB hoặc thay global settings.

## Chạy lại có chủ đích

Từ `backend` của worktree này, chỉ trên Windows có Docker Desktop local và Supabase CLI:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m scripts.test_local_mvp_http --run
```

Lệnh **có tạo/ghi/xóa dữ liệu giả trên stack mới**. Tool sinh project ID mới, kiểm tra named
pipe local, không linked project, dùng cổng riêng; không đọc .env/keys của ứng dụng. Keys
ephemeral local từ stack vừa tạo chỉ dùng trong RAM. CLI/provider stdout được capture,
không ghi log keys; local proxy bypass được cấu hình cho loopback. Kết thúc phải thấy
`PASS local_http_assertions=70` và `PASS owned_local_stack_removed`, exit code 0.

Không chạy song song hai vòng tool vì cùng dùng cổng 553xx. Nếu cleanup lỗi, dừng và xác
định đúng project do tool tạo; không dùng stop --all, db reset hoặc xóa theo wildcard.
Các tiến trình HTTP/worker/DB lock holder có cleanup; Docker stack scratch gốc giữ nguyên.
Unit tests chỉ import/kiểm tra harness bằng fake, không chạy integration tự động trong CI.

## Điều kiện PR và phần chưa hoàn thành

Đủ bằng chứng local để chuẩn bị **Draft PR review vào dev**, chưa đủ để merge/deploy hoặc
đánh dấu toàn bộ MVP Done. Nội dung đề xuất: [MVP_PR_DRAFT](MVP_PR_DRAFT.md).
Vòng này read-only `git ls-remote origin refs/heads/dev` thấy
`4019ddb58aec9ca966135182399e4276639d4e71`, trùng nền worktree. Chưa commit/push/PR;
staged snapshot dành review. Xem [manifest](MVP_CHANGESET.md), [commit plan](MVP_COMMIT_PLAN.md)
và [integration audit](MVP_INTEGRATION_AUDIT.md).

1. Trưởng nhóm/Frontend duyệt exact DTO/P items, activation, needs_more_info mapping,
   archive/media/proof limits, buckets, quota và retention. Reports có mặt ở P0 moderation
   lẫn P1, chưa rõ selection; chưa triển khai bookings/reviews/reports/estimator/map P1.
2. AI chốt checkpoint revision, segmenter/version, chunking/effective dates/hybrid,
   resolver, semantic claims/absence assessment. D-16 embedding/OCR bị dùng trùng ID cần
   nhóm trưởng giải quyết; model BKAI768 được giữ, schema vector vẫn DRAFT.
3. Pending upload có recovery offline local qua 0009 và [runbook](MVP_RECOVERY_RUNBOOK.md).
   Pure OCR adapter nối worker; legacy persistence bị chặn khi review bật để tránh dual writes.
   Chưa tự nhận unknown cleanup_required hoặc artifact legacy extraction persistence helper;
   retention/purge chứng từ/ảnh/archive/audit còn policy chưa duyệt.
4. Shared rate limiter, scratch nhiều máy, filesystem deployment ACL, Linux process locks,
   power loss, full project/Auth restore và independent tombstone ledger, legal retention
   exceptions/provider retention chưa đạt; app-only logical restore local đã đạt.
5. Chưa có GitHub Actions cho diff chưa commit, chưa type-check riêng hoặc benchmark/load test.
   Local full services không xác minh project cloud hoặc các hành vi production trên nhiều instance.

## Final integration audit 2026-10-29

Kết quả mới nhất: **548 pytest**, **70 assertion local**, OCR adapter + app-only restore và
OpenAPI audit. Xem [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md) cho scope, bằng chứng,
legacy-mode guard và các blocker còn lại. Không suy ra Gemini/cloud/production đã đạt.
