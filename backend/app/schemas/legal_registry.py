"""B2 private RPC protocol. Never HTTP, LLM input or a curation authority API."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StrictBool, StrictInt

from app.integrations.ai.provenance import Identifier
from app.schemas.citation_evidence import CitationChunkEvidence, Epoch, Label
from app.schemas.legal_resolution import CorpusChunk, Hash, InternalModel, Nonblank
from app.schemas.review_bridge import FrozenReviewIdentity
from app.schemas.reviews import LegalReference

MAX_REGISTRY_BYTES = 1048576


class RegistryScope(InternalModel):
    # Expected identities are assertions ONLY. RPC independently derives them;
    # review/run/contract/corpus below are NOT sent as selectors to PostgreSQL.
    job_id: UUID
    lease_token: UUID
    execution_id: UUID
    review_id: UUID
    run_id: UUID
    contract_id: UUID
    corpus_version: Identifier


class RegistryEnvironment(InternalModel):
    database_name: Annotated[str, Field(pattern=r"^safenest_mvp_validation_[0-9a-f]{32}$")]
    test_environment: Literal["disposable_local"]


class RegistryPipeline(InternalModel):
    embedding_model: Literal["bkai-foundation-models/vietnamese-bi-encoder"]
    model_revision: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    preprocessing_version: Identifier
    segmenter_id: Identifier
    segmenter_version: Identifier
    dimension: Annotated[StrictInt, Field(ge=768, le=768)]


class ManifestCitation(InternalModel):
    legal_document_id: UUID
    source_sha256: Hash
    approval_epoch: Epoch
    article_number: Label
    clause_number: Label | None
    context_complete: StrictBool
    reference: LegalReference
    chunks: tuple[CitationChunkEvidence, ...] = Field(min_length=1, max_length=100)


class ManifestArtifact(InternalModel):
    corpus_version: Identifier
    pipeline: RegistryPipeline
    citations: tuple[ManifestCitation, ...] = Field(max_length=150)


class SyntheticPolicyArtifact(InternalModel):
    kind: Literal["synthetic-reviewed-allowlist-v1"]
    manifest_digest: Hash


class RegistryRelease(InternalModel):
    id: UUID
    corpus_version: Identifier
    artifact: dict
    digest: Hash
    approved: StrictBool
    approval_epoch: Epoch


class RegistryDocument(InternalModel):
    legal_document_id: UUID
    title: Nonblank
    document_number: Nonblank
    issuing_authority: Nonblank
    official_source_url: Nonblank
    source_sha256: Hash
    corpus_version: Identifier
    effective_from: date | None
    effective_until: date | None
    legal_status: Literal["verified_active"]
    verified_by: UUID
    verified_at: AwareDatetime
    approval_epoch: Epoch


class RegistryPayload(InternalModel):
    policy: RegistryRelease
    manifest: RegistryRelease
    documents: tuple[RegistryDocument, ...] = Field(max_length=150)
    chunks: tuple[CorpusChunk, ...] = Field(max_length=1000)
    expected_source_count: Annotated[StrictInt, Field(ge=0, le=150)]
    expected_chunk_count: Annotated[StrictInt, Field(ge=0, le=1000)]
    expected_citation_count: Annotated[StrictInt, Field(ge=0, le=150)]


RegistryOutcome = Literal[
    "loaded",
    "not_configured",
    "stale",
    "deleted",
    "invalid_context",
    "release_withdrawn",
    "epoch_changed",
    "snapshot_mismatch",
    "unsupported_policy",
    "response_too_large",
    "source_changed",
    "incomplete_snapshot",
]


class RegistryEnvelope(InternalModel):
    protocol_version: Literal["trusted-registry-b2-v1"]
    outcome: RegistryOutcome
    environment: RegistryEnvironment
    identity: FrozenReviewIdentity | None
    payload: RegistryPayload | None
    payload_digest: Hash | None
