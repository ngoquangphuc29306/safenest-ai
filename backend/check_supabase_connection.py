"""Công cụ kiểm tra kết nối Supabase (chạy từ Terminal, không tạo endpoint công khai).

Kiểm tra:
- Configuration: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY có đủ hay không.
- Database: đọc tối thiểu từ một bảng qua Supabase Data API (không dùng "SELECT 1").
- Storage: kiểm tra bucket private có tồn tại và là private hay không.

Phân biệt lỗi: thiếu cấu hình / thiếu bảng-bucket / lỗi kết nối.
Kiểm tra bucket chưa chứng minh upload file hoạt động.
"""

from __future__ import annotations

import os
import sys

from app.core.config import get_supabase_settings
from app.integrations.supabase.client import get_supabase_client
from app.integrations.supabase.storage import check_bucket_private

# Tên bảng dùng để kiểm tra Database (có thể override bằng biến môi trường)
DB_TABLE = os.getenv("SUPABASE_CHECK_TABLE", "listings")


def _classify_error(exc: Exception) -> tuple[str, str]:
    """Phân loại lỗi từ Supabase client mà không rò rỉ thông tin nhạy cảm.

    Trả về (error_type, error_message_safe).
    """
    msg = str(exc)
    lower = msg.lower()

    # Sai quyền / xác thực
    if any(k in lower for k in ("401", "403", "unauthorized", "forbidden", "permission", "invalid api key", "jwt")):
        return (
            "auth_error",
            "Lỗi xác thực hoặc quyền truy cập Supabase. Kiểm tra SUPABASE_SERVICE_ROLE_KEY.",
        )

    # Bảng không tồn tại / không tìm thấy resource
    if any(k in lower for k in ("404", "not found", "relation does not exist", "table", "could not find the table")):
        return (
            "missing_table",
            "Không tìm thấy bảng hoặc resource trên Supabase.",
        )

    # Lỗi mạng / kết nối
    return (
        "connection_error",
        f"Lỗi kết nối Supabase: {type(exc).__name__}",
    )


def check_database(table_name: str = DB_TABLE) -> dict:
    """Đọc tối thiểu từ một bảng qua Supabase Data API.

    Không giả định Supabase client chạy được SQL "SELECT 1".
    Dùng select trên bảng chỉ định, limit 1.
    """
    settings = get_supabase_settings()
    missing = settings.missing_fields
    if missing:
        return {
            "ok": False,
            "table": table_name,
            "error": "Thiếu cấu hình: " + ", ".join(missing),
            "error_type": "missing_config",
        }

    try:
        client = get_supabase_client()
        result = client.table(table_name).select("id").limit(1).execute()
        return {
            "ok": True,
            "table": table_name,
            "row_count": len(result.data or []),
            "error": None,
            "error_type": None,
        }
    except Exception as exc:  # noqa: BLE001 - cần phân biệt lỗi kết nối
        error_type, safe_message = _classify_error(exc)
        return {
            "ok": False,
            "table": table_name,
            "error": safe_message,
            "error_type": error_type,
        }


def main() -> int:
    print("=== KIỂM TRA KẾT NỐI SUPABASE ===\n")

    # 1. Cấu hình
    print("--- Cấu hình ---")
    settings = get_supabase_settings()
    if not settings.is_configured:
        print(f"CHƯA CẤU HÌNH: thiếu {', '.join(settings.missing_fields)}")
        print("Hãy điền vào backend/.env (không commit giá trị thật).")
    else:
        print("Cấu hình Supabase: OK (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY có giá trị)")

    # 2. Database
    print("\n--- Database ---")
    db_result = check_database()
    if db_result["ok"]:
        print(f"Database (bảng '{db_result['table']}'): OK ({db_result['row_count']} dòng đọc được)")
    else:
        print(f"Database (bảng '{db_result['table']}'): LỖI - {db_result['error']}")
        print(f"Loại lỗi: {db_result['error_type']}")

    # 3. Storage
    print("\n--- Storage (bucket private) ---")
    storage_result = check_bucket_private()
    if storage_result["ok"]:
        print(f"Bucket ('{storage_result['bucket']}'): tồn tại, private={storage_result['is_private']}")
    else:
        print(f"Bucket ('{storage_result['bucket']}'): LỖI - {storage_result['error']}")
        print(f"Loại lỗi: {storage_result['error_type']}")

    print("\n--- LƯU Ý ---")
    print("- Kiểm tra bucket chưa chứng minh upload file hoạt động.")
    print("- Không tạo endpoint chẩn đoán công khai.")
    print("- Không đọc nội dung hợp đồng, không in dữ liệu người dùng hoặc khóa.")

    all_ok = db_result["ok"] and storage_result["ok"]
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
