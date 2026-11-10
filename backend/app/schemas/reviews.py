"""Version 1.0, three-tier artifact from D-15 and AI_INTERFACE_CONTRACT.

Shape validation is not proof of quote correctness, source authenticity or ownership.
No new bounds are imposed on limitations/disclaimer or other unbounded AI fields.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, model_validator

from app.schemas.coverage import CoverageLedger


class ReviewStatusEnum(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    NEEDS_ATTENTION = "needs_attention"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStatusEnum(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class InputQualityEnum(StrEnum):
    ACCEPTABLE = "acceptable"
    DEGRADED = "degraded"
    UNREADABLE = "unreadable"


class FindingSeverityEnum(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class FindingCategoryEnum(StrEnum):
    DEPOSIT = "deposit"
    TERMINATION = "termination"
    RENT_AND_FEES = "rent_and_fees"
    REPAIR_AND_DAMAGES = "repair_and_damages"
    PARTY_OBLIGATIONS = "party_obligations"
    CONTRACT_TERM = "contract_term"
    UNUSUAL_CLAUSE = "unusual_clause"
    OTHER = "other"


class QuoteStatusEnum(StrEnum):
    VERIFIED = "verified"
    UNCERTAIN = "uncertain"
    UNAVAILABLE = "unavailable"


class OverallRiskLevelEnum(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNDETERMINED = "undetermined"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


QuestionOrAction = Annotated[str, Field(max_length=300)]
QuoteText = Annotated[str, Field(max_length=1000)]
ReviewError = Literal[
    "DOCUMENT_UNREADABLE",
    "SCHEMA_VALIDATION_FAILED",
    "LLM_TIMEOUT",
    "PIPELINE_ERROR",
    "REVIEW_CANCELLED",
]


class ContractQuote(StrictModel):
    text: QuoteText | None
    # One-based pages are a prototype interpretation awaiting AI agreement.
    page: int | None = Field(default=None, ge=1, strict=True)
    quote_status: QuoteStatusEnum

    @model_validator(mode="after")
    def compatible_text(self) -> Self:
        if self.quote_status == "unavailable" and self.text not in (None, ""):
            raise ValueError("Unavailable quotes must not contain text")
        if self.quote_status == "verified" and not (self.text and self.text.strip()):
            raise ValueError("Verified quotes require text")
        return self


class LegalReference(StrictModel):
    legal_document_id: UUID
    document_number: str
    article_number: str
    clause_number: str | None
    source_url: HttpUrl
    corpus_version: str


class Finding(StrictModel):
    finding_id: str
    category: FindingCategoryEnum
    severity: FindingSeverityEnum
    title: str = Field(min_length=5, max_length=200)
    contract_quote: ContractQuote
    explanation: str = Field(min_length=20, max_length=2000)
    legal_references: list[LegalReference] = Field(max_length=5)
    recommended_questions: list[QuestionOrAction] = Field(max_length=5)
    recommended_actions: list[QuestionOrAction] = Field(max_length=5)
    limitations: list[str]


class OverallAssessment(StrictModel):
    summary: str = Field(min_length=20, max_length=1500)
    overall_risk_level: OverallRiskLevelEnum
    limitations: list[str]


class ContractReviewReport(StrictModel):
    schema_version: Literal["1.0"]
    corpus_version: str
    input_quality: InputQualityEnum
    document_summary: str = Field(min_length=10, max_length=1000)
    findings: list[Finding] = Field(max_length=30)
    overall_assessment: OverallAssessment
    disclaimer: str

    @model_validator(mode="after")
    def coherent_report(self) -> Self:
        if not self.corpus_version.strip():
            raise ValueError("A corpus version is required")
        if self.input_quality == "unreadable":
            raise ValueError("Unreadable reviews do not have a report")
        if len({finding.finding_id for finding in self.findings}) != len(self.findings):
            raise ValueError("Finding identifiers must be unique")
        for finding in self.findings:
            if any(ref.corpus_version != self.corpus_version for ref in finding.legal_references):
                raise ValueError("Reference corpus differs from report")
        return self


class ReferencePassage(StrictModel):
    """A legal passage the retrieval pipeline found for a contract clause, shown as REFERENCE ONLY.

    Built by the parent from database rows it served itself and re-checked (identity, hashes, parent context); the AI
    child only names a chunk. It is never a verified legal basis: ``applicability`` is always ``not_verified`` and
    ``independent_citation_eligible`` is not consulted or changed. Every field comes from stored metadata; none is invented."""

    passage_id: str = Field(pattern=r"^ref-[0-9]{1,3}$")
    finding_id: str | None
    contract_article_number: int | None = Field(default=None, ge=1, strict=True)
    document_number: str = Field(min_length=1, max_length=100)
    document_title: str = Field(min_length=1, max_length=300)
    document_type: str | None = Field(default=None, max_length=60)
    article_number: str | None = Field(default=None, max_length=20)
    clause_number: str | None = Field(default=None, max_length=20)
    point_label: str | None = Field(default=None, max_length=20)
    article_heading: str | None = Field(default=None, max_length=300)
    excerpt: str = Field(min_length=1, max_length=1500)
    excerpt_truncated: bool
    source_url: HttpUrl
    effective_from: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    corpus_version: str = Field(min_length=1)
    source_check: Literal["source_snapshot_checked"]
    applicability: Literal["not_verified"]
    structure_review_pending: bool

    @model_validator(mode="after")
    def https_source(self) -> Self:
        if self.source_url.scheme != "https":
            raise ValueError("A reference source link must be https")
        return self


class ContractReviewReportV1_1(ContractReviewReport):
    """Schema 1.1 = the unchanged 1.0 report plus a mandatory Coverage Ledger (spec 2026-11-06). A subclass, so every consumer
    typed against ``ContractReviewReport`` keeps working; a 1.1 payload never validates as 1.0 and vice versa."""

    schema_version: Literal["1.1"]
    coverage: CoverageLedger
    # Additive and optional (default empty): reports stored before this field existed still validate unchanged, and a reader
    # that does not know it can ignore it. Reference passages are not legal references and never become ``legal_references``.
    reference_passages: list[ReferencePassage] = Field(default_factory=list, max_length=15)

    @model_validator(mode="after")
    def ledger_links_findings(self) -> Self:
        linked = sorted(item.finding_id for item in self.coverage.items if item.finding_id is not None)
        if linked != sorted(finding.finding_id for finding in self.findings):
            raise ValueError("every finding is linked by exactly one risk_accepted clause, and only findings are linked")
        finding_ids = {finding.finding_id for finding in self.findings}
        if len({p.passage_id for p in self.reference_passages}) != len(self.reference_passages):
            raise ValueError("Reference passage identifiers must be unique")
        for passage in self.reference_passages:
            if passage.corpus_version != self.corpus_version:
                raise ValueError("Reference corpus differs from report")
            if passage.finding_id is not None and passage.finding_id not in finding_ids:
                raise ValueError("A reference passage names an unknown finding")
        return self


AnyContractReviewReport = Annotated[ContractReviewReport | ContractReviewReportV1_1, Field(discriminator="schema_version")]

class ContractReviewResponse(StrictModel):
    review_id: UUID
    contract_id: UUID
    status: ReviewStatusEnum
    error_code: ReviewError | None
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    completed_at: AwareDatetime | None
    report: ContractReviewReport | None

    @model_validator(mode="after")
    def lifecycle_matrix(self) -> Self:
        if self.status in {"queued", "processing"}:
            valid = self.report is None and self.error_code is None
        elif self.status == "completed":
            valid = (
                self.report is not None
                and self.report.input_quality == "acceptable"
                and self.error_code is None
            )
        elif self.status == "needs_attention":
            valid = (self.report is None and self.error_code == "DOCUMENT_UNREADABLE") or (
                self.report is not None
                and self.report.input_quality == "degraded"
                and self.error_code is None
            )
        elif self.status == "failed":
            valid = self.report is None and self.error_code in {
                "SCHEMA_VALIDATION_FAILED",
                "LLM_TIMEOUT",
                "PIPELINE_ERROR",
            }
        else:
            valid = self.report is None and self.error_code == "REVIEW_CANCELLED"
        if not valid:
            raise ValueError("Status/error/report matrix violated")
        if self.started_at is not None and self.started_at < self.created_at:
            raise ValueError("Start precedes creation")
        if self.completed_at is not None and self.completed_at < (
            self.started_at or self.created_at
        ):
            raise ValueError("Completion precedes start")
        return self


class VersionedContractReviewResponse(ContractReviewResponse):
    """What the HTTP API returns: a stored review of either report version (1.0, or 1.1 with its Coverage Ledger).
    ``ContractReviewResponse`` stays the frozen 1.0 shape of the exported contract_review-1.0 schema."""

    model_config = ConfigDict(extra="forbid", title="VersionedContractReviewResponse")
    report: AnyContractReviewReport | None

class LLMCandidateFinding(StrictModel):
    category: FindingCategoryEnum
    severity: FindingSeverityEnum
    title: str = Field(min_length=5, max_length=200)
    quote_candidate_text: QuoteText | None
    quote_candidate_page: int | None = Field(ge=1, strict=True)
    explanation: str = Field(min_length=20, max_length=2000)
    cited_law_keywords: list[str]
    recommended_questions: list[QuestionOrAction] = Field(max_length=5)
    recommended_actions: list[QuestionOrAction] = Field(max_length=5)
    limitations: list[str]


class LLMCandidateReport(StrictModel):
    document_summary: str = Field(min_length=10, max_length=1000)
    findings: list[LLMCandidateFinding] = Field(max_length=30)
    overall_summary: str = Field(min_length=20, max_length=1500)
    overall_limitations: list[str]


class ReviewCreateRequest(StrictModel):
    """Prototype body: explicit empty object; no client owner/provider/corpus selection."""


class ReviewAccepted(StrictModel):
    review_id: UUID
    contract_id: UUID
    status: ReviewStatusEnum
    status_url: str


class ReviewPage(StrictModel):
    items: list[VersionedContractReviewResponse]
    limit: int
    offset: int
    has_more: bool


class DeletionAccepted(StrictModel):
    deletion_request_id: UUID
    status_url: str


class DeletionResponse(StrictModel):
    deletion_request_id: UUID
    status: Literal["accepted", "processing", "completed", "failed", "retention_exception"]
    accepted_at: AwareDatetime
    completed_at: AwareDatetime | None
    error_code: Literal["DELETION_FAILED"] | None
