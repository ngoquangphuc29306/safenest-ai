# Backend Tuần 1 — đối chiếu và bàn giao

Ngày bàn giao **2026-10-27**, nhánh `feat/backend-db-storage`; commit nền trước đợt hoàn tất: `328f55d`.
Nguồn phân kỳ: [checklist nhóm do người dùng cung cấp](https://docs.google.com/document/d/1ejlOASotk_Z5LYGHX8huFogQp-aybXi5GYubzOH5OSU/edit?usp=sharing),
đã được đối chiếu ở lượt khảo sát trước. Chỉ lấy phần **Tuần 1 / Backend**;
không biến toàn bộ baseline MVP hoặc nhiệm vụ AI/Frontend thành việc Backend Tuần 1.

## 1. Checklist gốc và kết luận

| Nhiệm vụ Backend Tuần 1 | Trạng thái | Bằng chứng và giới hạn |
| --- | --- | --- |
| Khởi tạo FastAPI, kết nối database và storage | Done cho nền tảng | main.py, Supabase client/config; người dùng xác nhận đọc listings, contracts private và áp dụng 0001/0002 trên dev. Chưa chứng minh toàn bộ grants/RLS cloud |
| Hoàn thành API danh sách/chi tiết phòng và upload hợp đồng | Done trong phạm vi đã triển khai | Router/service/repository/schema thực có GET rooms, GET rooms/{listing_id}, POST contracts. Mock tests và kết quả dev người dùng báo được tách riêng bên dưới |
| Thống nhất API tạo review, trạng thái xử lý và schema báo cáo với AI | Pending | Baseline đã có đường dẫn, enum và ma trận; bản đề xuất chi tiết đã soạn ở REVIEW_API_PROPOSAL.md. Chưa có xác nhận Backend/AI/Frontend cho các điểm P hoặc artifact Pydantic dùng chung |

**Blocked cho việc ký xác nhận toàn bộ Tuần 1:** cần con người ở ba nhóm xác nhận mục
thống nhất contract. Có thể bàn giao bằng Draft PR để review; không dùng chữ Done để thay
cho sự phê duyệt chưa có. Draft vector là phần thiết kế kèm bằng chứng scratch local,
không phải migration được phép triển khai cloud hoặc pipeline RAG đã hoàn thành.

Checklist đặt triển khai API review/status/result và tích hợp xử lý nền ở **Backend Tuần 2**.
Pydantic prototype cho đầu ra AI được giao cho **nhóm AI Tuần 1**; backend cần đối chiếu
artifact/giao diện với AI, không tự mở rộng lượt này thành code endpoint hoặc pipeline.
Không xếp GET /me, contact, moderation, deletion hoặc mọi tính năng MVP còn thiếu thành
việc bắt buộc Tuần 1 khi checklist phân kỳ không yêu cầu.

## 2. Bằng chứng kiểm thử

**Agent chạy mới trong đợt bàn giao:** Python .venv từ backend, vô hiệu hóa dotenv,
tắt ghi bytecode/cache:

- `python -B -m pytest -v -p no:cacheprovider`: **240 passed**, gồm 47 test upload và 49 test rate limit.
- Ruff gồm app, scripts và hai script chẩn đoán: đạt. `pip check`: đạt.
- `git diff --check`: đạt sau cập nhật tài liệu. Còn một cảnh báo Starlette deprecation;
  không có test thất bại. Cảnh báo quyền ghi cache ở những lượt cũ không xuất hiện khi tắt cache.
- Auth/PostgREST/Storage trong test được giả lập; parser và một số subprocess chạy local.
  Không có model/endpoint review để các test này chứng minh schema review hoặc ownership review.

**Người dùng tự kiểm thử và báo lại trước lượt này:**

- Rooms: list rỗng HTTP 200, UUID không tồn tại HTTP 404; sau seed có một phòng công khai,
  nội dung/ảnh metadata/phí đúng và ba phòng không công khai trả RESOURCE_NOT_ACCESSIBLE.
  HTTP status các lượt sau seed, detail `abc` và năm lượt filter/offset chưa được ghi nhận đầy đủ;
  không suy ra status từ mã ứng dụng. Chi tiết trong ROOMS_API.md đang giữ local.
- Upload: JPEG HTTP 201, metadata upload_status=ready, source.jpg có trong Storage;
  không token HTTP 401 / AUTHENTICATION_REQUIRED; text tên fake.pdf HTTP 415 / UNSUPPORTED_MEDIA_TYPE.
  Đăng nhập/clipboard access token hoạt động. Chưa đối chiếu owner_id, chưa kiểm tra không có
  dữ liệu phát sinh sau lượt thất bại, PDF/PNG hợp lệ, rỗng/quá cỡ, download hoặc đầy đủ grants/RLS.
- Rate limit local: người dùng xác nhận **401 → 401 → 429**, đã tắt Uvicorn thử nghiệm.
  Không suy ra đã kiểm tra proxy thật hoặc nhiều worker/instance.
- Vector scratch: người dùng xác nhận 0001 → 0002 → draft 0003 và smoke test mới nhất thành công
  trên PostgreSQL **17.11** + pgvector **0.8.2**: cosine/thứ tự, FK/UNIQUE, ACL đủ **25 cột**,
  PUBLIC/anon/authenticated/service_role, RLS, verified_active và rollback sạch. Đây không phải
  bằng chứng cloud; agent không chạy lại SQL hoặc tạo dữ liệu trong đợt bàn giao.

**CI:** backend workflow đã thêm PR `dev`/`main`, giữ path filters và bỏ `|| true` cùng điều kiện
bỏ qua pytest. PyYAML/trigger matrix và kiểm tra Bash local trước đây xác nhận pytest lỗi trả 1,
không có test trả 5, không bị biến thành thành công. **Chưa xác minh runner GitHub Actions thực tế**.
Frontend workflow vẫn chỉ nhắm main; không tự sửa trong phần Backend CI.

Các giới hạn thật còn lại được giữ trong [CONTRACT_UPLOAD.md](CONTRACT_UPLOAD.md) và
[RATE_LIMIT.md](RATE_LIMIT.md). Chúng là bằng chứng còn thiếu, không tự thêm thành mọi
điều kiện bắt buộc đóng Tuần 1 nếu nhóm chưa thống nhất tiêu chí nghiệm thu đó.

## 3. Tài liệu review hiện tại và sửa chỗ không đồng nhất

Phạm vi file đã đối chiếu: README/AGENTS/PR template và hai workflow CI; API/AI contract,
DATABASE/DECISION_LOG/SYSTEM_ARCHITECTURE, frontend integration, acceptance criteria;
guide backend local, ROOMS_API, CONTRACT_UPLOAD, RATE_LIMIT và TEST_ACCOUNT_LOGIN.
Code đối chiếu gồm main/router, endpoints rooms/contracts, core config/security/errors,
rate limiter/middleware, schemas rooms/contracts, service/repository contract và truy vấn
public_room_versions trong repository rooms; chạy toàn bộ app/tests. Draft 0003 và smoke test
đã được rà soát, nhưng không sửa schema hoặc thực thi SQL trong đợt bàn giao này.

- API_CONTRACT §7 đã có POST tạo review và GET chung cho status/report; §8 có enum,
  nullability và error codes. AI_INTERFACE_CONTRACT §5–6 có ba tầng, JSON, bound và validators.
- Code backend chỉ có schema rooms/contracts/errors; chưa có Pydantic report/candidate
  hoặc endpoint review. Không biết nhóm AI có artifact ở repo riêng chưa; cần xin/đối chiếu.
- Đã bỏ ghi chú NEEDS DECISION lỗi thời ở AI contract, D-15 và DATABASE về lỗi schema:
  chính D-15 và API §8.4 đã chốt failed / SCHEMA_VALIDATION_FAILED, report=null.
  Không tạo status/code mới cho phần baseline này.
- Làm rõ câu AC-AI-17 theo D-15: degraded không tự buộc undetermined; chỉ thiếu bằng chứng
  mới bắt buộc undetermined. Đây là đồng bộ câu chữ, không thay quyết định rủi ro đã duyệt.
- [REVIEW_API_PROPOSAL.md](../api/REVIEW_API_PROPOSAL.md) tách B (baseline) và P (đề xuất):
  exact POST body/response, replay status, key format, lỗi chưa ready và chi tiết model Pydantic.

## 4. File local được bảo vệ và hướng dẫn repo

| File | Nội dung local đã kiểm tra | Đề xuất xử lý riêng, chưa thực hiện |
| --- | --- | --- |
| BACKEND_GUIDE.md | Guide trong HEAD có 332 dòng, local còn 5 dòng ghi chú DEMO; diff +5/-332, không đưa giá trị ghi chú vào bàn giao | Người dùng review riêng và bảo toàn ghi chú local trước khi biên tập lại guide chuẩn; không tự restore hoặc commit bản bị cắt ngắn |
| ROOMS_API.md | Chỉ thêm --no-proxy-headers vào lệnh Uvicorn local so với HEAD | Hợp với hướng dẫn limiter; có thể review/commit docs riêng khi được phép, không gom vào lượt này |
| TEST_ACCOUNT_LOGIN.md | Chỉ thêm --no-proxy-headers vào lệnh Uvicorn local so với HEAD | Xử lý cùng thay đổi hướng dẫn local ở trên, sau khi người dùng duyệt |
| AGENTS.md | Đã rà soát theo chính sách nhóm: Clean Code/OOP/SOLID khi phù hợp, security, testing, migration mới, rate limit và PR vào dev; D-16 BKAI 768 chiều | Được đưa vào phạm vi commit bàn giao theo yêu cầu finalize, không thay nội dung hoặc tự suy ra schema/pipeline đã được duyệt |

Ba tài liệu Backend được bảo vệ giữ nguyên hash và không được stage/commit trong đợt này.
Không in giá trị bí mật hoặc đọc `.env` thật. AGENTS được review nội dung trước khi stage riêng.

## 5. Các việc chính xác còn lại để đóng Tuần 1

1. Backend/AI/Frontend duyệt các mục P và ghi owner/version/ngày xác nhận trong proposal.
2. Nhóm AI cung cấp hoặc xác nhận artifact Pydantic tương thích ba tầng; backend đối chiếu
   trường, enum, bound, validator và fixture synthetic. Không coi tài liệu Markdown là model đã test.
3. Nhóm trưởng chốt rằng mục thống nhất contract đã Done; giữ các giới hạn kiểm thử thật
   chưa xác minh ở trên, quyết định mức kiểm tra bổ sung trước demo thay vì tự báo đã đạt.
4. Review riêng ba tài liệu local được bảo vệ; không gom chúng vào commit bàn giao.
5. Quan sát lần chạy Backend CI thực tế trên PR dev sau khi được tạo; không coi kiểm tra Bash/pytest
   local là GitHub Actions xanh. Nhóm chốt yêu cầu Frontend CI cho PR dev ở tác vụ riêng.
6. AI/nhóm trưởng duyệt model revision, segmenter/version, chunking, normalization/retrieval,
   corpus/reviewer, quyền ingest và vòng đời snapshot trước khi triển khai 0003 trên cloud.

Không cần triển khai endpoint review, worker, OCR, LLM, RAG hay tạo schema/migration review
để thay thế việc thống nhất contract trong phạm vi Backend Tuần 1.

## 6. Tạo PR sau khi hoàn tất và được phép commit/push

README và AGENTS local đã thống nhất đích **dev**; PR template không hardcode main.
Backend workflow đã sửa trigger/failure propagation nhưng chưa có bằng chứng chạy GitHub Actions.
Không tích ô CI đã đạt trước khi có kết quả. Schema 0003 chỉ nằm ở drafts; không tự áp dụng cloud.

1. Giữ `feat/backend-db-storage`, kiểm tra status và diff, không checkout sang dev/main.
2. Stage riêng các file đã review; không dùng git add . hoặc git commit -a để tránh gom
   ba tài liệu được bảo vệ. Tách CI, vector draft và handoff bằng file/hunk; kiểm tra diff staged và secrets.
3. Sau commit, push bình thường lên origin/feat/backend-db-storage, không force push.
4. Trên GitHub chọn New pull request: **base dev**, **compare feat/backend-db-storage**.
   Xem toàn bộ Files changed; xác nhận base/diff phù hợp, không tự rebase/reset để sửa lịch sử.
5. Dùng **Draft PR**, kiểm tra PR cùng head/base để tránh trùng. Điền [.github/pull_request_template.md](../../.github/pull_request_template.md): nền tảng,
   rooms/upload/rate limit và tài liệu giao diện review; ghi rõ review API chưa triển khai,
   tests mock/local khác kết quả dev thật, các điểm P và giới hạn còn lại. Chỉ đánh dấu
   các mục checklist đã có bằng chứng. Gửi nhóm review, **không tự merge**.

Nếu máy không có gh hoặc chưa đăng nhập, không cài thêm công cụ; kiểm tra PR trên GitHub rồi tạo Draft
thủ công. Nội dung đã chuẩn bị tại [WEEK1_DRAFT_PR.md](WEEK1_DRAFT_PR.md).
Commit/push/PR phải được báo bằng SHA/URL/kết quả quan sát thực tế, không suy ra từ tài liệu này.
