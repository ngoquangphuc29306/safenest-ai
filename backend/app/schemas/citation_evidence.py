"""Phase 2A INTERNAL protocol, never an HTTP, LLM or production worker schema.

These models validate shape and bindings, not legal applicability. Only trusted
Backend code may construct them from approved registry/snapshot reads.
"""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from app.integrations.ai.provenance import Identifier
from app.schemas.legal_resolution import Hash, InternalModel

Ordinal = Annotated[StrictInt, Field(ge=1)]
Epoch = Annotated[StrictInt, Field(ge=1)]
Label = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^\s].*$")]


class FrozenCitationContext(InternalModel):
    protocol_version: Literal["citation-evidence-v1"] = "citation-evidence-v1"
    corpus_version: Identifier
    manifest_id: UUID | None = None
    manifest_epoch: Epoch | None = None
    manifest_digest: Hash | None = None
    policy_id: UUID | None = None
    policy_epoch: Epoch | None = None
    policy_digest: Hash | None = None

    @model_validator(mode="after")
    def complete_release_pair(self) -> Self:
        fields = (self.manifest_id, self.manifest_epoch, self.manifest_digest,
                  self.policy_id, self.policy_epoch, self.policy_digest)
        if any(value is not None for value in fields) and any(value is None for value in fields):
            raise ValueError("Pinned registry releases must be complete")
        return self


class CitationChunkEvidence(InternalModel):
    legal_chunk_id: UUID
    chunk_index: Annotated[StrictInt, Field(ge=0)]
    content_sha256: Hash
    article_number: Label
    clause_number: Label | None


class CitationEvidence(InternalModel):
    reference_ordinal: Annotated[StrictInt, Field(ge=1, le=5)]
    legal_document_id: UUID
    source_sha256: Hash
    approval_epoch: Epoch
    article_number: Label
    clause_number: Label | None
    chunks: tuple[CitationChunkEvidence, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def complete_context(self) -> Self:
        if len({chunk.legal_chunk_id for chunk in self.chunks}) != len(self.chunks):
            raise ValueError("Repeated context chunk")
        if not any((chunk.article_number, chunk.clause_number) ==
                   (self.article_number, self.clause_number) for chunk in self.chunks):
            raise ValueError("Citation primary anchor is absent")
        return self


class FindingCitationEvidence(InternalModel):
    finding_ordinal: Annotated[StrictInt, Field(ge=1, le=30)]
    finding_id: Annotated[str, Field(pattern=r"^finding-[1-9][0-9]?$")]
    outcome: Literal["verified", "abstained", "not_configured"]
    references: tuple[CitationEvidence, ...] = Field(max_length=5)

    @model_validator(mode="after")
    def honest_outcome(self) -> Self:
        if self.finding_id != f"finding-{self.finding_ordinal}":
            raise ValueError("Finding identity differs from ordinal")
        if (self.outcome == "verified") != bool(self.references):
            raise ValueError("Verified requires citation evidence")
        if [r.reference_ordinal for r in self.references] != list(range(1, len(self.references) + 1)):
            raise ValueError("Reference ordinals must be complete and ordered")
        identities = [(r.legal_document_id, r.article_number, r.clause_number)
                      for r in self.references]
        if len(set(identities)) != len(identities):
            raise ValueError("Duplicate reference")
        return self


class CitationEvidenceBundle(InternalModel):
    protocol_version: Literal["citation-evidence-v1"] = "citation-evidence-v1"
    review_id: UUID
    run_id: UUID
    contract_id: UUID
    corpus_version: Identifier
    report_digest: Hash
    context: FrozenCitationContext
    findings: tuple[FindingCitationEvidence, ...] = Field(max_length=30)

    @model_validator(mode="after")
    def pinned_identity(self) -> Self:
        if self.corpus_version != self.context.corpus_version:
            raise ValueError("Evidence corpus differs from frozen context")
        if [f.finding_ordinal for f in self.findings] != list(range(1, len(self.findings) + 1)):
            raise ValueError("Finding ordinals must be complete and ordered")
        configured = self.context.policy_id is not None
        if any((f.outcome == "not_configured") == configured for f in self.findings):
            raise ValueError("Finding outcome differs from registry configuration")
        return self


class CitationFinalizationResult(InternalModel):
    outcome: Literal["accepted", "replayed", "stale", "deleted", "source_changed", "conflict"]
