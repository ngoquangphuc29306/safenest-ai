import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.api.v1.router import router
from app.core.config import RateLimitSettings, get_app_settings, get_gemini_ocr_settings
from app.core.errors import (
    ApiError,
    ErrorEnvelope,
    api_error_handler,
    http_error_handler,
    validation_error_handler,
)
from app.core.private_file_config import PrivateFileSettings
from app.core.rate_limit import MemoryRateLimiter
from app.core.review_config import ReviewSettings
from app.middleware.http_safety import JsonBodyLimitMiddleware, SafeFailureMiddleware
from app.middleware.rate_limit import PreAuthRateLimitMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.rate_limiter = MemoryRateLimiter(RateLimitSettings.from_env())
    app.state.review_settings = ReviewSettings.from_env()
    app.state.verification_settings = PrivateFileSettings.from_env("VERIFICATION")
    app.state.listing_media_settings = PrivateFileSettings.from_env("LISTING_MEDIA")
    if (
        app.state.verification_settings.enabled
        and app.state.listing_media_settings.enabled
        and app.state.verification_settings.bucket == app.state.listing_media_settings.bucket
    ):
        raise ValueError("Verification evidence and listing media require separate buckets")
    for settings in (app.state.verification_settings, app.state.listing_media_settings):
        if settings.enabled and settings.bucket == os.getenv(
            "SUPABASE_PRIVATE_BUCKET", "contracts"
        ):
            raise ValueError(
                "Private proof/media bucket must differ from configured contracts bucket"
            )
    if get_app_settings().app_env.lower() == "production":
        get_gemini_ocr_settings().require_configured()
    yield


def health_check():
    return {"status": "ok"}


def create_app() -> FastAPI:
    # Declare existing middleware errors for every route, including routes without a body.
    app = FastAPI(title="SAFENEST AI API", version="0.1.0", lifespan=lifespan, responses={
        code: {"model": ErrorEnvelope, **({"headers": {"Retry-After": {
            "schema": {"type": "integer", "minimum": 1}
        }}} if code == 429 else {})} for code in (413, 429, 500, 503)
    })
    app.add_middleware(JsonBodyLimitMiddleware)
    app.add_middleware(PreAuthRateLimitMiddleware)
    app.add_middleware(SafeFailureMiddleware)
    origins = get_app_settings().allowed_origins
    if origins:
        # Outer middleware preserves CORS headers even for pre-auth rejection responses.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            expose_headers=["Retry-After", "Location"],
        )
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.include_router(router)
    app.get("/health")(health_check)
    return app


app = create_app()
