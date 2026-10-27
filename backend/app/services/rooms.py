"""Public snapshot hydration and safe handling of database failures."""

from collections import defaultdict
from uuid import UUID

from app.core.errors import ApiError
from app.repositories.rooms import RoomRepository
from app.schemas.rooms import PublicRoomRecord, Room, RoomCost, RoomFilters, RoomImage, RoomPage
from app.services.failures import database_failure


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
