"""Cấu hình ứng dụng đọc từ biến môi trường và file backend/.env."""

from __future__ import annotations

import math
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
    runtime_token_reservation: int = 8192

    def __post_init__(self) -> None:
        if (
            self.timeout_ms <= 0
            or self.max_attempts <= 0
            or self.max_output_tokens <= 0
            or self.runtime_token_reservation < 0
        ):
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
            "runtime_token_reservation": "GEMINI_RUNTIME_OCR_TOKEN_RESERVATION",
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


@dataclass(frozen=True)
class GeminiEmbeddingSettings:
    """Independent Gemini Embedding configuration; live requests are disabled by default."""

    api_key: str = ""
    model: str = "gemini-embedding-2"
    model_revision: str | None = None
    output_dimensionality: int = 768
    input_policy_version: str = "gemini-embedding-2-retrieval-v1"
    max_input_tokens: int = 8192
    safety_margin_tokens: int = 256
    max_batch_payload_bytes: int = 8 * 1024 * 1024
    timeout_ms: int = 30_000
    max_attempts: int = 3
    initial_backoff_seconds: float = 0.5
    max_backoff_seconds: float = 8.0
    max_concurrency: int = 2
    min_request_interval_seconds: float = 1.0
    live_requests_enabled: bool = False
    sqlite_cache_path: str | None = None

    def __post_init__(self) -> None:
        if not self.model.strip() or not self.input_policy_version.strip():
            raise ValueError("Gemini embedding model and input policy version are required")
        if not 128 <= self.output_dimensionality <= 3072:
            raise ValueError("Gemini embedding output dimensionality must be between 128 and 3072")
        if self.max_input_tokens <= 0 or not 0 <= self.safety_margin_tokens < self.max_input_tokens:
            raise ValueError("Gemini embedding token budget is invalid")
        if self.max_batch_payload_bytes <= 0:
            raise ValueError("Gemini embedding batch payload limit must be positive")
        if self.timeout_ms <= 0 or self.max_attempts <= 0 or self.max_concurrency <= 0:
            raise ValueError("Gemini embedding integer settings must be positive")
        if (
            self.initial_backoff_seconds < 0
            or self.max_backoff_seconds < self.initial_backoff_seconds
            or self.min_request_interval_seconds < 0
            or not math.isfinite(self.initial_backoff_seconds)
            or not math.isfinite(self.max_backoff_seconds)
            or not math.isfinite(self.min_request_interval_seconds)
        ):
            raise ValueError("Gemini embedding rate/backoff settings are invalid")

    @property
    def usable_input_tokens(self) -> int:
        return self.max_input_tokens - self.safety_margin_tokens

    @classmethod
    def from_env(cls) -> GeminiEmbeddingSettings:
        defaults = cls()
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            model=os.getenv("GEMINI_EMBEDDING_MODEL", defaults.model).strip(),
            model_revision=os.getenv("GEMINI_EMBEDDING_MODEL_REVISION") or None,
            output_dimensionality=_int_from_env(
                "GEMINI_EMBEDDING_OUTPUT_DIMENSIONALITY", defaults.output_dimensionality
            ),
            input_policy_version=os.getenv(
                "GEMINI_EMBEDDING_INPUT_POLICY_VERSION", defaults.input_policy_version
            ).strip(),
            max_input_tokens=_int_from_env("GEMINI_EMBEDDING_MAX_INPUT_TOKENS", defaults.max_input_tokens),
            safety_margin_tokens=_int_from_env(
                "GEMINI_EMBEDDING_SAFETY_MARGIN_TOKENS", defaults.safety_margin_tokens
            ),
            max_batch_payload_bytes=_int_from_env(
                "GEMINI_EMBEDDING_MAX_BATCH_PAYLOAD_BYTES", defaults.max_batch_payload_bytes
            ),
            timeout_ms=_int_from_env("GEMINI_EMBEDDING_TIMEOUT_MS", defaults.timeout_ms),
            max_attempts=_int_from_env("GEMINI_EMBEDDING_MAX_ATTEMPTS", defaults.max_attempts),
            initial_backoff_seconds=_float_from_env(
                "GEMINI_EMBEDDING_INITIAL_BACKOFF_SECONDS", defaults.initial_backoff_seconds
            ),
            max_backoff_seconds=_float_from_env(
                "GEMINI_EMBEDDING_MAX_BACKOFF_SECONDS", defaults.max_backoff_seconds
            ),
            max_concurrency=_int_from_env(
                "GEMINI_EMBEDDING_MAX_CONCURRENCY", defaults.max_concurrency
            ),
            min_request_interval_seconds=_float_from_env(
                "GEMINI_EMBEDDING_MIN_REQUEST_INTERVAL_SECONDS",
                defaults.min_request_interval_seconds,
            ),
            live_requests_enabled=_bool_from_env("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", False),
            sqlite_cache_path=os.getenv("GEMINI_EMBEDDING_SQLITE_CACHE_PATH") or None,
        )

    def require_live_configuration(self) -> None:
        if not self.live_requests_enabled:
            raise RuntimeError("Gemini embedding live requests are disabled")
        if not self.api_key:
            raise RuntimeError("Missing Gemini API key configuration: GEMINI_API_KEY")


def _int_from_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None


def _float_from_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
        return value
    except ValueError:
        raise ValueError(f"{name} must be a number") from None


def _bool_from_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized not in {"true", "false", "1", "0"}:
        raise ValueError(f"{name} must be true, false, 1, or 0")
    return normalized in {"true", "1"}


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
def get_gemini_embedding_settings() -> GeminiEmbeddingSettings:
    return GeminiEmbeddingSettings.from_env()


@lru_cache
def get_supabase_settings() -> SupabaseSettings:
    """Trả về cấu hình Supabase (cached)."""
    return SupabaseSettings()
