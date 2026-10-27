from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_room_service
from app.core.errors import ErrorEnvelope
from app.schemas.rooms import Room, RoomFilters, RoomPage
from app.services.rooms import RoomService

router = APIRouter(prefix="/rooms", tags=["rooms"])
Service = Annotated[RoomService, Depends(get_room_service)]
errors = {status: {"model": ErrorEnvelope} for status in (422, 500, 503)}


@router.get(
    "",
    response_model=RoomPage,
    responses=errors,
    description="Proposed query/pagination contract; pending team agreement.",
)
def list_rooms(filters: Annotated[RoomFilters, Query()], service: Service) -> RoomPage:
    return service.list_rooms(filters)


@router.get(
    "/{listing_id}", response_model=Room, responses={**errors, 404: {"model": ErrorEnvelope}}
)
def get_room(listing_id: UUID, service: Service) -> Room:
    return service.get_room(listing_id)
