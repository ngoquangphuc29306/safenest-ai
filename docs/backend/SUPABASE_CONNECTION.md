# KẾT NỐI SUPABASE — Hướng dẫn cài đặt & kiểm tra

**Mốc:** 1 — Cấu hình và lớp kết nối Supabase (Data API + Storage)  
**Nhánh:** `feat/backend-db-storage`  
**Cập nhật:** Không tạo API endpoint, không gọi dịch vụ thật, không thay đổi database từ xa.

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
pytest -v
```

### 2.3 Chạy linter và kiểm tra phụ thuộc
```powershell
cd backend
ruff check app
pip check
```

## 3. Phân biệt kết quả kiểm tra

| Kết quả | Ý nghĩa | Hành động cần thiết |
|---------|---------|---------------------|
| `missing_config` | Thiếu `SUPABASE_URL` hoặc `SUPABASE_SERVICE_ROLE_KEY` | Điền vào `backend/.env` |
| `missing_bucket` | Bucket không tồn tại trên Supabase | Tạo bucket trên Supabase Dashboard |
| `connection_error` | Lỗi kết nối mạng hoặc Supabase không khả dụng | Kiểm tra kết nối internet, URL, key |
| `ok: true` | Kết nối thành công | Tiếp tục bước tiếp theo |

## 4. Lưu ý quan trọng

- Kiểm tra bucket **chưa chứng minh** upload file hoạt động. Bucket cần được tạo trên Supabase Dashboard trước.
- Không tạo bảng/bucket từ code này. Cần tạo thủ công trên Supabase Dashboard hoặc qua migration SQL riêng.
- Không đọc nội dung hợp đồng, không in dữ liệu người dùng hoặc khóa bí mật trong log/thông báo lỗi.
- Không tạo endpoint chẩn đoán công khai. `check_supabase_connection.py` chỉ chạy cục bộ từ Terminal.
- Vẫn chưa cài driver PostgreSQL trực tiếp (chỉ dùng Supabase Python client qua Data API).

## 5. Việc còn cần thực hiện trên Supabase

1. Tạo project Supabase (nếu chưa có).
2. Tạo bucket private: `contracts` (hoặc tên theo `SUPABASE_PRIVATE_BUCKET`).
3. (Tuỳ chọn) Tạo bucket public: `listing-images` (hoặc tên theo `SUPABASE_PUBLIC_BUCKET`).
4. Tạo bảng `listings` (và các bảng khác theo `docs/architecture/DATABASE.md`) thông qua migration SQL.
5. Cấp quyền RLS cho bảng nếu cần.
6. Cập nhật `backend/.env` với giá trị thật (không commit).
