"""Cấu hình ứng dụng đọc từ biến môi trường và file backend/.env."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from functools import lru_cache
from urllib.parse import urlsplit

from dotenv import load_dotenv

# Load biến môi trường từ backend/.env (đường dẫn rõ ràng, không đọc .env ở root)
_ENV_FILE = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
load_dotenv(dotenv_path=_ENV_FILE, override=False)


@dataclass(frozen=True)
class RateLimitSettings:
    """In-process development limits. Values are validated before serving requests."""

    preauth_ip_requests: int = 60
    preauth_ip_window_seconds: int = 60
    upload_user_requests: int = 5
    upload_user_window_seconds: int = 60
    upload_max_inflight_per_user: int = 1
    upload_max_inflight_total: int = 2
    upload_busy_retry_after_seconds: int = 2
    rate_limit_max_keys: int = 10_000

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{field.name.upper()} must be a positive integer")

    @classmethod
    def from_env(cls) -> RateLimitSettings:
        values = {}
        for field in fields(cls):
            raw = os.getenv(field.name.upper())
            if raw is not None:
                try:
                    values[field.name] = int(raw)
                except ValueError:
                    raise ValueError(f"{field.name.upper()} must be a positive integer") from None
        return cls(**values)


class AppSettings:
    """Cấu hình chung của backend."""

    def __init__(self) -> None:
        self.app_env = os.getenv("APP_ENV", "development")
        self.cors_origins = os.getenv("CORS_ORIGINS", "")

    @property
    def allowed_origins(self) -> list[str]:
        origins = []
        for origin in self.cors_origins.split(","):
            origin = origin.strip()
            if not origin:
                continue
            parsed = urlsplit(origin)
            if (
                origin == "*"
                or parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
                or parsed.path not in {"", "/"}
            ):
                raise ValueError("CORS_ORIGINS requires explicit HTTP(S) origins")
            _ = parsed.port
            origins.append(origin.rstrip("/"))
        return list(dict.fromkeys(origins))


@dataclass(frozen=True)
class GeminiOcrSettings:
    """Server-only Gemini OCR settings. Never include values in application logs."""

    api_key: str = ""
    model: str = ""
    timeout_ms: int = 30_000
    max_attempts: int = 3
    initial_backoff_seconds: float = 0.5
    max_backoff_seconds: float = 8.0
    max_output_tokens: int = 8192
    min_pdf_text_characters_per_page: int = 40

    def __post_init__(self) -> None:
        if self.timeout_ms <= 0 or self.max_attempts <= 0 or self.max_output_tokens <= 0:
            raise ValueError("Gemini OCR integer settings must be positive")
        if self.initial_backoff_seconds < 0 or self.max_backoff_seconds < self.initial_backoff_seconds:
            raise ValueError("Gemini OCR backoff settings are invalid")

    @classmethod
    def from_env(cls) -> GeminiOcrSettings:
        values: dict[str, object] = {
            "api_key": os.getenv("GEMINI_API_KEY", "").strip(),
            "model": os.getenv("GEMINI_MODEL", "").strip(),
        }
        int_fields = {
            "timeout_ms": "GEMINI_OCR_TIMEOUT_MS",
            "max_attempts": "GEMINI_OCR_MAX_ATTEMPTS",
            "max_output_tokens": "GEMINI_OCR_MAX_OUTPUT_TOKENS",
            "min_pdf_text_characters_per_page": "GEMINI_OCR_MIN_PDF_TEXT_CHARACTERS_PER_PAGE",
        }
        float_fields = {
            "initial_backoff_seconds": "GEMINI_OCR_INITIAL_BACKOFF_SECONDS",
            "max_backoff_seconds": "GEMINI_OCR_MAX_BACKOFF_SECONDS",
        }
        for field_name, environment_name in int_fields.items():
            raw = os.getenv(environment_name)
            if raw is not None:
                try:
                    values[field_name] = int(raw)
                except ValueError:
                    raise ValueError(f"{environment_name} must be a positive integer") from None
        for field_name, environment_name in float_fields.items():
            raw = os.getenv(environment_name)
            if raw is not None:
                try:
                    values[field_name] = float(raw)
                except ValueError:
                    raise ValueError(f"{environment_name} must be a non-negative number") from None
        return cls(**values)

    def require_configured(self) -> None:
        missing = [
            name
            for name, value in (("GEMINI_API_KEY", self.api_key), ("GEMINI_MODEL", self.model))
            if not value
        ]
        if missing:
            raise RuntimeError("Missing Gemini OCR configuration: " + ", ".join(missing))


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
def get_gemini_ocr_settings() -> GeminiOcrSettings:
    return GeminiOcrSettings.from_env()


@lru_cache
def get_supabase_settings() -> SupabaseSettings:
    """Trả về cấu hình Supabase (cached)."""
    return SupabaseSettings()
