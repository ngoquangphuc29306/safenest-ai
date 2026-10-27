# KẾT NỐI SUPABASE — Hướng dẫn cài đặt & kiểm tra

**Mốc:** 1 — Cấu hình và lớp kết nối Supabase (Data API + Storage)  
**Nhánh:** `feat/backend-db-storage`  
**Cập nhật 2026-10-25:** Người dùng đã áp dụng migration và tự xác nhận kiểm tra thật trên `safenest-ai-dev`. Không tạo API endpoint chẩn đoán công khai.

## Trạng thái mốc database/storage

- Người dùng đã áp dụng `backend/migrations/0001_listing_foundation.sql` lên `safenest-ai-dev`.
  Không chạy lại migration này trên project đó.
- Kiểm tra thật do người dùng chạy: Database `listings` **OK, 0 dòng**;
  Storage `contracts` **tồn tại, private=True**.
- Kết quả trên xác nhận đọc bảng và metadata bucket, chưa xác nhận SQL smoke test,
  luồng ghi/kiểm duyệt, hành vi grants/RLS hoặc upload/download file.
- SQL smoke test trong `backend/migrations/tests/0001_listing_foundation_smoke.sql`
  chưa được chạy; chỉ dành cho Supabase local dùng thử, có rollback fixture.
- Các kiểm tra Python dùng mock, không thay thế kiểm tra Supabase thật.

Chi tiết schema, quyền và giới hạn xác minh: [hướng dẫn migration](../../backend/migrations/README.md).

## 1. Cấu hình cần thiết

Tạo file `backend/.env` từ `backend/.env.example` và điền các giá trị sau (không commit file này):

| Biến môi trường | Mục đích | Ví dụ mẫu |
|-----------------|----------|-----------|
| `SUPABASE_URL` | Endpoint Supabase project | `https://xxx.supabase.co` |
| `SUPABASE_ANON_KEY` | Key công khai cho Supabase Auth | `eyJ...` |
| `SUPABASE_SERVICE_ROLE_KEY` | Key đặc quyền backend (bypass RLS) | `eyJ...` |
| `SUPABASE_PRIVATE_BUCKET` | Tên bucket private lưu hợp đồng | `contracts` |
| `SUPABASE_PUBLIC_BUCKET` | Tên bucket public lưu ảnh phòng | `listing-images` |

Biến `APP_ENV` và `CORS_ORIGINS` đã có trong `.env.example`.

## 2. Cách chạy kiểm tra kết nối

### 2.1 Chạy từ Terminal
```powershell
cd backend
python check_supabase_connection.py
```

Kết quả sẽ hiển thị trạng thái của:
- **Cấu hình:** Có đủ `SUPABASE_URL` và `SUPABASE_SERVICE_ROLE_KEY` hay không.
- **Database:** Đọc tối thiểu từ bảng `listings` (có thể override qua biến `SUPABASE_CHECK_TABLE`).
- **Storage:** Kiểm tra bucket `SUPABASE_PRIVATE_BUCKET` có tồn tại và là private hay không.

### 2.2 Chạy unit test (mock, không gọi Supabase thật)
```powershell
cd backend
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -m pytest -v
```

### 2.3 Chạy linter và kiểm tra phụ thuộc
```powershell
cd backend
.\.venv\Scripts\python.exe -m ruff check app check_supabase_connection.py diagnose_supabase_storage.py
.\.venv\Scripts\python.exe -m pip check
```

## 3. Phân biệt kết quả kiểm tra

| Kết quả | Ý nghĩa | Hành động cần thiết |
|---------|---------|---------------------|
| `missing_config` | Thiếu `SUPABASE_URL` hoặc `SUPABASE_SERVICE_ROLE_KEY` | Điền vào `backend/.env` |
| `missing_bucket` | Không tìm thấy bucket mục tiêu trong project/danh sách trả về | Kiểm tra hostname, tên bucket và quyền trước khi kết luận cần tạo bucket |
| `missing_table` | Không tìm thấy bảng qua Data API | Kiểm tra project, migration và schema cache |
| `bucket_not_private` | Bucket tồn tại nhưng public | Kiểm tra yêu cầu bảo mật bucket |
| `auth_error` | Lỗi xác thực hoặc quyền | Kiểm tra cấu hình quyền ở backend |
| `api_error` / `programming_error` / `unknown_error` | Lỗi API, lập trình hoặc chưa xác định | Dùng loại exception và mã/status an toàn để chẩn đoán |
| `connection_error` | Lỗi kết nối mạng hoặc Supabase không khả dụng | Kiểm tra kết nối internet, URL, key |
| `ok: true` | Kết nối thành công | Tiếp tục bước tiếp theo |

## 4. Lưu ý quan trọng

- Kiểm tra bucket **chưa chứng minh** upload file hoạt động. Bucket cần được tạo trên Supabase Dashboard trước.
- Không tạo bảng/bucket từ code này. Cần tạo thủ công trên Supabase Dashboard hoặc qua migration SQL riêng.
- Không đọc nội dung hợp đồng, không in dữ liệu người dùng hoặc khóa bí mật trong log/thông báo lỗi.
- Không tạo endpoint chẩn đoán công khai. `check_supabase_connection.py` chỉ chạy cục bộ từ Terminal.
- Vẫn chưa cài driver PostgreSQL trực tiếp (chỉ dùng Supabase Python client qua Data API).

## 5. Phần chưa xác minh

1. Chạy SQL smoke test trên môi trường local dùng thử, kiểm tra grants/RLS, trigger và RPC.
2. Kiểm tra upload/download bằng backend có xác thực; chưa có bằng chứng hoạt động.
3. Kiểm thử API đọc danh sách/chi tiết và phân quyền thực tế khi các endpoint được triển khai.

Không cần tạo lại `contracts` hoặc chạy lại migration đã áp dụng chỉ để kiểm tra kết nối.
