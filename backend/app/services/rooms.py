"""Public snapshot hydration and safe handling of database failures."""

from collections import defaultdict
from uuid import UUID

import httpx
from postgrest.exceptions import APIError

from app.core.errors import ApiError
from app.integrations.supabase.errors import error_metadata
from app.repositories.rooms import RoomRepository
from app.schemas.rooms import PublicRoomRecord, Room, RoomCost, RoomFilters, RoomImage, RoomPage


def database_failure(exc: Exception) -> ApiError:
    metadata = error_metadata(exc)
    code = metadata["error_code"]
    status = metadata["status_code"]
    unavailable = (
        isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError))
        or (isinstance(exc, APIError) and code in {"PGRST000", "PGRST001", "PGRST002", "PGRST003"})
        or (status is not None and int(status) >= 500)
    )
    if unavailable:
        return ApiError(503, "DEPENDENCY_UNAVAILABLE", "Room data is temporarily unavailable.")
    return ApiError(500, "INTERNAL_ERROR", "Unable to read room data.")


class RoomService:
    def __init__(self, repository: RoomRepository):
        self.repository = repository

    def _hydrate(self, rows: list[dict]) -> list[Room]:
        records = [PublicRoomRecord.model_validate(row) for row in rows]
        if not records:
            return []
        version_ids = [str(record.listing_version_id) for record in records]
        images: dict[str, list[RoomImage]] = defaultdict(list)
        costs: dict[str, list[RoomCost]] = defaultdict(list)
        for row in self.repository.images(version_ids):
            version_id = str(UUID(row["listing_version_id"]))
            if version_id not in version_ids:
                raise ValueError("Unexpected image version")
            images[version_id].append(RoomImage.model_validate(row))
        for row in self.repository.costs(version_ids):
            version_id = str(UUID(row["listing_version_id"]))
            if version_id not in version_ids:
                raise ValueError("Unexpected cost version")
            costs[version_id].append(RoomCost.model_validate(row))
        # Separate REST reads are not one transaction. Recheck public eligibility/version
        # after hydration; omit rooms hidden, blocked or republished during these reads.
        public = {
            (UUID(row["listing_id"]), UUID(row["listing_version_id"]))
            for row in self.repository.still_public([str(record.listing_id) for record in records])
        }
        return [
            Room(
                **record.model_dump(exclude={"listing_version_id", "images", "costs"}),
                images=images[str(record.listing_version_id)],
                costs=costs[str(record.listing_version_id)],
            )
            for record in records
            if (record.listing_id, record.listing_version_id) in public
        ]

    def list_rooms(self, filters: RoomFilters) -> RoomPage:
        try:
            rows = self.repository.list_public(filters)
            return RoomPage(
                items=self._hydrate(rows[: filters.limit]),
                limit=filters.limit,
                offset=filters.offset,
                has_more=len(rows) > filters.limit,
            )
        except Exception as exc:
            raise database_failure(exc) from None

    def get_room(self, listing_id: UUID) -> Room:
        try:
            rows = self.repository.get_public(listing_id)
            if any(UUID(row["listing_id"]) != listing_id for row in rows):
                raise ValueError("Unexpected listing")
            rooms = self._hydrate(rows)
        except Exception as exc:
            raise database_failure(exc) from None
        if not rooms:
            raise ApiError(404, "RESOURCE_NOT_ACCESSIBLE", "The requested resource is unavailable.")
        return rooms[0]
