"""Typed preparation and storage contracts for Gemini legal embeddings."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.legal_activation import ChunkActivationDecision, payload_hash
from app.schemas.legal_chunker import SourceSpan


class GenerationContextFragment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str
    source_span: SourceSpan
    text: str


class LegalEmbeddingInput(BaseModel):
    """Source-linked input; blocked inputs may be inspected but never sent to the API."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str
    document_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str
    source_spans: list[SourceSpan]
    source_text: str
    embedding_text: str
    embedding_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    generation_context: list[GenerationContextFragment]
    scope_category: str
    chunk_type: str
    amendment_roles: list[str] = Field(default_factory=list)
    legal_treatment: str
    model_id: str
    model_revision: str | None = None
    output_dimensionality: int = Field(ge=128, le=3072)
    input_policy_version: str
    parser_version: str
    serializer_version: str
    chunker_version: str
    corpus_revision: str
    structural_eligibility: str
    legal_effect_verification: str
    retrieval_eligibility: str
    review_flags: list[str] = Field(default_factory=list)
    block_reasons: list[str] = Field(default_factory=list)
    eligibility: Literal["ELIGIBLE", "BLOCKED"]
    activation_decision: ChunkActivationDecision | None = None
    token_count: int | None = Field(default=None, ge=0)
    token_count_status: Literal["TOKEN_COUNT_UNVERIFIED", "VERIFIED", "OVER_BUDGET"] = (
        "TOKEN_COUNT_UNVERIFIED"
    )

    @model_validator(mode="after")
    def validate_input_integrity(self) -> LegalEmbeddingInput:
        import hashlib

        if hashlib.sha256(self.embedding_text.encode("utf-8")).hexdigest() != self.embedding_text_sha256:
            raise ValueError("embedding_text_sha256 does not match embedding_text")
        if self.eligibility == "ELIGIBLE" and self.block_reasons:
            raise ValueError("eligible input cannot contain block_reasons")
        if self.eligibility == "BLOCKED" and not self.block_reasons:
            raise ValueError("blocked input must explain its block_reasons")
        if self.token_count_status == "VERIFIED" and self.token_count is None:
            raise ValueError("verified token count requires token_count")
        if self.token_count_status == "TOKEN_COUNT_UNVERIFIED" and self.token_count is not None:
            raise ValueError("unverified token count must not contain token_count")
        for fragment in self.generation_context:
            if fragment.document_id != self.document_id or fragment.source_sha256 != self.source_sha256:
                raise ValueError("generation context must belong to the same source snapshot")
        if self.activation_decision is not None:
            decision = self.activation_decision
            actual_context_hash = payload_hash([
                [f.document_id, f.source_sha256, f.scope_id, f.source_span.model_dump(), f.text]
                for f in self.generation_context
            ])
            if (
                decision.document_id != self.document_id
                or decision.chunk_id != self.chunk_id or decision.scope_id != self.scope_id
                or decision.source_sha256 != self.source_sha256
                or decision.scope_category != self.scope_category
                or decision.chunk_type != self.chunk_type
                or decision.amendment_roles != self.amendment_roles
                or decision.review_flags != self.review_flags
                or decision.source_text_sha256 != hashlib.sha256(self.source_text.encode()).hexdigest()
                or decision.source_spans_sha256 != payload_hash([s.model_dump() for s in self.source_spans])
                or decision.context_sha256 != actual_context_hash
                or decision.legal_verification_status != self.legal_effect_verification
                or decision.retrieval_eligibility != self.retrieval_eligibility
                or (self.eligibility == "ELIGIBLE" and decision.embedding_eligibility != "ELIGIBLE")
            ):
                raise ValueError("activation decision does not match input evidence")
        return self


class EmbeddingTokenCount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    input_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    token_count: int = Field(ge=0)
    status: Literal["VERIFIED"] = "VERIFIED"
    counted_by: Literal["gemini_models_count_tokens"] = "gemini_models_count_tokens"


class GeminiEmbeddingRecord(BaseModel):
    """Portable record contract; it is not a database schema or migration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str
    document_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_spans: list[SourceSpan]
    scope_id: str
    scope_category: str
    chunk_type: str
    amendment_roles: list[str] = Field(default_factory=list)
    model_id: str
    model_revision: str | None = None
    output_dimensionality: int = Field(ge=128, le=3072)
    input_policy_version: str
    embedding_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    token_count: int | None = Field(default=None, ge=0)
    token_count_status: Literal["TOKEN_COUNT_UNVERIFIED", "VERIFIED", "OVER_BUDGET"]
    structural_eligibility: str
    legal_effect_verification: str
    retrieval_eligibility: str
    review_flags: list[str] = Field(default_factory=list)
    processing_status: Literal["BLOCKED", "NOT_REQUESTED", "TOKEN_COUNTED", "EMBEDDED", "FAILED"]
    activation_decision: ChunkActivationDecision | None = None
    vector: list[float] | None = None

    @model_validator(mode="after")
    def validate_vector(self) -> GeminiEmbeddingRecord:
        if self.processing_status == "EMBEDDED":
            if self.vector is None or len(self.vector) != self.output_dimensionality:
                raise ValueError("embedded record must contain a vector of the configured dimension")
        elif self.vector is not None:
            raise ValueError("vector is only valid for processing_status=EMBEDDED")
        if self.token_count_status == "VERIFIED" and self.token_count is None:
            raise ValueError("verified token count requires token_count")
        return self
