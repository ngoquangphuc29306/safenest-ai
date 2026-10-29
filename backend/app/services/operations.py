"""Map only structured, known database errors. Never expose SQL or provider messages."""

from collections.abc import Callable

from app.core.errors import ApiError
from app.integrations.supabase.errors import error_metadata
from app.services.failures import database_failure


def operation[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except ApiError:
        raise
    except Exception as exc:
        code = error_metadata(exc)["error_code"]
        if code == "SN001":
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "The key was used for a different request.") from None
        if code == "SN002":
            raise ApiError(409, "CONTRACT_NOT_READY", "The contract upload is not ready.") from None
        if code == "42501":
            raise ApiError(403, "FORBIDDEN", "This operation is not permitted.") from None
        if code == "P0002":
            raise ApiError(
                404, "RESOURCE_NOT_ACCESSIBLE", "The requested resource is unavailable."
            ) from None
        if code in {"23505", "23514"}:
            raise ApiError(
                409, "INVALID_STATE", "The operation conflicts with the resource state."
            ) from None
        if code in {"22023", "22P02", "23502", "22003"}:
            raise ApiError(422, "VALIDATION_ERROR", "Invalid request parameters.") from None
        raise database_failure(exc, resource="Application", operation="process") from None
