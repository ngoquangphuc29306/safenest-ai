from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.v1.router import router
from app.core.config import RateLimitSettings, get_app_settings, get_gemini_ocr_settings
from app.core.errors import ApiError, api_error_handler, validation_error_handler
from app.core.rate_limit import MemoryRateLimiter
from app.middleware.rate_limit import PreAuthRateLimitMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.rate_limiter = MemoryRateLimiter(RateLimitSettings.from_env())
    if get_app_settings().app_env.lower() == "production":
        get_gemini_ocr_settings().require_configured()
    yield


app = FastAPI(
    title="SAFENEST AI API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(PreAuthRateLimitMiddleware)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
