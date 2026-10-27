"""Read through the public view; never fall back to privileged base listing tables."""

from uuid import UUID

from app.integrations.supabase.client import get_supabase_client
from app.schemas.rooms import RoomFilters

ROOM_COLUMNS = (
    "listing_id,listing_version_id,title,description,province,district,rent_vnd,deposit_vnd,"
    "area_m2,availability,available_from,amenities,published_at"
)


class RoomRepository:
    @staticmethod
    def _rows(query, *, complete: bool = False) -> list[dict]:
        response = query.execute()
        data = response.data
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise ValueError("Invalid database response")
        if complete and response.count != len(data):
            # PostgREST's configurable row cap must not silently omit snapshot children.
            raise ValueError("Incomplete database response")
        return data

    def list_public(self, filters: RoomFilters) -> list[dict]:
        query = get_supabase_client().table("public_room_versions").select(ROOM_COLUMNS)
        for column in ("province", "district", "availability"):
            value = getattr(filters, column)
            if value is not None:
                query = query.eq(column, value)
        for column in ("rent_vnd", "deposit_vnd", "area_m2"):
            low, high = getattr(filters, f"min_{column}"), getattr(filters, f"max_{column}")
            if low is not None:
                query = query.gte(column, str(low))
            if high is not None:
                query = query.lte(column, str(high))
        if filters.amenities:
            query = query.contains("amenities", filters.amenities)
        if filters.sort == "newest":
            query = query.order("published_at", desc=True)
        else:
            query = query.order("rent_vnd", desc=filters.sort == "rent_desc")
        query = query.order("listing_id")
        # PostgREST range end is inclusive; fetch one extra row for has_more.
        return self._rows(query.range(filters.offset, filters.offset + filters.limit))

    def get_public(self, listing_id: UUID) -> list[dict]:
        query = get_supabase_client().table("public_room_versions").select(ROOM_COLUMNS)
        return self._rows(query.eq("listing_id", str(listing_id)).limit(1))

    def images(self, version_ids: list[str]) -> list[dict]:
        query = (
            get_supabase_client()
            .table("listing_images")
            .select("listing_version_id,display_order,alt_text", count="exact")
        )
        return self._rows(
            query.in_("listing_version_id", version_ids).order("display_order"), complete=True
        )

    def costs(self, version_ids: list[str]) -> list[dict]:
        query = (
            get_supabase_client()
            .table("listing_costs")
            .select(
                "listing_version_id,cost_type,disclosure_status,amount_vnd,billing_period,notes",
                count="exact",
            )
        )
        return self._rows(
            query.in_("listing_version_id", version_ids).order("cost_type"), complete=True
        )

    def still_public(self, listing_ids: list[str]) -> list[dict]:
        query = (
            get_supabase_client()
            .table("public_room_versions")
            .select("listing_id,listing_version_id")
        )
        return self._rows(query.in_("listing_id", listing_ids))
