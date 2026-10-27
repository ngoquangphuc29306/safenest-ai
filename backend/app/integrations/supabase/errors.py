"""Safe, structured diagnostics shared by Database and Storage checks."""

import re

import httpx
from postgrest.exceptions import APIError
from storage3.exceptions import StorageApiError


def safe_code(value: object) -> str | None:
    """Allow HTTP statuses, SQLSTATE, PostgREST and known Storage identifiers only."""
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"[1-5][0-9]{2}|[0-9A-Z]{5}|PGRST[0-9]{3}", value):
        return value
    if value in {
        "NoSuchBucket",
        "AccessDenied",
        "InvalidJWT",
        "InvalidSignature",
        "InternalError",
        "DatabaseError",
        "BucketAlreadyExists",
    }:
        return value
    return None


def error_metadata(exc: Exception) -> dict:
    response = getattr(exc, "response", None)
    statuses = (
        getattr(exc, "status_code", None),
        getattr(exc, "status", None),
        getattr(response, "status_code", None),
    )
    status = next(
        (code for v in statuses if (code := safe_code(v)) and re.fullmatch(r"[1-5][0-9]{2}", code)),
        None,
    )
    name = type(exc).__name__
    return {
        "exception_type": name
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", name)
        else "Exception",
        "error_code": safe_code(getattr(exc, "code", None)),
        "status_code": status,
    }


def classify_error(exc: Exception, *, storage: bool = False) -> tuple[str, str, str | None]:
    metadata = error_metadata(exc)
    code, status = metadata["error_code"], metadata["status_code"]
    codes = {code, status}
    if codes & {
        "401",
        "403",
        "42501",
        "28000",
        "28P01",
        "PGRST301",
        "PGRST302",
        "PGRST303",
        "AccessDenied",
        "InvalidJWT",
        "InvalidSignature",
    }:
        kind = "auth_error"
    elif not storage and code in {"42P01", "PGRST205"}:
        kind = "missing_table"
    elif storage and code == "NoSuchBucket":
        kind = "missing_bucket"
    elif not storage and code in {"42703", "42883", "42601", "42P02", "22P02", "PGRST204"}:
        kind = "programming_error"
    elif (
        isinstance(exc, (APIError, StorageApiError, httpx.HTTPStatusError))
        or any(getattr(exc, attr, None) is not None for attr in ("code", "status", "status_code"))
        or status
    ):
        kind = "api_error"
    elif isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError)):
        kind = "connection_error"
    elif isinstance(exc, (AttributeError, TypeError, ValueError, KeyError, NotImplementedError)):
        kind = "programming_error"
    else:
        kind = "unknown_error"
    service = "Supabase Storage" if storage else "Supabase"
    messages = {
        "auth_error": f"Lỗi xác thực hoặc quyền truy cập {service}. Kiểm tra SUPABASE_SERVICE_ROLE_KEY.",
        "missing_table": "Không tìm thấy bảng trên Supabase.",
        "missing_bucket": "Không tìm thấy bucket trên Supabase Storage.",
        "programming_error": f"Lỗi lập trình hoặc cấu trúc dữ liệu khi kiểm tra {service}.",
        "api_error": f"Lỗi API {service} chưa xác định.",
        "connection_error": f"Lỗi kết nối {service}.",
        "unknown_error": f"Lỗi {service} chưa xác định.",
    }
    return kind, messages[kind], code or status
