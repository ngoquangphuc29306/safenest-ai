"""Internal retrieval states; none are HTTP response models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.legal_activation import ChunkActivationDecision


class RetrievedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["retrieved_candidate"] = "retrieved_candidate"
    namespace_id: str
    chunk_id: str
    document_id: str
    source_sha256: str
    scope_id: str
    scope_category: str
    amendment_roles: list[str]
    branch_ranks: dict[str, int]
    rrf_score: float = Field(gt=0)


class AmendmentResolution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["structurally_resolved", "partial", "unresolved"]
    legally_applicable: Literal["not_evaluated"] = "not_evaluated"
    source_bundle: list[dict] = Field(default_factory=list)
    blocked_reason_codes: list[str]


class ContextExpandedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["context_expanded_candidate"] = "context_expanded_candidate"
    candidate: RetrievedCandidate
    source_namespace_id: str | None = None
    context_sha256: str
    fragments: list[dict]
    activation_decision: ChunkActivationDecision | None = None
    amendment_resolution: AmendmentResolution | None = None
    blocked_reason_codes: list[str] = Field(default_factory=list)


class ValidatedEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["validated_evidence"] = "validated_evidence"
    expanded: ContextExpandedCandidate
    reference_token: str


class SourceCheckedReferenceContext(BaseModel):
    """Stored source checked for reference use, without independent citation permission."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["source_checked_reference_context"] = "source_checked_reference_context"
    expanded: ContextExpandedCandidate
