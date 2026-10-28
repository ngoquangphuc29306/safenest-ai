# Upload hợp đồng — backend tuần 1

## Kết quả thủ công trên Supabase dev — người dùng xác nhận

Các kết quả dưới đây do người dùng tự kiểm thử trên **safenest-ai-dev** và báo lại;
agent không gọi Supabase, chạy lại migration hoặc upload trong lượt rà soát này.

| Trường hợp đã chạy | Kết quả đã quan sát |
| --- | --- |
| Áp dụng migration 0002 | SQL Editor báo **Success. No rows returned** |
| Đăng nhập tài khoản test và sao chép access token | Hoạt động thực tế |
| Upload JPEG hợp lệ | **HTTP 201**; người dùng kiểm tra metadata có `upload_status=ready` và thấy `source.jpg` trong Storage |
| Upload không gửi token | **HTTP 401**, mã `AUTHENTICATION_REQUIRED` |
| Upload file văn bản đặt tên `fake.pdf` | **HTTP 415**, mã `UNSUPPORTED_MEDIA_TYPE` |

**Giới hạn bằng chứng:** chưa đối chiếu `owner_id` với danh tính đăng nhập; chưa kiểm tra
database/Storage sau các lượt thất bại để xác nhận không phát sinh dữ liệu. Chưa thử thật
PDF/PNG hợp lệ, file rỗng hoặc quá dung lượng, toàn bộ grants/RLS, tải xuống hay luồng
bù trừ khi Storage/database lỗi. Các test giả lập bên dưới không thay thế các kiểm tra này.
Đã có implementation nội bộ cho **Stage 1 extraction/OCR** (`PyMuPDF` + Gemini Vision),
nhưng upload endpoint vẫn không tự gọi OCR. Chưa có worker review, public review endpoint,
LLM/RAG runtime hoặc đối soát/dọn upload tự động.

## Baseline và các lựa chọn đề xuất

Theo `API_CONTRACT.md` v1.3: **POST /api/v1/contracts**, multipart PDF/JPEG/PNG tối đa
20 MiB, yêu cầu xác thực; trả **201** khi đã lưu cả tài nguyên hợp đồng và file private.
`DATABASE.md` xác định bảng contracts, owner và metadata/deletion state. Repo chưa có
Auth dependency hay bảng contracts trước tác vụ này. Bản local BACKEND_GUIDE.md được
giữ nguyên; quy chuẩn triển khai được đối chiếu thêm với bản guide đã commit.

Những phần sau là **đề xuất triển khai chờ nhóm thống nhất**, chưa sửa baseline API:

- Một multipart field `file` duy nhất; không nhận owner_id, storage path hay Content-Type
  do form quyết định. Sai field/missing file: 422; thừa field/file hoặc multipart hỏng: 400.
- Response `ContractCreated`: contract_id, original_filename, detected_content_type,
  size_bytes, deletion_status=active, created_at. Không trả owner_id, upload_status,
  storage_path, URL public/signed hoặc khóa. Tên gốc chỉ giữ basename, loại control
  characters, cắt tối đa 240 ký tự; frontend vẫn phải escape khi hiển thị tên.
- Dùng Supabase Auth `get_user(access_token)` để xác minh trực tuyến, không chỉ decode JWT.
  Owner lấy từ UUID user trả về, role Auth phải authenticated. Không yêu cầu application
  role tenant/landlord riêng để upload tài liệu của chính mình. Service-role credential
  cấu hình và token sb_secret không được dùng làm user login. Không gọi sign_in/set_session
  trên singleton service client, không đổi credential dùng để ghi DB/Storage.
- Dùng pypdf/Pillow để kiểm tra cấu trúc. PDF encrypted, không có trang hoặc trên 500 trang;
  ảnh nhiều frame hoặc trên 20 triệu pixel; parser vượt 10 giây: từ chối 415. Đây là các
  guard bổ sung cần nhóm duyệt. File hợp lệ nhưng khai sai MIME/đuôi vẫn được nhận theo
  nội dung thực, storage extension được server xác định. File chỉ có signature nhưng hỏng
  cấu trúc bị từ chối. PDF strict có thể từ chối tài liệu mà trình đọc khác tự sửa được.
- Request tổng tối đa **20 MiB + 64 KiB** để chừa multipart overhead; file thực tối đa
  **20 MiB**, kể cả không có hoặc khai sai Content-Length. Multipart headers tối đa
  16 KiB và boundary tối đa 200 byte. ASGI chunks được chia tối đa 64 KiB trước parser.
  Parser spool tối đa 1 MiB RAM rồi chuyển file tạm; copy file đọc từng 64 KiB, không
  read toàn bộ upload vào RAM. File tạm được đóng/xóa sau xử lý hoặc lỗi.
- Validation chạy trong subprocess local tách biệt, timeout 10 giây; kiểm tra PDF page tree,
  giới hạn giải nén zlib 32 MiB và page-tree entries 2000. Không render PDF/extract text,
  không OCR, không thực thi script trong PDF, không gọi dịch vụ từ subprocess. Giới hạn
  input/pixel/time không phải OS sandbox hoặc hạn mức RSS tuyệt đối; cần thêm giới hạn
  tài nguyên/concurrency ở deployment và đánh giá parser/malware trước production.
- Thêm upload_status pending/ready/cleanup_required và updated_at để theo dõi ghi dở dang.
  Không trộn upload_status với deletion_status hoặc trạng thái AI review.
- Các mã lỗi EMPTY_FILE, FILE_TOO_LARGE, INVALID_MULTIPART, UNSUPPORTED_MEDIA_TYPE,
  AUTHENTICATION_REQUIRED và cách bù trừ dưới đây là catalog đề xuất cần nhóm chốt.

## Luồng lưu và bù trừ

Trước luồng này có **IP → Auth → quota user → slot**, tất cả trước multipart.
Rate limit dev một process: IP 60/60 giây; user đã xác minh 5/60 giây; 1 upload/user,
2 upload/process. Vượt giới hạn trả **429 / RATE_LIMIT_EXCEEDED** và `Retry-After` dương;
hết slot đề nghị 2 giây. Store đầy/lỗi trả 503. Cách đếm, giới hạn bộ nhớ, hủy request
và cách thử không tạo hợp đồng tại [RATE_LIMIT.md](RATE_LIMIT.md). Restart/reload reset
bộ đếm; chưa dùng chung giữa worker/instance và chưa kiểm thử rate limit trên cloud.

1. Dependency xác minh Bearer user **trước khi parse body**, sau cửa kiểm tra IP.
   Thiếu/token không hợp lệ trả 401 khi chưa bị chặn bởi quota IP;
   với WWW-Authenticate: Bearer; Auth outage/lỗi provider chưa xác định: 503.
2. Parse/đếm byte, kiểm tra file rỗng (422), signature và parser. Không tin filename/MIME.
3. Kiểm tra `SUPABASE_PRIVATE_BUCKET` bằng contracts; gọi get_bucket để xác nhận id đúng
   và public là False. Nếu không chắc private, dừng; không tự đổi cấu hình bucket.
4. Server sinh UUID hợp đồng và path `{verified-owner-uuid}/{contract-uuid}/source.ext`.
   Ghi metadata pending trước để có dấu vết bền vững; nếu DB không ghi được, không upload.
5. Upload vào bucket contracts, upsert=false, content type do parser xác định; dùng file
   stream, không phát public URL. Sau upload thành công, cập nhật đúng id+owner+pending
   sang ready và kiểm tra metadata trả về. **Chỉ lúc này trả 201**.
6. Nếu upload/finalize lỗi: đánh dấu cleanup_required theo id+owner trước khi xóa object
   chính xác của lần này, rồi xóa metadata failed-upload nếu remove thành công.
   Không xóa theo prefix hoặc bucket; không xóa object có sẵn khi Storage báo 409 conflict.
7. Mark-cleanup/remove/discard thất bại: trả lỗi 500/503, ghi log sự kiện cố định kèm UUID
   contract do server sinh; không log exception, token, URL, filename hay nội dung file.
   Record pending/cleanup_required được giữ để đối soát. Một insert timeout có thể đã
   commit pending row dù chưa nhận response; không có file được upload trong trường hợp đó.
8. **Kết quả commit chưa xác định:** nếu finalize đã commit nhưng response timeout, mark-cleanup
   thành công sẽ chặn record rồi mới xóa file. Nếu database vẫn mất kết nối, không đoán rồi
   xóa file có thể đã hoàn tất. Có thể còn row ready + object dù request trả lỗi; log
   reconciliation_required và metadata là dấu vết để vận hành kiểm tra. Chưa có worker tự
   đối soát/dọn. Không tuyên bố Storage + PostgreSQL là một transaction hay luôn rollback được.

API chỉ upload một tài liệu, không tự tạo OCR/review/job. Extraction hiện là service nội bộ
để worker tương lai gọi sau khi xác thực owner, `upload_status=ready` và deletion state.
Chưa có GET contracts, download,
review hoặc DELETE hợp đồng. Endpoint tương lai phải check owner, upload_status=ready
và deletion_status phù hợp trước khi đọc/cấp URL/tạo review. Không dùng quyền admin để
cho đọc hợp đồng người khác. POST upload chưa có idempotency/retry contract của nhóm;
frontend không tự retry mù quáng sau timeout vì có thể tạo bản trùng.

## Trạng thái migration và cách áp dụng cho môi trường mới

Người dùng xác nhận đã áp dụng **0002_contract_upload.sql** trên **safenest-ai-dev**;
SQL Editor báo **Success. No rows returned**. **Không chạy lại 0002 trên dev này**.
Upload JPEG thật đã đạt kết quả nêu ở đầu tài liệu; đầy đủ grants/RLS vẫn chưa xác minh.
Agent không chạy SQL hoặc kết nối Supabase trong bước này.

Với môi trường mới chưa áp dụng: chạy 0002 sau 0001 bằng database owner khi được duyệt.
Không sửa/chạy lại 0001. Nếu contracts đã tồn tại, dừng đối chiếu schema thay vì
dùng IF NOT EXISTS che sai lệch. Migration có transaction và NOTIFY reload schema.

- Tạo contracts với FK auth.users, UNIQUE path, byte/type/path constraints, owner/time
  index và index cho bản ghi upload chưa ready. Không chèn auth.users hoặc tạo bucket.
- RLS bật, default-deny cho anon/authenticated; service_role được SELECT, INSERT các cột
  upload, UPDATE duy nhất upload_status, DELETE có trigger chỉ cho cleanup_required.
  Không mở grants/policies Storage hoặc các bảng đã có. Backend vẫn phải check ownership
  vì service key bypass RLS; đây không phải owner RLS policy cho client gọi trực tiếp.
- Trigger metadata immutable và các chuyển trạng thái upload; chưa cho API thay đổi
  normal deletion lifecycle. Khi triển khai DELETE contracts cần migration tiếp theo
  điều chỉnh guard/grants theo thiết kế xóa, không bỏ trigger để vượt lỗi.
- Agent chưa thực thi migration trên PostgreSQL local; người dùng đã áp dụng trên dev
  như ghi ở trên. Chưa chạy đầy đủ negative authorization test trên local hoặc dev.
  Unit test HTTP không chứng minh constraints/grants/RLS đã hoạt động trên project.

## Thử bằng /docs (chỉ người vận hành thực hiện sau khi được phép ghi trên dev)

Agent **không upload, tạo metadata hoặc gọi Supabase thật** trong lượt này. Các bước
dưới là hướng dẫn thử; chỉ các trường hợp được ghi rõ ở đầu tài liệu đã có kết quả thực tế
do người dùng xác nhận. Các kết quả mong đợi khác chưa được coi là đã kiểm thử thật.

1. Review/duyệt các đề xuất; chỉ áp dụng 0002 nếu môi trường thử chưa chạy migration này.
   `safenest-ai-dev` đã áp dụng theo xác nhận của người dùng, không chạy lại.
   Xác nhận bucket contracts private. Không upload hợp đồng thật chứa thông tin nhạy cảm
   trong lần kiểm tra ban đầu; dùng PDF/ảnh giả do bạn tạo.
2. Cài requirements bằng Python .venv. Mở terminal riêng có cấu hình ứng dụng; nếu terminal
   đang bật PYTHON_DOTENV_DISABLED từ lần test, mở terminal mới cho cấu hình dotenv hoạt động.
3. Từ backend, chạy `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-proxy-headers`.
   Reload reset quota; không dùng reload khi muốn giữ cửa sổ đếm trong lần thử rate limit.
4. Dùng [công cụ đăng nhập tài khoản test](TEST_ACCOUNT_LOGIN.md) để chép access token
   vào clipboard, không tạo lại tài khoản. Mở http://127.0.0.1:8000/docs. Authorize bằng **access_token của user đã đăng nhập
   qua Supabase Auth**. Không dùng anon key/service key/password làm Bearer token, không
   chụp/log token. HTTPBearer trong Swagger nhận token thuần, không thêm chữ Bearer lần nữa.
5. POST /api/v1/contracts -> Try it out -> chọn một file trong field file -> Execute.
   Mong đợi 201 và object chỉ có các trường dưới; không có path hoặc URL Storage:

```json
{
  "contract_id": "40000000-0000-4000-8000-000000000001",
  "original_filename": "sample.pdf",
  "detected_content_type": "application/pdf",
  "size_bytes": 431,
  "deletion_status": "active",
  "created_at": "2026-10-26T00:00:00Z"
}
```

6. Kiểm tra đúng metadata owner từ user đã xác minh và object private trên Dashboard
   bằng quyền vận hành. Không bật public bucket để thử download; chưa có API download.
7. Thử thiếu/token sai -> 401; rỗng -> 422; hơn 20 MiB -> 413; giả PDF/ảnh -> 415.
   Mô phỏng lỗi Storage/DB trong test local, không đổi grants/bucket trên dev để ép lỗi.
8. Ghi lại HTTP status và response an toàn. Upload thành công không chứng minh worker/AI,
   retention, scan malware hoặc toàn bộ RLS/grants. Không tự động retry POST sau lỗi.

## Kiểm thử local và phần còn thiếu

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
```

`test_contract_upload.py` dùng FastAPI + SDK Auth/Storage/PostgREST thật với MockTransport;
PDF/PNG/JPEG giả được tạo local và kiểm tra qua parser/subprocess thật. Không có cuộc gọi
dịch vụ từ xa. Bao phủ Auth, owner, giới hạn byte và temp cleanup, định dạng giả/hỏng,
PDF mã hóa, timeout, pixel guard, private bucket, lỗi từng bước và bù trừ/commit mơ hồ,
object conflict, metadata/state không lộ trong response. Các giới hạn nhỏ được thay trong
một số test để kiểm tra guard mà không tạo file khổng lồ; mặc định sản phẩm vẫn là 20 MiB.

Kết quả thủ công và các giới hạn về owner, lượt thất bại, định dạng/kích thước file,
grants/RLS và download được ghi rõ ở đầu tài liệu. Chưa kiểm chứng thời gian/giới hạn
parser với nhiều tài liệu thực tế, concurrency, gián đoạn process sau upload hoặc tổng
mức RAM của deployment. Chưa có đối soát tự động. Các đề xuất API/schema vẫn cần nhóm
thống nhất; việc thử trên dev không tự chuyển các đề xuất thành quyết định đã duyệt.
Thay đổi local của BACKEND_GUIDE.md được giữ nguyên và không nằm trong commit phần upload.

Kết quả mốc upload/đăng nhập trước khi thêm limiter ngày 2026-10-26: **191 test đạt**,
gồm **47 test upload** và **31 test công cụ đăng nhập**; Ruff gồm
app/scripts/các script chẩn đoán, pip check và git diff --check đạt. Hai cảnh báo còn lại
là Starlette deprecation và không ghi được pytest cache do quyền thư mục. Dependency
được thêm và kiểm thử trong .venv: python-multipart 0.0.32, Pillow 13.0.0, pypdf 6.21.2.
Không coi các test giả lập này là bằng chứng upload Supabase thật thành công.

Tham khảo cơ chế SDK/parser: [Supabase get_user](https://supabase.com/docs/reference/python/auth-getuser),
[pypdf strict parsing](https://pypdf.readthedocs.io/en/stable/user/robustness.html),
[Pillow Image](https://pillow.readthedocs.io/en/stable/reference/Image.html).
