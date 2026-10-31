"""Backend-only B1 inputs. Shape validation does not confer curation authority.

Not HTTP/LLM DTOs. A future B2 loader must supply these from trusted registry reads.
"""

from uuid import UUID

from app.schemas.citation_evidence import Epoch, FrozenCitationContext
from app.schemas.legal_resolution import Hash, InternalModel


class FrozenReviewIdentity(InternalModel):
    job_id: UUID
    lease_token: UUID
    review_id: UUID
    run_id: UUID
    contract_id: UUID
    context: FrozenCitationContext


class ReviewedSourceApproval(InternalModel):
    legal_document_id: UUID
    corpus_version: str
    source_sha256: Hash
    approval_epoch: Epoch
