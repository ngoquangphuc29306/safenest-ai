import logging
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app.core.errors import ApiError
from app.core.rate_limit import UPLOAD_SCOPE, get_rate_limiter, limiter_unavailable
from app.core.security import get_current_user_id
from app.repositories.rooms import RoomRepository
from app.services.rooms import RoomService

logger = logging.getLogger(__name__)


async def require_upload_admission(
    request: Request, owner_id: Annotated[UUID, Depends(get_current_user_id)]
) -> AsyncIterator[UUID]:
    limiter = get_rate_limiter(request)
    settings = limiter.settings
    try:
        limiter.check_rate(
            f"{UPLOAD_SCOPE}:user",
            str(owner_id),
            limit=settings.upload_user_requests,
            seconds=settings.upload_user_window_seconds,
        )
        lease = limiter.acquire_slot(
            UPLOAD_SCOPE,
            str(owner_id),
            per_user=settings.upload_max_inflight_per_user,
            total=settings.upload_max_inflight_total,
            retry_after=settings.upload_busy_retry_after_seconds,
        )
    except ApiError:
        raise
    except Exception:
        limiter.mark_failed()
        logger.error("rate_limit_store_unavailable")
        raise limiter_unavailable() from None
    try:
        yield owner_id
    finally:
        try:
            lease.release()
        except Exception:
            # Never report a completed upload as failed merely because admission cleanup failed.
            limiter.mark_failed()
            logger.error("rate_limit_slot_release_failed")


def get_room_service() -> RoomService:
    # Client creation and I/O remain lazy, after route input validation.
    return RoomService(RoomRepository())
