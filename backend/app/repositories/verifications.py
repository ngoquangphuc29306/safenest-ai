from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class VerificationRepository:
    def command(self, name: str, actor: UUID, **parameters):
        return (
            get_supabase_client().rpc(name, {"p_actor_id": str(actor), **parameters}).execute().data
        )

    def public_badges(self, listing_id: UUID):
        return (
            get_supabase_client()
            .rpc("get_public_verification", {"p_listing_id": str(listing_id)})
            .execute()
            .data
        )
