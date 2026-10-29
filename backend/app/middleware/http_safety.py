"""Bound structured requests and sanitize unexpected failures without logging private inputs."""

import re

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.errors import ApiError, api_error_response

JSON_REQUEST_BYTES = 256 * 1024  # Proposed transport guard, not an AI report field bound.


class _BodyExceeded(Exception):
    pass


class JsonBodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        path = scope.get("path", "").removeprefix(scope.get("root_path", "")).rstrip("/")
        if (
            scope["type"] != "http"
            or scope.get("method") not in {"POST", "PATCH"}
            or path == "/api/v1/contracts"
            or (
                scope.get("method") == "POST"
                and re.fullmatch(r"/api/v1/landlord/listings/[^/]+/media", path)
            )
            or (
                scope.get("method") == "POST"
                and re.fullmatch(
                    r"/api/v1/landlord/(?:listings/[^/]+/)?verification-cases/[^/]+/documents", path
                )
            )
        ):
            # The original multipart route retains its independent streaming file/form limits.
            return await self.app(scope, receive, send)
        lengths = [value for key, value in scope.get("headers", []) if key == b"content-length"]
        try:
            if len(lengths) > 1 or (lengths and int(lengths[0]) < 0):
                raise ValueError
            oversized = bool(lengths and int(lengths[0]) > JSON_REQUEST_BYTES)
        except ValueError:
            return await api_error_response(
                ApiError(400, "INVALID_REQUEST", "Invalid request framing.")
            )(scope, receive, send)
        if oversized:
            return await self.reject(scope, receive, send)
        count = 0
        exceeded = False

        async def bounded_receive():
            nonlocal count, exceeded
            message = await receive()
            if message["type"] == "http.request":
                count += len(message.get("body", b""))
                if count > JSON_REQUEST_BYTES:
                    exceeded = True
                    raise _BodyExceeded
            return message

        async def bounded_send(message):
            # FastAPI may translate a receive exception into a parsing 400. Suppress it and
            # send the definitive safe 413 once, after the parser has finished unwinding.
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, bounded_receive, bounded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded:
            await self.reject(scope, receive, send)

    @staticmethod
    async def reject(scope, receive, send):
        await api_error_response(
            ApiError(413, "REQUEST_TOO_LARGE", "Structured request is too large.")
        )(scope, receive, send)


class SafeFailureMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracked_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception:
            if started:
                raise
            # Do not log/serialize the exception, URL, input, headers or private document.
            await api_error_response(ApiError(500, "INTERNAL_ERROR", "Unable to process request."))(
                scope, receive, send
            )
