"""Reject protected POST requests before routing, Auth or body reads. No header IP parsing."""

import ipaddress
import logging
import re

from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.private_files import private_file_settings
from app.core.errors import ApiError, api_error_response
from app.core.rate_limit import UPLOAD_SCOPE, get_rate_limiter, limiter_unavailable

logger = logging.getLogger(__name__)


class PreAuthRateLimitMiddleware:
    # Add a separate policy/scope here when a review endpoint is actually implemented.
    routes = {("POST", "/api/v1/contracts"): UPLOAD_SCOPE}

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        root_path = scope.get("root_path", "")
        # Match the same server-supplied mount prefix as the router, never a client header.
        if root_path and (path == root_path or path.startswith(root_path + "/")):
            path = path[len(root_path) :]
        route_scope = self.routes.get((scope.get("method"), path.rstrip("/")))
        if scope.get("method") == "GET" and re.fullmatch(r"/api/v1/rooms/[^/]+/contact/?", path):
            route_scope = "contact_disclosure"
        review = (
            scope.get("method") == "POST"
            and re.fullmatch(r"/api/v1/contracts/[^/]+/reviews/?", path) is not None
        )
        if review:
            route_scope = "contract_review"
        private_file = (
            scope.get("method") == "POST"
            and re.fullmatch(
                r"/api/v1/landlord/(?:listings/[^/]+/)?verification-cases/[^/]+/documents/?", path
            )
            is not None
        )
        if private_file:
            route_scope = "verification"
        media_file = (
            scope.get("method") == "POST"
            and re.fullmatch(r"/api/v1/landlord/listings/[^/]+/media/?", path) is not None
        )
        if media_file:
            route_scope = "listing_media"
            private_file = True
        if scope["type"] != "http" or route_scope is None:
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        limiter = None
        try:
            limiter = get_rate_limiter(request)
            if request.client is None:
                raise limiter_unavailable()
            try:
                address = ipaddress.ip_address(request.client.host)
            except ValueError:
                raise limiter_unavailable() from None
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
                address = address.ipv4_mapped
            settings = limiter.settings
            if review:
                settings = getattr(request.app.state, "review_settings", None)
                if settings is None or not settings.enabled:
                    raise ApiError(503, "FEATURE_NOT_ENABLED", "Review prototype is not enabled.")
            if private_file:
                settings = private_file_settings(request, route_scope)
            limiter.check_rate(
                f"{route_scope}:ip",
                str(address),
                limit=settings.ip_requests
                if review or private_file
                else settings.preauth_ip_requests,
                seconds=settings.ip_window_seconds
                if review or private_file
                else settings.preauth_ip_window_seconds,
            )
        except ApiError as exc:
            await api_error_response(exc)(scope, receive, send)
            return
        except Exception:
            if limiter is not None:
                limiter.mark_failed()
            logger.error("rate_limit_store_unavailable")
            await api_error_response(limiter_unavailable())(scope, receive, send)
            return
        await self.app(scope, receive, send)
