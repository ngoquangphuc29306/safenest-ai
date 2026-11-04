"""Typed offline artifacts for hierarchical legal chunking (not database models)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.legal_parser import SourceBlock, TableRow

CHUNKER_VERSION = "legal-chunker-v0.3"


class ChunkValidationStatus(StrEnum):
    VALID_FOR_OFFLINE_EXPERIMENT = "valid_for_offline_experiment"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"
    ELIGIBLE_FOR_EMBEDDING = "eligible_for_embedding"


class ChunkType(StrEnum):
    PREAMBLE = "preamble"
    STRUCTURAL_CONTEXT = "structural_context"
    ARTICLE = "article"
    CLAUSE = "clause"
    POINT = "point"
    TABLE = "table"
    AMENDMENT_INSTRUCTION = "amendment_instruction"
    QUOTED_PROVISION = "quoted_provision"
    UNRESOLVED = "unresolved"


class TokenCountStatus(StrEnum):
    TOKEN_COUNT_UNVERIFIED = "TOKEN_COUNT_UNVERIFIED"
    VERIFIED = "VERIFIED"


class EmbeddingEligibility(StrEnum):
    NOT_ASSESSED = "not_assessed"
    NEEDS_REVIEW = "needs_review"
    CONTEXT_ONLY = "context_only"
    BLOCKED_UNVERIFIED_AMENDMENT = "blocked_unverified_amendment"
    BLOCKED_UNVERIFIED_QUOTED_PROVISION = "blocked_unverified_quoted_provision"
    ELIGIBLE_FOR_EXPERIMENTAL_EMBEDDING = "eligible_for_experimental_embedding"


class SourceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    block_index: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def valid_range(self) -> SourceSpan:
        if self.end < self.start:
            raise ValueError("Source span end must not precede start.")
        return self


class HierarchyEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str
    node_type: str
    label: str | None = None
    title: str | None = None


class ParentContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    parent_context_id: str
    document_id: str
    scope_id: str
    article_node_id: str
    source_node_ids: list[str]
    source_text: str
    source_block_indices: list[int]
    source_spans: list[SourceSpan]
    hierarchy_path: list[HierarchyEntry]
    order: int = Field(ge=0)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    parser_version: str
    chunker_version: str
    validation_status: ChunkValidationStatus


class EmbeddingSegmentCandidate(BaseModel):
    """Prepared input record; candidate eligibility never implies legal approval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    segment_id: str
    text: str
    target_model_id: str = "bkai-foundation-models/vietnamese-bi-encoder"
    model_revision: str | None = None
    tokenizer_id: str | None = None
    tokenizer_revision: str | None = None
    segmenter_id: str | None = None
    segmenter_version: str | None = None
    preprocessing_version: str | None = None
    preprocessing_status: Literal["NOT_APPLIED", "APPLIED"] = "NOT_APPLIED"
    segment_order: int = Field(default=0, ge=0)
    source_text: str | None = None
    context_text: str = ""
    source_block_indices: list[int] = Field(default_factory=list)
    source_spans: list[SourceSpan] = Field(default_factory=list)
    context_source_block_indices: list[int] = Field(default_factory=list)
    context_source_spans: list[SourceSpan] = Field(default_factory=list)
    token_count: int | None = None
    token_count_status: TokenCountStatus = TokenCountStatus.TOKEN_COUNT_UNVERIFIED
    eligibility: EmbeddingEligibility = EmbeddingEligibility.NOT_ASSESSED
    approved_for_embedding: Literal[False] = False


class LegalChunk(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str
    document_id: str
    scope_id: str
    source_node_ids: list[str]
    parent_node_id: str | None = None
    parent_context_id: str | None = None
    chunk_type: ChunkType
    hierarchy_path: list[HierarchyEntry]
    source_text: str
    retrieval_context: str = ""
    context_source_node_ids: list[str] = Field(default_factory=list)
    context_source_block_indices: list[int] = Field(default_factory=list)
    context_source_spans: list[SourceSpan] = Field(default_factory=list)
    retrieval_text: str
    source_block_indices: list[int]
    source_spans: list[SourceSpan]
    table_rows: list[TableRow] = Field(default_factory=list)
    order: int = Field(ge=0)
    article_number: str | None = None
    clause_number: str | None = None
    point_label: str | None = None
    amendment_role: str | None = None
    legal_treatment: str = "ORIGINAL_OR_UNCLASSIFIED_SOURCE"
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    corpus_revision: str
    parser_version: str
    serializer_version: str
    chunker_version: str = CHUNKER_VERSION
    validation_status: ChunkValidationStatus
    validation_codes: list[str] = Field(default_factory=list)
    embedding_eligibility: EmbeddingEligibility = EmbeddingEligibility.NOT_ASSESSED
    production_citation_eligible: Literal[False] = False
    embedding_segment_candidates: list[EmbeddingSegmentCandidate] = Field(default_factory=list)
    token_count_status: TokenCountStatus = TokenCountStatus.TOKEN_COUNT_UNVERIFIED


class ChunkingResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str
    source_sha256: str
    corpus_revision: str
    parent_contexts: list[ParentContext]
    retrieval_chunks: list[LegalChunk]
    validation_status: ChunkValidationStatus
    validation_codes: list[str] = Field(default_factory=list)


class MarkdownChunkingPolicy(BaseModel):
    """Experimental logical-unit budgets; never model input limits."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    target_tokens: int = Field(default=400, gt=0)
    soft_max_tokens: int = Field(default=600, gt=0)
    hard_max_tokens: int = Field(default=900, gt=0)
    min_tokens: int = Field(default=80, ge=0)

    @model_validator(mode="after")
    def ordered_limits(self):
        if not self.min_tokens <= self.target_tokens <= self.soft_max_tokens <= self.hard_max_tokens:
            raise ValueError("Token thresholds must be ordered")
        return self


class MarkdownLegalChunk(LegalChunk):
    parent_expansion_required: bool = False
    amendment_context_node_ids: list[str] = Field(default_factory=list)
    context_only: bool = False
    scope_category: str
    source_path: str
    token_count: int = Field(ge=0)
    token_counter: str
    structural_eligibility: str
    legal_effect_verification: Literal["UNVERIFIED"] = "UNVERIFIED"
    retrieval_eligibility: Literal["EXCLUDED_FROM_RETRIEVAL"] = "EXCLUDED_FROM_RETRIEVAL"
    context_parent_ids: list[str] = Field(default_factory=list)
    source_node_kinds: list[str]
    source_node_flags: dict[str, list[str]] = Field(default_factory=dict)
    source_node_roles: dict[str, str | None] = Field(default_factory=dict)
    table_source_blocks: list[SourceBlock] = Field(default_factory=list)
    amendment_roles: list[str] = Field(default_factory=list)
    amendment_target_expressions: list[str] = Field(default_factory=list)
    amendment_resolution_records: list[dict] = Field(default_factory=list)
    node_eligibility_records: list[dict] = Field(default_factory=list)


class MarkdownChunkingResult(ChunkingResult):
    retrieval_chunks: list[MarkdownLegalChunk]
    policy: MarkdownChunkingPolicy
    chunker_version: str = "legal-markdown-chunker-v0.1.1"
