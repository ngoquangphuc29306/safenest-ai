# Rate limit upload — dev một process

Đã triển khai cho `POST /api/v1/contracts`; đường dẫn có `/` cuối cũng qua kiểm tra IP.
Khớp đường dẫn có tính `root_path` do server cấu hình, không lấy tiền tố từ header client.
Chưa triển khai review, Redis, quota phân tán hoặc migration mới. Đây là lớp kiểm soát
nhận request, không thay đổi nghiệp vụ upload, schema database hay grants/RLS.

## Cấu hình mặc định đã được yêu cầu

| Biến môi trường | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `PREAUTH_IP_REQUESTS` | 60 | Request mỗi IP trước Auth |
| `PREAUTH_IP_WINDOW_SECONDS` | 60 | Cửa sổ IP, giây |
| `UPLOAD_USER_REQUESTS` | 5 | Request mỗi UUID user đã xác minh |
| `UPLOAD_USER_WINDOW_SECONDS` | 60 | Cửa sổ user, giây |
| `UPLOAD_MAX_INFLIGHT_PER_USER` | 1 | Upload đang xử lý mỗi user |
| `UPLOAD_MAX_INFLIGHT_TOTAL` | 2 | Upload đang xử lý toàn process |
| `UPLOAD_BUSY_RETRY_AFTER_SECONDS` | 2 | Thời gian đề nghị thử lại khi hết slot |
| `RATE_LIMIT_MAX_KEYS` | 10000 | Sức chứa chung khóa quota IP/user trong process |

Tất cả phải là số nguyên dương; cấu hình sai làm startup thất bại mà không in giá trị
đầu vào. Nạp cấu hình và tạo bộ đếm ở lifespan startup. Biến môi trường có sẵn ưu tiên hơn
dotenv theo cấu hình ứng dụng hiện có. Chỉ sửa cấu hình local khi bạn tự vận hành;
agent không đọc/sửa `.env` thật. `.env.example` chỉ chứa giá trị mẫu.

## Thứ tự và cách đếm

**IP → Supabase Auth → quota UUID user → slot user/process → multipart → xử lý upload → cleanup → trả slot.**

- Middleware ASGI chỉ xét POST upload, không đọc body. Mọi request qua cửa IP, có hoặc không
  có Bearer token, đều bị kiểm tra trước Auth. Token ngẫu nhiên không giúp bỏ qua quota IP.
- Sau Auth, lấy UUID đã xác minh từ dependency hiện có. Không dùng token/email hoặc owner
  trong body làm khóa user. Token mới của cùng user vẫn dùng chung quota.
- Cửa sổ trượt lưu timestamp monotonic; timestamp tại `now - window` đã hết hạn.
  Kiểm tra và cập nhật nằm trong lock dùng chung giữa các thread.
- Mỗi cửa chỉ thêm timestamp khi nó cho request qua. Lượt bị chặn ở cửa đó không gia hạn
  quota của cửa đó; các cửa trước đã cho qua vẫn tính lượt. Không hoàn quota khi bước sau lỗi.
  Vì vậy file hỏng, thiếu/sai xác thực và lỗi dịch vụ vẫn tiêu thụ quota IP; request đã qua
  quota user nhưng hết slot vẫn tiêu thụ quota user.
- Slot khác quota thời gian: hết cửa sổ không giải phóng upload đang chạy. Hết slot trả lỗi
  ngay, không xếp hàng chờ và không đọc multipart. Slot được giữ cả lúc nhận body, xử lý
  thread/subprocess và đóng file tạm. Không hoàn quota thời gian khi trả slot.
- Nếu client ngắt khi đọc multipart, parser đóng spool trước khi trả slot. Nếu request task
  bị hủy khi worker chạy, route chờ tác vụ thật và cleanup kết thúc rồi mới thoát dependency.
  AnyIO cancellation và native `asyncio.Task.cancel()` đều được kiểm thử; release theo token
  là idempotent, gọi lặp không giải phóng slot của công việc khác.

## 429 và lỗi bộ đếm

Vượt quota hoặc hết slot: **HTTP 429**, mã **RATE_LIMIT_EXCEEDED**, `Retry-After` là số giây
nguyên dương. Quota tính từ timestamp sắp hết hạn và làm tròn lên; hết slot dùng giá trị
đề nghị cấu hình, không đảm bảo slot trống ngay khi thời gian đó hết.

Envelope dùng cùng hàm dựng response với các lỗi API hiện có:

```json
{
  "error": {
    "code": "RATE_LIMIT_EXCEEDED",
    "message": "Too many requests. Try again later.",
    "request_id": "UUID được server sinh cho lỗi",
    "details": {}
  }
}
```

- Dọn khóa quota hết hạn khi cần cấp khóa mới, tỉa timestamp khi truy cập khóa có sẵn.
  Sức chứa tính cả khóa IP và user. Không có LRU loại khóa còn hiệu lực.
- Khi đầy, khóa mới nhận **503 / DEPENDENCY_UNAVAILABLE** trước các bước tiếp theo;
  khóa đã có vẫn chịu quota bình thường. Chỉ sau khi khóa hết hạn mới có chỗ cho khóa mới.
  Số lease đang chạy bị chặn riêng bằng giới hạn slot; không dọn lease theo TTL quota.
- Lỗi store không dự kiến: đóng admission, trả 503, không fallback sang counter mới/reset.
  Khởi động lại process mới tái tạo bộ đếm. Lỗi giải phóng slot sau upload đã hoàn tất không
  đổi response thành upload thất bại; ghi sự kiện an toàn và chặn request mới.
- Log limiter chỉ ghi sự kiện cố định; không ghi token, email, user/IP, tên file, nội dung
  hợp đồng, headers hay exception/response thô. Không tự retry POST sau timeout/5xx vì kết
  quả ghi dữ liệu của upload có thể chưa xác định; giữ quy tắc bù trừ trong hướng dẫn upload.

## IP, proxy và giới hạn vận hành

Local không có proxy: chạy Uvicorn với **`--no-proxy-headers`**. Limiter không đọc
`X-Forwarded-For`, `X-Real-IP` hoặc `Forwarded`; dùng `request.client.host` và chuẩn hóa
IPv4/IPv6, kể cả IPv4-mapped IPv6. Không xác định được IP hợp lệ thì trả 503 trước Auth.

Khi có proxy thật, phải xác định topology, cấu hình trusted proxy IP/CIDR ở Uvicorn và
proxy phải xử lý header từ client đúng cách. Không tin mọi nguồn bằng `*` hoặc tự lấy
phần tử đầu X-Forwarded-For. Nhiều user dùng chung NAT sẽ dùng chung quota IP.

Hiện ứng dụng chưa gắn CORS middleware; không thay đổi cấu hình origin trong tác vụ này.
Khi cấu hình CORS cho frontend khác origin, cần expose `Retry-After` và cho CORS bao cả
response 429 từ middleware; giữ danh sách origin đã thống nhất, không mở wildcard.

**Chỉ dùng cho dev một process.** Restart/reload reset cả quota và slot. Mỗi worker/instance
có bộ đếm riêng, nên nhiều worker có thể vượt giới hạn tổng dự kiến. Không coi khóa thread
trong bộ nhớ là khóa liên process. Mã không tự phát hiện mọi cách triển khai nhiều worker.
Chưa có quota theo byte hoặc bảo vệ DDoS ở proxy; giới hạn file hiện có vẫn áp dụng.

Hủy request có thể phải chờ worker/cleanup lâu hơn thời điểm client đã ngắt. Hard kill
process không thể bảo đảm cleanup; quota/slot bộ nhớ mất theo process. Cần chốt timeout nhận
body, dịch vụ ngoài và graceful shutdown khi triển khai thật; không tự thêm timeout làm
nhả slot trong lúc thread/subprocess vẫn chạy.

Scope quota và slot được phân biệt bằng tên nội bộ, đủ để gắn policy review riêng sau này.
Không có endpoint review hoặc ngưỡng review mới trong lượt này. Khi nhiều instance,
cần store dùng chung, cập nhật nguyên tử, TTL và lease/recovery phù hợp; chưa tạo dịch vụ đó.

## Thử 429 local, không tạo hợp đồng hoặc gọi Supabase

Mở **terminal thử riêng** ở `backend`, dùng port 8001 để không ảnh hưởng backend đang chạy.
Đặt ngưỡng IP nhỏ cho lần thử; các mặc định trong code/file mẫu vẫn giữ nguyên:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
$env:PREAUTH_IP_REQUESTS='2'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1 --no-proxy-headers
```

Ở terminal khác, chạy đúng ba request **không Authorization, không file/body**:

```powershell
1..3 | ForEach-Object { curl.exe --noproxy '*' --silent --show-error --include --request POST http://127.0.0.1:8001/api/v1/contracts }
```

Mong đợi nếu ba request nằm trong 60 giây và process chưa nhận request khác:
**401, 401, 429**. Response cuối có `Retry-After` dương và envelope RATE_LIMIT_EXCEEDED.
Hai request đầu dừng vì thiếu token trước khi gọi Supabase; request cuối dừng trước Auth.
Không tạo file hoặc metadata hợp đồng. Không dùng token, mật khẩu, file cá nhân cho cách thử này.

Sau khi xong, Ctrl+C và đóng terminal thử. Nếu dùng lại terminal, xóa override bằng
`Remove-Item Env:PREAUTH_IP_REQUESTS`; khởi động lại để trở về mặc định 60. Việc chạy bằng
`PYTHON_DOTENV_DISABLED=1` chỉ dành cho terminal thử không cần Supabase này.

Quota user/slot kiểm tra bằng test giả lập, không gửi hàng loạt upload lên dev:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v app/tests/test_rate_limit.py
```

Test dùng clock giả, barrier/event cho tranh chấp, Auth/service giả lập, ASGI tại local và
một subprocess Python local để xác nhận hủy request không nhả slot sớm. Không sleep để
chờ cửa sổ, không gọi Supabase. Test upload hiện có tiếp tục dùng SDK/MockTransport và
parser thực để kiểm tra hồi quy. Chưa xác minh rate limit trên cloud, proxy thật, nhiều
worker/instance hoặc hiệu năng dưới tải thực tế.

Kết quả local ngày 2026-10-26: **240 test đạt**, gồm **49 test rate limit mới** và **47 test
upload hồi quy**. Ruff, pip check và git diff --check đạt. Còn cảnh báo Starlette deprecation
và quyền ghi pytest cache; không có test thất bại. Chưa chạy thủ công lệnh Uvicorn/curl ở trên;
kết quả HTTP trong test là qua ASGI local, không phải kết nối Supabase thật.

Cập nhật người dùng xác nhận ngày **2026-10-27**: đã tự chạy HTTP local, nhận đúng
**401 → 401 → 429**, sau đó tắt Uvicorn thử nghiệm. Đây là bằng chứng thủ công của người dùng,
không phải agent tự chạy lại server. Chưa xác minh proxy thật hoặc bộ đếm nhiều process.

## Contact: atomic admission trước RPC, chỉ đếm thành công

Contact giữ policy đã có: **20 successful disclosures / verified UUID / 3600 giây**,
cửa sổ trượt dùng monotonic. Đây là scope riêng, không thay cách đếm request upload.
Reservation được giữ **trước** get_listing_contact RPC bằng lock trong process;
success timestamps + pending reservations không vượt 20. Hết quota trả 429 envelope,
request_id và Retry-After dương, không gọi RPC. Nếu chỉ có pending, Retry-After=1 là gợi
ý thử lại, không phải thời điểm cam kết RPC hoàn tất.

Chỉ commit quota sau RPC thành công, response hợp lệ và listing ID khớp. Lỗi/exception,
kể cả cancellation truyền tới thao tác, release không tính success. Finalizer có token,
idempotent; pending không tự hết hạn theo cửa sổ khi sync RPC vẫn đang chạy. Mất kết nối
HTTP không dừng thread/RPC ngay: không nhả reservation chỉ vì waiter biến mất. Successful
ở đây là backend đã hoàn tất lookup/validation; không có delivery ACK từ thiết bị người dùng.

Khóa quota dùng chung capacity RATE_LIMIT_MAX_KEYS với các cửa sổ hiện có. Không loại
pending hoặc success chưa hết hạn để lấy chỗ; capacity/admission lỗi trả 503 fail closed.
Không log token, email, phone hoặc nội dung hợp đồng. **Chỉ một process**; restart/reload
mất bộ đếm, nhiều worker/instance không chia sẻ quota. Shared store cần thiết kế/duyệt riêng.

## Admin: tải ảnh version chờ duyệt — chưa có limiter (đã biết)

`GET /admin/listing-versions/{version_id}/images/{image_id}/content` (GAP-04, 2026-11-18) **không** nằm trong
`PreAuthRateLimitMiddleware` và không có quota riêng. Route chỉ cho tài khoản `admin` (FastAPI `require_admin` +
SQL `require_app_role`), bị chặn bởi cờ listing media, và mỗi request tải tối đa 5 MiB. Chấp nhận cho MVP vì admin
là người được tin cậy; nếu cấp quyền admin rộng hơn hoặc cần chống lạm dụng token admin bị lộ, nhóm cần chốt policy
riêng như với review. Không áp ngưỡng upload cho route này.
