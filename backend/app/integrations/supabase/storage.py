"""Thao tác với Supabase Storage (kiểm tra bucket, v.v.)."""

from __future__ import annotations

from app.core.config import get_supabase_settings
from app.integrations.supabase.client import get_supabase_client
from app.integrations.supabase.errors import classify_error, error_metadata


def _classify_storage_error(exc: Exception) -> tuple[str, str, str | None]:
    return classify_error(exc, storage=True)


def check_bucket_private(bucket_name: str | None = None) -> dict:
    """Kiểm tra bucket có tồn tại và là private.

    Không upload/download file, chỉ kiểm tra metadata bucket.

    Returns:
        Dict với các trường:
        - ok: bool
        - bucket: tên bucket được kiểm tra
        - is_private: True/False/None
        - error: thông báo lỗi (không chứa khóa bí mật)
        - error_type: "missing_config" | "missing_bucket" | "bucket_not_private" |
                      "auth_error" | "connection_error" | "api_error" | None
    """
    settings = get_supabase_settings()
    missing = settings.missing_fields
    if missing:
        return {
            "ok": False,
            "bucket": bucket_name or settings.private_bucket,
            "is_private": None,
            "error": "Thiếu cấu hình: " + ", ".join(missing),
            "error_type": "missing_config",
        }

    target_bucket = bucket_name or settings.private_bucket
    if not target_bucket:
        return {
            "ok": False,
            "bucket": None,
            "is_private": None,
            "error": "Chưa chỉ định tên bucket (SUPABASE_PRIVATE_BUCKET).",
            "error_type": "missing_config",
        }

    try:
        client = get_supabase_client()
        # storage3 v2.x: list_buckets() trả list[SyncBucket] trực tiếp, không có .execute()
        buckets = client.storage.list_buckets()

        for b in buckets:
            # SyncBucket là Pydantic model, truy cập thuộc tính không phải .get()
            bucket_name_attr = getattr(b, "name", None)
            if bucket_name_attr == target_bucket:
                public_attr = getattr(b, "public", None)
                if type(public_attr) is not bool:
                    return {
                        "ok": False,
                        "bucket": target_bucket,
                        "is_private": None,
                        "error": f"Không xác định được thuộc tính public của bucket '{target_bucket}'.",
                        "error_type": "api_error",
                    }
                is_private = not public_attr
                if not is_private:
                    return {
                        "ok": False,
                        "bucket": target_bucket,
                        "is_private": False,
                        "error": f"Bucket '{target_bucket}' tồn tại nhưng là public.",
                        "error_type": "bucket_not_private",
                    }
                return {
                    "ok": True,
                    "bucket": target_bucket,
                    "is_private": True,
                    "error": None,
                    "error_type": None,
                }

        return {
            "ok": False,
            "bucket": target_bucket,
            "is_private": None,
            "error": f"Bucket '{target_bucket}' không tồn tại.",
            "error_type": "missing_bucket",
        }
    except Exception as exc:  # noqa: BLE001 - cần phân biệt lỗi kết nối
        error_type, safe_message, error_code = _classify_storage_error(exc)
        return {
            "ok": False,
            "bucket": target_bucket,
            "is_private": None,
            "error": safe_message,
            "error_type": error_type,
            **error_metadata(exc),
            "error_code": error_code,
        }
