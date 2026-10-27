"""Khởi tạo Supabase client (lazy, chỉ khi cần)."""

from __future__ import annotations

from supabase import Client, create_client

from app.core.config import get_supabase_settings

_client: Client | None = None


def get_supabase_client() -> Client:
    """Khởi tạo và trả về Supabase client (lazy singleton).

    Chỉ khởi tạo khi lần đầu tiên được gọi. Sử dụng service-role key
    để backend có quyền truy cập dữ liệu và storage (bypass RLS khi cần).

    Raises:
        RuntimeError: Nếu thiếu cấu hình bắt buộc (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY).
    """
    global _client
    if _client is not None:
        return _client

    settings = get_supabase_settings()
    missing = settings.missing_fields
    if missing:
        raise RuntimeError(
            "Thiếu cấu hình Supabase: "
            + ", ".join(missing)
            + ". Vui lòng điền vào backend/.env (không commit giá trị thật)."
        )

    _client = create_client(settings.url, settings.service_role_key)
    return _client


def reset_client() -> None:
    """Reset client (dùng cho unit test)."""
    global _client
    _client = None
