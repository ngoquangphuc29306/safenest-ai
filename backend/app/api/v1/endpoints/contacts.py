from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.core.errors import ErrorEnvelope
from app.core.rate_limit import get_rate_limiter
from app.core.security import get_current_user_id
from app.repositories.contacts import ContactRepository
from app.schemas.contacts import ContactResponse
from app.services.contacts import ContactService

router = APIRouter(
    tags=["contact"],
    responses={n: {"model": ErrorEnvelope} for n in (401, 404, 422, 429, 500, 503)},
)


def get_contact_service(request: Request) -> ContactService:
    return ContactService(ContactRepository(), get_rate_limiter(request))


@router.get(
    "/rooms/{listing_id}/contact",
    response_model=ContactResponse,
    responses={
        429: {
            "model": ErrorEnvelope,
            "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
        }
    },
)
def get_contact(
    listing_id: UUID,
    actor: Annotated[UUID, Depends(get_current_user_id)],
    service: Annotated[ContactService, Depends(get_contact_service)],
):
    return service.get(actor, listing_id)
