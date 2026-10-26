"""Cấu hình ứng dụng đọc từ biến môi trường và file backend/.env."""

from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv

# Load biến môi trường từ backend/.env (đường dẫn rõ ràng, không đọc .env ở root)
_ENV_FILE = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
load_dotenv(dotenv_path=_ENV_FILE, override=False)


class AppSettings:
    """Cấu hình chung của backend."""

    def __init__(self) -> None:
        self.app_env = os.getenv("APP_ENV", "development")
        self.cors_origins = os.getenv("CORS_ORIGINS", "")


class SupabaseSettings:
    """Cấu hình kết nối Supabase (Data API + Storage). Không in khóa bí mật."""

    def __init__(self) -> None:
        self.url = os.getenv("SUPABASE_URL", "")
        self.anon_key = os.getenv("SUPABASE_ANON_KEY", "")
        self.publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
        self.service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
        self.private_bucket = os.getenv("SUPABASE_PRIVATE_BUCKET", "")
        self.public_bucket = os.getenv("SUPABASE_PUBLIC_BUCKET", "")

    @property
    def is_configured(self) -> bool:
        """Kiểm tra có đủ cấu hình tối thiểu để kết nối Supabase hay không."""
        return bool(self.url and self.service_role_key)

    @property
    def missing_fields(self) -> list[str]:
        """Danh sách các trường bắt buộc còn thiếu (không in giá trị)."""
        missing: list[str] = []
        if not self.url:
            missing.append("SUPABASE_URL")
        if not self.service_role_key:
            missing.append("SUPABASE_SERVICE_ROLE_KEY")
        return missing


@lru_cache
def get_app_settings() -> AppSettings:
    """Trả về cấu hình chung (cached)."""
    return AppSettings()


@lru_cache
def get_supabase_settings() -> SupabaseSettings:
    """Trả về cấu hình Supabase (cached)."""
    return SupabaseSettings()
