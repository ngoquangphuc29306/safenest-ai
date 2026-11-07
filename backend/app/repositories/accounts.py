"""Service-client calls stay owner scoped; write authority is in backend-only RPCs."""

from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class AccountRepository:
    def get_profile(self, actor: UUID) -> dict:
        response = (
            get_supabase_client()
            .table("profiles")
            .select("user_id,full_name,phone,phone_sharing_consent_at")
            .eq("user_id", str(actor))
            .limit(1)
            .execute()
        )
        if not isinstance(response.data, list) or len(response.data) > 1:
            raise ValueError("Invalid profile response")
        profile = response.data[0] if response.data else {"user_id": str(actor)}
        if str(profile["user_id"]) != str(actor):
            raise ValueError("Unexpected profile owner")
        return {**profile, "roles": self.roles(actor)}

    def roles(self, actor: UUID) -> list[str]:
        response = (
            get_supabase_client()
            .table("user_roles")
            .select("user_id,role")
            .eq("user_id", str(actor))
            .execute()
        )
        if not isinstance(response.data, list):
            raise ValueError("Invalid roles response")
        if any(str(row["user_id"]) != str(actor) for row in response.data):
            raise ValueError("Unexpected role owner")
        return [row["role"] for row in response.data]

    def update_profile(self, actor: UUID, patch: dict) -> None:
        get_supabase_client().rpc(
            "update_my_profile", {"p_actor_id": str(actor), "p_patch": patch}
        ).execute()

    def activate_role(self, actor: UUID, role: str) -> None:
        get_supabase_client().rpc(
            "activate_my_role", {"p_actor_id": str(actor), "p_role": role}
        ).execute()
