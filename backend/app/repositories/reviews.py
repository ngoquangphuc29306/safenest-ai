"""No multi-request pseudo transactions: all lifecycle writes are database RPCs."""

from uuid import UUID

from app.integrations.supabase.client import get_supabase_client


class ReviewRepository:
    def __init__(self, client=None):
        self.client = client

    def rpc(self, name: str, **parameters):
        client = self.client if self.client is not None else get_supabase_client()
        return client.rpc(name, parameters).execute().data

    def create(
        self,
        actor: UUID,
        contract_id: UUID,
        key_hash: str,
        fingerprint: str,
        corpus_version: str,
        max_attempts: int,
        schema_version: str = "1.0",
    ) -> dict:
        parameters = dict(
            p_actor_id=str(actor),
            p_contract_id=str(contract_id),
            p_key_hash=key_hash,
            p_fingerprint=fingerprint,
            p_corpus_version=corpus_version,
            p_max_attempts=max_attempts,
        )
        if schema_version != "1.0":
            # Only after migration 0019: the 6-argument function of 0005 has no such parameter.
            parameters["p_schema_version"] = schema_version
        return self.rpc("create_contract_review", **parameters)

    def get_review(self, actor: UUID, review_id: UUID) -> dict:
        return self.rpc("get_my_review", p_actor_id=str(actor), p_review_id=str(review_id))

    def get_contract(self, actor: UUID, contract_id: UUID) -> dict:
        return self.rpc("get_my_contract", p_actor_id=str(actor), p_contract_id=str(contract_id))

    def list_contracts(self, actor: UUID, limit: int, offset: int) -> list[dict]:
        return self.rpc(
            "list_my_contracts", p_actor_id=str(actor), p_limit=limit + 1, p_offset=offset
        )

    def request_deletion(self, actor: UUID, contract_id: UUID) -> str:
        return self.rpc(
            "request_contract_deletion", p_actor_id=str(actor), p_contract_id=str(contract_id)
        )

    def get_deletion(self, actor: UUID, deletion_id: UUID) -> dict:
        return self.rpc(
            "get_my_deletion_request", p_actor_id=str(actor), p_deletion_id=str(deletion_id)
        )
