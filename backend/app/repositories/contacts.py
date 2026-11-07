from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class ContactRepository:
    def get(self, actor: UUID, listing_id: UUID) -> dict:
        return (
            get_supabase_client()
            .rpc("get_listing_contact", {"p_actor_id": str(actor), "p_listing_id": str(listing_id)})
            .execute()
            .data
        )
