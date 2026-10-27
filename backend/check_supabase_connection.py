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
from app.integrations.supabase.errors import classify_error, error_metadata
from app.integrations.supabase.storage import check_bucket_private

# Tên bảng dùng để kiểm tra Database (có thể override bằng biến môi trường)
DB_TABLE = os.getenv("SUPABASE_CHECK_TABLE", "listings")


def _classify_error(exc: Exception) -> tuple[str, str, str | None]:
    return classify_error(exc)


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
            "error_code": None,
        }
    except Exception as exc:  # noqa: BLE001 - cần phân biệt lỗi kết nối
        error_type, safe_message, error_code = _classify_error(exc)
        return {
            "ok": False,
            "table": table_name,
            "error": safe_message,
            "error_type": error_type,
            **error_metadata(exc),
            "error_code": error_code,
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
        code_part = f" (mã: {db_result['error_code']})" if db_result.get("error_code") else ""
        print(f"Database (bảng '{db_result['table']}'): LỖI - {db_result['error']}")
        print(f"Loại lỗi: {db_result['error_type']}{code_part}")
        print(f"Exception: {db_result.get('exception_type') or 'không có'}; status: {db_result.get('status_code') or 'không có'}")

    # 3. Storage
    print("\n--- Storage (bucket private) ---")
    storage_result = check_bucket_private()
    if storage_result["ok"]:
        print(f"Bucket ('{storage_result['bucket']}'): tồn tại, private={storage_result['is_private']}")
    else:
        code_part = f" (mã: {storage_result['error_code']})" if storage_result.get("error_code") else ""
        print(f"Bucket ('{storage_result['bucket']}'): LỖI - {storage_result['error']}")
        print(f"Loại lỗi: {storage_result['error_type']}{code_part}")
        print(f"Exception: {storage_result.get('exception_type') or 'không có'}; status: {storage_result.get('status_code') or 'không có'}")

    print("\n--- LƯU Ý ---")
    print("- Kiểm tra bucket chưa chứng minh upload file hoạt động.")
    print("- Không tạo endpoint chẩn đoán công khai.")
    print("- Không đọc nội dung hợp đồng, không in dữ liệu người dùng hoặc khóa.")

    all_ok = db_result["ok"] and storage_result["ok"]
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
