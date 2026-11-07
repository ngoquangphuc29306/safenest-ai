"""Owner-only read/create/delete flows. AI execution is never in an HTTP request."""

import hashlib
from uuid import UUID

from app.core.errors import ApiError
from app.core.review_config import ReviewSettings
from app.repositories.reviews import ReviewRepository
from app.schemas.contracts import ContractCreated, ContractPage
from app.schemas.reviews import (
    DeletionAccepted,
    DeletionResponse,
    ReviewAccepted,
    ReviewPage,
    VersionedContractReviewResponse,
)
from app.services.operations import operation


class ReviewService:
    def __init__(self, repository: ReviewRepository, settings: ReviewSettings):
        self.repository = repository
        self.settings = settings

    def create(self, actor: UUID, contract_id: UUID, key: UUID) -> tuple[ReviewAccepted, bool]:
        key_hash = hashlib.sha256(str(key).encode()).hexdigest()
        fingerprint = hashlib.sha256(f"v1:contract_review:{contract_id}:{{}}".encode()).hexdigest()

        def create():
            data = self.repository.create(
                actor,
                contract_id,
                key_hash,
                fingerprint,
                self.settings.corpus_version,
                self.settings.max_attempts,
                schema_version=self.settings.schema_version,
            )
            if type(data.get("created")) is not bool:
                raise ValueError("Invalid create response")
            review = VersionedContractReviewResponse.model_validate(data["review"])
            if review.contract_id != contract_id:
                raise ValueError("Unexpected contract")
            return ReviewAccepted(
                review_id=review.review_id,
                contract_id=review.contract_id,
                status=review.status,
                status_url=f"/api/v1/reviews/{review.review_id}",
            ), data["created"]

        return operation(create)

    def get(self, actor: UUID, review_id: UUID) -> VersionedContractReviewResponse:
        def read():
            review = VersionedContractReviewResponse.model_validate(
                self.repository.get_review(actor, review_id)
            )
            if review.review_id != review_id:
                raise ValueError("Unexpected review")
            return review

        return operation(read)

    def contract(self, actor: UUID, contract_id: UUID) -> ContractCreated:
        def read():
            contract = ContractCreated.model_validate(
                self.repository.get_contract(actor, contract_id)
            )
            if contract.contract_id != contract_id:
                raise ValueError("Unexpected contract")
            return contract

        return operation(read)

    def history(self, actor: UUID, contract_id: UUID, limit: int, offset: int) -> ReviewPage:
        def read():
            rows = self.repository.rpc(
                "list_my_contract_reviews",
                p_actor_id=str(actor),
                p_contract_id=str(contract_id),
                p_limit=limit + 1,
                p_offset=offset,
            )
            if not isinstance(rows, list):
                raise ValueError("Invalid review page")
            if any(UUID(row["contract_id"]) != contract_id for row in rows):
                raise ValueError("Unexpected review contract")
            return ReviewPage(
                items=[VersionedContractReviewResponse.model_validate(r) for r in rows[:limit]],
                limit=limit,
                offset=offset,
                has_more=len(rows) > limit,
            )

        return operation(read)

    def contracts(self, actor: UUID, limit: int, offset: int) -> ContractPage:
        def read():
            rows = self.repository.list_contracts(actor, limit, offset)
            if not isinstance(rows, list):
                raise ValueError("Invalid contract page")
            return ContractPage(
                items=[ContractCreated.model_validate(r) for r in rows[:limit]],
                limit=limit,
                offset=offset,
                has_more=len(rows) > limit,
            )

        return operation(read)

    def delete(self, actor: UUID, contract_id: UUID) -> DeletionAccepted:
        def accept():
            deletion_id = UUID(self.repository.request_deletion(actor, contract_id))
            return DeletionAccepted(
                deletion_request_id=deletion_id,
                status_url=f"/api/v1/deletion-requests/{deletion_id}",
            )

        return operation(accept)

    def deletion(self, actor: UUID, deletion_id: UUID) -> DeletionResponse:
        def read():
            response = DeletionResponse.model_validate(
                self.repository.get_deletion(actor, deletion_id)
            )
            if response.deletion_request_id != deletion_id:
                raise ValueError("Unexpected deletion request")
            return response

        return operation(read)


def require_enabled(settings: ReviewSettings) -> None:
    if not settings.enabled:
        raise ApiError(503, "FEATURE_NOT_ENABLED", "Review/lifecycle prototype is not enabled.")
