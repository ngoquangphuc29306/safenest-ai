from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.v1.router import router
from app.core.errors import ApiError, api_error_handler, validation_error_handler

app = FastAPI(
    title="SAFENEST AI API",
    version="0.1.0",
)

app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(router)


@app.get("/health")
def health_check():
    return {"status": "ok"}