"""Verify user access tokens with Supabase Auth, never a locally decoded JWT payload."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase_auth.errors import AuthApiError

from app.core.config import get_supabase_settings
from app.core.errors import ApiError
from app.integrations.supabase.client import get_supabase_client

bearer = HTTPBearer(auto_error=False)


def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    unauthorized = ApiError(
        401, "AUTHENTICATION_REQUIRED", "A valid user access token is required."
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized
    token = credentials.credentials
    settings = get_supabase_settings()
    if (
        not token
        or not token.isascii()
        or any(c.isspace() for c in token)
        or len(token) > 8192
        or token.startswith("sb_secret_")
        or (settings.service_role_key and secrets.compare_digest(token, settings.service_role_key))
    ):
        raise unauthorized
    try:
        response = get_supabase_client().auth.get_user(token)
    except AuthApiError as exc:
        if str(exc.status) in {"400", "401", "403", "422"}:
            raise unauthorized from None
        raise ApiError(
            503, "DEPENDENCY_UNAVAILABLE", "Authentication is temporarily unavailable."
        ) from None
    except Exception:
        raise ApiError(
            503, "DEPENDENCY_UNAVAILABLE", "Authentication is temporarily unavailable."
        ) from None
    if response is None or response.user is None or response.user.role != "authenticated":
        raise unauthorized
    try:
        return UUID(str(response.user.id))
    except (ValueError, TypeError):
        raise unauthorized from None
