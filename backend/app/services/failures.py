"""Provider failures become safe API errors, without provider payloads or credentials."""

import httpx
from postgrest.exceptions import APIError

from app.core.errors import ApiError
from app.integrations.supabase.errors import error_metadata


def database_failure(
    exc: Exception, *, resource: str = "Room", operation: str = "read"
) -> ApiError:
    metadata = error_metadata(exc)
    code = metadata["error_code"]
    status = metadata["status_code"]
    unavailable = (
        isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError))
        or (isinstance(exc, APIError) and code in {"PGRST000", "PGRST001", "PGRST002", "PGRST003"})
        or (status is not None and int(status) >= 500)
    )
    if unavailable:
        return ApiError(
            503, "DEPENDENCY_UNAVAILABLE", f"{resource} data is temporarily unavailable."
        )
    return ApiError(500, "INTERNAL_ERROR", f"Unable to {operation} {resource.lower()} data.")
