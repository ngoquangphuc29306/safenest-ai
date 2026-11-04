"""Internal DTOs for source-preserving Markdown legal-corpus parsing."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.legal_parser import (
    IntegrityReport,
    LegalNode,
    ParserIssue,
    ParserStatus,
    SourceBlock,
)


class MarkdownSourceProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1, max_length=200)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_path: str = Field(min_length=1, max_length=500)
    source_format: Literal["markdown"] = "markdown"


class MarkdownLegalScope(BaseModel):
    """Observed parser scope; target resolution is never implied by the scope label."""

    model_config = ConfigDict(extra="forbid")

    scope_id: str = Field(min_length=1, max_length=240)
    scope_type: Literal["document", "amendment_quote", "appendix"]
    parent_scope_id: str | None = None
    source_node_id: str | None = None
    source_label: str | None = None
    target_expression: str | None = None
    target_document_number: str | None = None
    target_resolution_status: Literal["not_applicable", "unresolved"]


class AmendmentTargetResolution(BaseModel):
    """Provenance for metadata-supported targets; never implies current legal effect."""

    model_config = ConfigDict(extra="forbid")
    instruction_node_id: str = Field(min_length=1)
    status: Literal["RESOLVED_ARTICLE", "PARTIALLY_RESOLVED", "UNRESOLVED"]
    target_documents: list[str] = Field(default_factory=list)
    target_articles: list[str] = Field(default_factory=list)
    resolution_level: Literal["document_article", "document", "unresolved"]
    mapping_sources: list[str] = Field(default_factory=list)
    source_instruction: str
    target_detail_status: Literal["unverified", "not_stated", "unresolved"]
    target_classification: Literal[
        "TARGET_IN_CORPUS", "TARGET_OUTSIDE_CORPUS", "PARTIALLY_RESOLVED", "UNRESOLVED"
    ] = "UNRESOLVED"
    target_reference_spans: list[tuple[int, int]] = Field(default_factory=list)
    classification_evidence: list[str] = Field(default_factory=list)


class MarkdownNodeEligibility(BaseModel):
    """Eligibility observations; never imply legal effect or perform retrieval filtering."""

    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(min_length=1)
    structural_eligibility: Literal["ELIGIBLE", "NEEDS_REVIEW"]
    legal_effect_verification: Literal["VERIFIED", "UNVERIFIED", "NOT_APPLICABLE"]
    retrieval_eligibility: Literal["ELIGIBLE", "EXCLUDED_FROM_RETRIEVAL"]
    reason_codes: list[str] = Field(default_factory=list)


class ParsedMarkdownLegalDocument(BaseModel):
    """Technical AST plus verbatim parsed corpus metadata; never legal approval."""

    model_config = ConfigDict(extra="forbid")

    source: MarkdownSourceProvenance
    document_metadata: dict[str, Any]
    parser_version: str
    serializer_version: str
    canonical_text: str
    canonical_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: ParserStatus
    blocks: list[SourceBlock]
    nodes: list[LegalNode]
    scopes: list[MarkdownLegalScope] = Field(default_factory=list)
    unassigned_block_indices: list[int] = Field(default_factory=list)
    issues: list[ParserIssue] = Field(default_factory=list)
    integrity: IntegrityReport
    citation_ready: Literal[False] = False
    version_links: list[dict[str, Any]] = Field(default_factory=list)
    amendment_resolutions: list[AmendmentTargetResolution] = Field(default_factory=list)
    node_eligibility: list[MarkdownNodeEligibility] = Field(default_factory=list)


class MarkdownCorpusParseReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parser_version: str
    source_documents_discovered: int = Field(ge=0)
    documents_parsed: int = Field(ge=0)
    documents_skipped: int = Field(ge=0)
    documents: list[ParsedMarkdownLegalDocument]
    skipped_paths: list[str] = Field(default_factory=list)
    status_counts: dict[str, int]
    node_type_counts: dict[str, int]
    issue_code_counts: dict[str, int]
