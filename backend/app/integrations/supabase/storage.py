"""Thao tác với Supabase Storage (kiểm tra bucket, v.v.)."""

from __future__ import annotations

from app.core.config import get_supabase_settings
from app.integrations.supabase.client import get_supabase_client


def _classify_storage_error(exc: Exception) -> tuple[str, str]:
    """Phân loại lỗi Supabase Storage mà không rò rỉ thông tin nhạy cảm.

    Trả về (error_type, error_message_safe).
    """
    msg = str(exc)
    lower = msg.lower()

    if any(k in lower for k in ("401", "403", "unauthorized", "forbidden", "permission", "invalid api key", "jwt")):
        return (
            "auth_error",
            "Lỗi xác thực hoặc quyền truy cập Supabase Storage. Kiểm tra SUPABASE_SERVICE_ROLE_KEY.",
        )

    return (
        "connection_error",
        f"Lỗi kết nối Supabase Storage: {type(exc).__name__}",
    )


def check_bucket_private(bucket_name: str | None = None) -> dict:
    """Kiểm tra bucket có tồn tại và là private.

    Không upload/download file, chỉ kiểm tra metadata bucket.

    Returns:
        Dict với các trường:
        - ok: bool
        - bucket: tên bucket được kiểm tra
        - is_private: True/False/None
        - error: thông báo lỗi (không chứa khóa bí mật)
        - error_type: "missing_config" | "missing_bucket" | "auth_error" | "connection_error" | None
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
        result = client.storage.list_buckets().execute()
        buckets = result.data or []

        for b in buckets:
            if b.get("name") == target_bucket:
                # Supabase bucket: 'public' True => public, False => private
                is_private = not b.get("public", True)
                return {
                    "ok": True,
                    "bucket": target_bucket,
                    "is_private": is_private,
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
        error_type, safe_message = _classify_storage_error(exc)
        return {
            "ok": False,
            "bucket": target_bucket,
            "is_private": None,
            "error": safe_message,
            "error_type": error_type,
        }
