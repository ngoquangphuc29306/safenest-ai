from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class ListingMediaRepository:
    def command(self, name: str, actor: UUID, **parameters):
        return (
            get_supabase_client().rpc(name, {"p_actor_id": str(actor), **parameters}).execute().data
        )

    def public(self, name: str, listing_id: UUID, **parameters):
        return (
            get_supabase_client()
            .rpc(name, {"p_listing_id": str(listing_id), **parameters})
            .execute()
            .data
        )
