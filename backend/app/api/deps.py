from app.repositories.rooms import RoomRepository
from app.services.rooms import RoomService


def get_room_service() -> RoomService:
    # Client creation and I/O remain lazy, after route input validation.
    return RoomService(RoomRepository())
