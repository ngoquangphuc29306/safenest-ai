"""Owner-scoped metadata and durable upload reconciliation state."""

from app.integrations.supabase.client import get_supabase_client

PUBLIC_METADATA = "id,original_filename,detected_content_type,size_bytes,deletion_status,created_at"


class ContractRepository:
    @staticmethod
    def _one(query) -> dict:
        rows = query.execute().data
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise ValueError("Unexpected metadata response")
        return rows[0]

    def reserve(self, metadata: dict) -> dict:
        return self._one(
            get_supabase_client().table("contracts").insert(metadata).select(PUBLIC_METADATA)
        )

    def ready(self, contract_id: str, owner_id: str) -> dict:
        query = get_supabase_client().table("contracts").update({"upload_status": "ready"})
        return self._one(
            query.eq("id", contract_id)
            .eq("owner_id", owner_id)
            .eq("upload_status", "pending")
            .select(PUBLIC_METADATA)
        )

    def require_cleanup(self, contract_id: str, owner_id: str) -> None:
        query = (
            get_supabase_client().table("contracts").update({"upload_status": "cleanup_required"})
        )
        self._one(
            query.eq("id", contract_id)
            .eq("owner_id", owner_id)
            .in_("upload_status", ["pending", "ready", "cleanup_required"])
            .select("id")
        )

    def discard(self, contract_id: str, owner_id: str) -> None:
        query = get_supabase_client().table("contracts").delete()
        query.eq("id", contract_id).eq("owner_id", owner_id).eq(
            "upload_status", "cleanup_required"
        ).execute()

    def require_ready_active(self, contract_id: str, owner_id: str) -> dict:
        """Return one private source only while it remains accessible to its owner."""
        query = get_supabase_client().table("contracts").select(
            "id,storage_path,detected_content_type"
        )
        return self._one(
            query.eq("id", contract_id)
            .eq("owner_id", owner_id)
            .eq("upload_status", "ready")
            .eq("deletion_status", "active")
        )

    def create_extraction(self, metadata: dict) -> dict:
        return self._one(
            get_supabase_client()
            .table("contract_extractions")
            .insert(metadata)
            .select("id,contract_id,extractor_type,status,page_count,extracted_text_path,created_at")
        )
