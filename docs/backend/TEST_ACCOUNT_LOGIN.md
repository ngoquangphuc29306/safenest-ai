# Đăng nhập tài khoản test để dùng Swagger

`backend/scripts/login_test_user.py` chỉ đăng nhập email/password của **tài khoản Auth đã có**.
Công cụ `create_demo_auth_user.py` tạo tài khoản mới nên không được dùng thay cho bước này.
Không cần tạo lại tài khoản, sửa quyền hoặc chạy lại migration.

## Chuẩn bị

1. Trong Dashboard, chọn đúng **safenest-ai-dev**. Lấy hostname từ Project URL của project
   này, ví dụ `TEN_PROJECT_DEV.supabase.co`; không kèm `https://`, đường dẫn hay dấu `/`.
   Đối chiếu trực tiếp Dashboard, không tự suy ra hostname mong đợi từ cấu hình đang chạy.
2. Công cụ dùng cấu hình hiện tại của ứng dụng: `SUPABASE_URL` và
   `SUPABASE_PUBLISHABLE_KEY` (ưu tiên) hoặc `SUPABASE_ANON_KEY` (legacy anon JWT).
   Không dùng `SUPABASE_SERVICE_ROLE_KEY` hoặc `sb_secret_...` làm public key/token người dùng.
   Công cụ không yêu cầu service key để đăng nhập. Nếu public key cấu hình sai, công cụ dừng;
   không tự chuyển sang service key. Không gửi giá trị key cho người khác để nhờ kiểm tra.
3. Biến môi trường PowerShell có sẵn được ưu tiên hơn `.env` do cấu hình dùng
   `load_dotenv(override=False)`. Nếu hostname không khớp, kiểm tra cấu hình tại máy;
   đừng đổi `--expected-host` sang project khác chỉ để vượt kiểm tra.
4. Mở PowerShell tương tác, vào thư mục `backend`, dùng Python `.venv` đã cài requirements.
   Nếu terminal đang đặt `PYTHON_DOTENV_DISABLED=1` từ lần chạy test, mở terminal mới để
   ứng dụng nạp cấu hình local bình thường. Không đưa email/password/token vào lệnh,
   lịch sử terminal, file hay tài liệu. Chỉ dùng tài khoản test đã có, có email được xác nhận
   nếu cấu hình Auth yêu cầu. Luồng này chưa hỗ trợ MFA.

## Chạy một dòng từ backend

Thay **TEN_PROJECT_DEV.supabase.co** bằng hostname dev đã đối chiếu Dashboard:

```powershell
.\.venv\Scripts\python.exe -m scripts.login_test_user --expected-host TEN_PROJECT_DEV.supabase.co --copy-access-token
```

Sau khi cấu hình/hostname được kiểm tra, công cụ hỏi email rồi hỏi mật khẩu bằng `getpass`
(không hiển thị ký tự). Nếu terminal không hỗ trợ nhập ẩn, công cụ dừng thay vì nhập có echo.
Không pipe hoặc redirect mật khẩu vào chương trình.

Khi thành công, **chỉ access_token** được chép vào clipboard Windows; terminal chỉ thông báo
kết quả. Không chép refresh_token. Client Auth là client mới dùng public key, tắt tự refresh
và lưu phiên, dùng memory storage; không gọi singleton service client, không tạo/sửa user,
không gọi database/storage. HTTP redirect bị tắt. Mọi lỗi chỉ trả thông báo chung, không
in exception, response, key hoặc token. Nếu clipboard thất bại, token không được in ra
để thay thế; khắc phục clipboard rồi chạy lại.

Nếu bỏ `--copy-access-token`, công cụ vẫn đăng nhập nhưng không xuất hoặc lưu token,
nên không dùng chế độ đó để lấy token cho Swagger.

## Dán vào /docs

1. Chạy backend trong terminal riêng:
   `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`.
2. Mở `http://127.0.0.1:8000/docs`, chọn **Authorize**, dán từ clipboard vào ô HTTPBearer.
   Chỉ dán token, không thêm chữ `Bearer`. Chọn Authorize rồi đóng hộp thoại.
3. Thử upload theo [CONTRACT_UPLOAD.md](CONTRACT_UPLOAD.md) khi bạn chủ động muốn ghi
   dữ liệu test lên dev. Đăng nhập thành công không chứng minh upload hoặc grants/RLS đúng.
4. Khi xong, dùng **Logout** trong Swagger và xóa clipboard bằng
   `Set-Clipboard -Value ''`. Lệnh này chỉ thay nội dung clipboard hiện tại; nếu Windows
   bật lịch sử/đồng bộ clipboard, tự xóa bản sao trong lịch sử và tránh đồng bộ token.
   Không dán token vào chat, ảnh chụp hay công cụ ghi log. Logout trong Swagger không thu hồi
   phiên Supabase; token hết hạn thì đăng nhập lại bằng công cụ, không tự refresh ngầm.

## Mức kiểm chứng

- Người dùng xác nhận **đăng nhập tài khoản test và sao chép access token hoạt động
  thực tế** trên dev. Không đưa email, mật khẩu hoặc token của lần thử vào tài liệu.
- Agent chưa đăng nhập thật, chưa thao tác clipboard thật và không đọc `.env` thật.
- Test dùng SDK Supabase đang cài với `httpx.MockTransport`; prompts và subprocess
  clipboard được giả lập. Bao phủ public key/legacy anon, chặn service key, hostname/URL
  sai trước khi hỏi mật khẩu, chỉ gọi password sign-in, không lưu phiên, không theo redirect,
  không xuất thông tin nhạy cảm, chỉ chuyển access token qua stdin cho clipboard.
- Người dùng cũng xác nhận upload JPEG trả HTTP 201, metadata `upload_status=ready`
  và có `source.jpg` trong Storage; không token trả HTTP 401 / `AUTHENTICATION_REQUIRED`,
  văn bản đặt tên `fake.pdf` trả HTTP 415 / `UNSUPPORTED_MEDIA_TYPE`.
  Chưa xác minh `owner_id`, dữ liệu còn lại sau lượt thất bại, PDF/PNG hợp lệ, file rỗng,
  quá dung lượng hoặc toàn bộ grants/RLS. Xem [kết quả và giới hạn upload](CONTRACT_UPLOAD.md).
- Kết quả local ngày 2026-10-26: **31 test công cụ đăng nhập đạt**, toàn bộ suite
  **191 test đạt**; Ruff, pip check và git diff --check đạt. Còn cảnh báo Starlette
  deprecation và pytest không ghi được cache do quyền thư mục; không có test thất bại.

Chạy test từ backend, vô hiệu hóa việc nạp `.env` thật trong terminal test riêng:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v app/tests/test_test_account_login.py
```

Tham khảo: [Supabase password sign-in](https://supabase.com/docs/reference/python/auth-signinwithpassword),
[khởi tạo Python client](https://supabase.com/docs/reference/python/initializing),
[PowerShell Set-Clipboard](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/set-clipboard?view=powershell-5.1).
