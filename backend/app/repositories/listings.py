"""All listing writes are single database transactions through role/owner-checked RPCs."""

from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class ListingRepository:
    def command(self, name: str, actor: UUID, **parameters):
        return (
            get_supabase_client().rpc(name, {"p_actor_id": str(actor), **parameters}).execute().data
        )

    def list_owned(self, actor: UUID, limit: int, offset: int) -> list[dict]:
        data = self.command("list_my_listings", actor, p_limit=limit + 1, p_offset=offset)
        if not isinstance(data, list):
            raise ValueError("Invalid listing response")
        return data

    def get_owned(self, actor: UUID, listing_id: UUID) -> dict:
        data = self.command("get_my_listing", actor, p_listing_id=str(listing_id))
        if not isinstance(data, dict):
            raise ValueError("Invalid listing response")
        return data

    def queue(self, actor: UUID, status: str, limit: int, offset: int) -> list[dict]:
        data = self.command(
            "get_listing_moderation_queue",
            actor,
            p_status=status,
            p_limit=limit + 1,
            p_offset=offset,
        )
        if not isinstance(data, list):
            raise ValueError("Invalid moderation response")
        return data
