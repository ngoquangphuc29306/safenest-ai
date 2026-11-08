"""File admission and cancellation ownership, independent of existing contract upload."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import Depends, Request
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints.accounts import require_landlord
from app.core.errors import ApiError
from app.core.private_file_config import PrivateFileSettings
from app.core.rate_limit import get_rate_limiter, limiter_unavailable
from app.integrations.contract_multipart import read_contract_form

logger = logging.getLogger(__name__)


def private_file_settings(request: Request, scope: str) -> PrivateFileSettings:
    settings = getattr(request.app.state, scope + "_settings", None)
    if settings is None or not settings.enabled:
        raise ApiError(503, "FEATURE_NOT_ENABLED", "This file prototype is not enabled.")
    return settings


def require_verification_enabled(request: Request):
    return private_file_settings(request, "verification")


def require_listing_media_enabled(request: Request):
    return private_file_settings(request, "listing_media")


async def require_listing_media_upload(
    request: Request, actor: Annotated[UUID, Depends(require_landlord)]
):
    async with file_admission(request, actor, "listing_media") as item:
        yield item


async def require_verification_upload(
    request: Request, actor: Annotated[UUID, Depends(require_landlord)]
):
    async with file_admission(request, actor, "verification") as item:
        yield item


@asynccontextmanager
async def file_admission(request: Request, actor: UUID, scope: str):
    settings = private_file_settings(request, scope)
    limiter = get_rate_limiter(request)
    try:
        limiter.check_rate(
            scope + ":user",
            str(actor),
            limit=settings.user_requests,
            seconds=settings.user_window_seconds,
        )
        lease = limiter.acquire_slot(
            scope,
            str(actor),
            per_user=settings.per_user_slots,
            total=settings.total_slots,
            retry_after=settings.busy_retry_seconds,
        )
    except ApiError:
        raise
    except Exception:
        limiter.mark_failed()
        raise limiter_unavailable() from None
    try:
        yield actor
    finally:
        try:
            lease.release()
        except Exception:
            limiter.mark_failed()
            logger.error("private_file_slot_release_failed")


async def complete_private_upload(request: Request, upload: Callable):
    async def work():
        form = await read_contract_form(request)
        try:
            return await run_in_threadpool(upload, form["file"])
        finally:
            await form.close()

    job = asyncio.create_task(work())
    cancellation = None
    with anyio.CancelScope(shield=True):
        while True:
            try:
                result = await asyncio.shield(job)
                break
            except asyncio.CancelledError as exc:
                if job.cancelled():
                    raise
                cancellation = exc
            except BaseException:
                if cancellation is not None:
                    raise cancellation from None
                raise
    if cancellation is not None:
        raise cancellation
    return result
