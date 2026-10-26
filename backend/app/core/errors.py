"""Safe HTTP errors using the envelope defined by API_CONTRACT.md."""

from uuid import UUID, uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: UUID
    details: dict = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, *, retry_after: int | None = None
    ):
        if retry_after is not None and (type(retry_after) is not int or retry_after <= 0):
            raise ValueError("Retry-After must be a positive integer")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after = retry_after
        super().__init__(code)


def api_error_response(exc: ApiError) -> JSONResponse:
    """Shared by the exception handler and middleware outside ExceptionMiddleware."""
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            request_id=uuid4(),
        )
    )
    headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else {}
    if exc.retry_after is not None:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    return api_error_response(exc)


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Validation errors can include the original input, URL or other untrusted data.
    return await api_error_handler(
        request, ApiError(422, "VALIDATION_ERROR", "Invalid request parameters.")
    )
