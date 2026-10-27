"""Internal DTOs for the offline Vietnamese legal HTML parser evaluation suite.

These models are not HTTP schemas and do not represent verified legal sources.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ParserStatus(StrEnum):
    ACCEPTED_FOR_CHUNKING = "accepted_for_chunking"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


class IssueSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class BaseBlockKind(StrEnum):
    TEXT = "text"
    TABLE = "table"


class LegalNodeKind(StrEnum):
    PREAMBLE = "preamble"
    PART = "part"
    CHAPTER = "chapter"
    SECTION = "section"
    SUBSECTION = "subsection"
    APPENDIX = "appendix"
    ARTICLE = "article"
    CLAUSE = "clause"
    POINT = "point"
    TABLE = "table"
    UNKNOWN = "unknown"


class AmendmentRole(StrEnum):
    INSTRUCTION = "amendment_instruction"
    QUOTED_PROVISION = "quoted_provision"


class AnnotationReviewStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class ParserIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    severity: IssueSeverity
    block_index: int | None = Field(default=None, ge=0)
    node_id: str | None = None
    message: str = Field(min_length=1, max_length=500)


class LegalHtmlSource(BaseModel):
    """Raw local/source-adapter input. Raw bytes are never logged by this module."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1, max_length=200)
    raw_html: bytes = Field(repr=False)
    origin: str = Field(default="local_fixture", min_length=1, max_length=200)
    dataset_revision: str | None = Field(default=None, max_length=200)
    metadata_id: str | None = Field(default=None, max_length=200)


class SourceProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    raw_html_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    origin: str
    dataset_revision: str | None = None
    metadata_id: str | None = None


class TableCell(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    rowspan: int = Field(ge=1)
    colspan: int = Field(ge=1)
    is_header: bool


class TableRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_index: int = Field(ge=0)
    cells: list[TableCell]


class SourceBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_index: int = Field(ge=0)
    kind: BaseBlockKind
    text: str = Field(min_length=1)
    source_dom_path: str = Field(min_length=1)
    canonical_text_span: tuple[int, int]
    table_rows: list[TableRow] | None = None


class LegalNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1)
    kind: LegalNodeKind
    label_raw: str | None = None
    title_raw: str | None = None
    scope_id: str = Field(min_length=1)
    parent_id: str | None = None
    order: int = Field(ge=0)
    source_block_indices: list[int] = Field(min_length=1)
    canonical_text_span: tuple[int, int]
    raw_text: str = Field(min_length=1)
    flags: list[str] = Field(default_factory=list)
    amendment_role: AmendmentRole | None = None
    amendment_target_expression: str | None = None
    amendment_target_verified: Literal[False] = False


class IntegrityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    missing_block_indices: list[int] = Field(default_factory=list)
    duplicate_block_indices: list[int] = Field(default_factory=list)
    source_coverage_ratio: float = Field(ge=0, le=1)
    deterministic_artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ParsedLegalDocument(BaseModel):
    """A technical parse artifact; it is never an authoritative legal citation."""

    model_config = ConfigDict(extra="forbid")

    source: SourceProvenance
    parser_version: str
    serializer_version: str
    canonical_text: str
    canonical_text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: ParserStatus
    blocks: list[SourceBlock]
    nodes: list[LegalNode]
    unassigned_block_indices: list[int] = Field(default_factory=list)
    issues: list[ParserIssue] = Field(default_factory=list)
    integrity: IntegrityReport
    citation_ready: Literal[False] = False


class GoldAnnotationNode(BaseModel):
    """Human-reviewable comparison target. Draft values are not ground truth."""

    model_config = ConfigDict(extra="forbid")

    gold_node_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    label: str | None = None
    scope_id: str | None = None
    parent_gold_node_id: str | None = None
    source_block_indices: list[int] = Field(default_factory=list)
    source_text: str | None = None
    quoted: bool = False
    notes: str | None = None


class GoldAnnotation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    annotation_version: Literal["1.0"] = "1.0"
    document_id: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    annotator: str = Field(min_length=1)
    review_status: AnnotationReviewStatus
    nodes: list[GoldAnnotationNode] = Field(default_factory=list)
    reviewed_by: str | None = None
    reviewed_at: str | None = None


class EvaluationDocumentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    annotation_review_status: AnnotationReviewStatus
    authoritative_metrics_available: bool
    source_coverage_ratio: float = Field(ge=0, le=1)
    matched_node_count: int = Field(ge=0)
    prediction_node_count: int = Field(ge=0)
    gold_node_count: int = Field(ge=0)
    issues: list[ParserIssue] = Field(default_factory=list)
    metrics: dict[str, object] = Field(default_factory=dict)


class EvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluator_version: str
    documents: list[EvaluationDocumentReport]
    authoritative_metrics_available: bool
    aggregate_metrics: dict[str, object] = Field(default_factory=dict)
