"""Private OCR-to-retrieval DTOs; no legal conclusion or HTTP citation."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.extractions import UncertaintySpan
from app.schemas.legal_retrieval import (
    ContextExpandedCandidate,
    RetrievedCandidate,
    ValidatedEvidence,
)


class ClauseSourceSegment(BaseModel):
    """One exact, independently addressable source span for a contract clause."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    page_number: int = Field(ge=1)
    block_index: int = Field(ge=0)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    source_text: str = Field(min_length=1, max_length=20_000)
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    image_reference: str | None = Field(default=None, min_length=1, max_length=500)
    uncertainty_spans: list[UncertaintySpan] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_offsets(self) -> ClauseSourceSegment:
        if self.end_offset - self.start_offset != len(self.source_text):
            raise ValueError("segment source offsets do not match text length")
        if any(span.start_offset >= span.end_offset or span.end_offset > len(self.source_text)
               for span in self.uncertainty_spans):
            raise ValueError("segment uncertainty span is outside source text")
        return self


class ContractClause(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    clause_id: str
    contract_id: UUID
    source_text: str = Field(min_length=1, max_length=20_000)
    page_number: int = Field(ge=1)
    block_index: int = Field(ge=0)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    clause_type: str
    legal_issues: list[str]
    review_flags: list[str]
    segmentation_method: Literal["paragraph", "article_heading", "unresolved"] = "paragraph"
    # Offsets are relative to source_text; add start_offset to recover the block position.
    uncertainty_spans: list[UncertaintySpan] = Field(default_factory=list)
    source_segments: list[ClauseSourceSegment] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def supply_legacy_single_segment(cls, values):
        if isinstance(values, dict) and not values.get("source_segments"):
            values = dict(values)
            values["source_segments"] = [{
                "page_number": values["page_number"], "block_index": values["block_index"],
                "start_offset": values["start_offset"], "end_offset": values["end_offset"],
                "source_text": values["source_text"],
                "uncertainty_spans": values.get("uncertainty_spans", []),
            }]
        return values

    @model_validator(mode="after")
    def validate_source_offsets(self) -> ContractClause:
        if not self.source_segments:
            raise ValueError("clause requires source segments")
        if self.source_text != "\n".join(segment.source_text for segment in self.source_segments):
            raise ValueError("assembled clause text does not match source segments")
        first = self.source_segments[0]
        if (self.page_number, self.block_index, self.start_offset, self.end_offset) != (
            first.page_number, first.block_index, first.start_offset, first.end_offset,
        ):
            raise ValueError("legacy source location must match first source segment")
        if any(span.start_offset >= span.end_offset or span.end_offset > len(self.source_text)
               for span in self.uncertainty_spans):
            raise ValueError("clause uncertainty span is outside source text")
        expected_spans = []
        base = 0
        for index, segment in enumerate(self.source_segments):
            expected_spans.extend(UncertaintySpan(
                start_offset=base + span.start_offset, end_offset=base + span.end_offset,
                kind=span.kind,
            ) for span in segment.uncertainty_spans)
            base += len(segment.source_text) + (1 if index + 1 < len(self.source_segments) else 0)
        if [(s.start_offset, s.end_offset, s.kind) for s in self.uncertainty_spans] != [
            (s.start_offset, s.end_offset, s.kind) for s in expected_spans
        ]:
            raise ValueError("clause uncertainty spans do not match source segments")
        return self

    @property
    def query_generation_blockers(self) -> list[str]:
        blockers = set(self.review_flags) & {
            "OCR_UNCERTAIN_SPAN", "OCR_UNCERTAINTY_UNLOCATED",
            "CLAUSE_BOUNDARY_UNCERTAIN", "CLAUSE_CONTINUATION_UNRESOLVED",
            "CLAUSE_NUMBER_SEQUENCE_REVIEW", "PAGE_COVERAGE_INCOMPLETE",
        }
        if self.uncertainty_spans:
            blockers.add("OCR_UNCERTAIN_SPAN")
        if self.segmentation_method == "unresolved":
            blockers.add("CLAUSE_BOUNDARY_UNCERTAIN")
        return sorted(blockers)


class LegalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str = Field(min_length=8, max_length=500)


class LegalIssueSourceSpan(BaseModel):
    """Exact, hash-bound substring supporting one extracted issue or attribute."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    page_number: int = Field(ge=1)
    block_index: int = Field(ge=0)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    source_text: str = Field(min_length=1, max_length=20_000)
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    segment_index: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_span_length(self) -> LegalIssueSourceSpan:
        if self.end_offset - self.start_offset != len(self.source_text):
            raise ValueError("issue source span offsets do not match text length")
        return self


class LegalIssueAttribute(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    value: str = Field(min_length=1, max_length=500)
    source_spans: list[LegalIssueSourceSpan] = Field(min_length=1, max_length=8)


class LegalIssueEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    issue_id: str = Field(min_length=16, max_length=64)
    contract_id: UUID
    ocr_run_id: UUID | None = None
    clause_id: str
    issue_code: str = Field(min_length=2, max_length=64)
    source_spans: list[LegalIssueSourceSpan] = Field(min_length=1, max_length=16)
    actors: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    actions: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    modalities: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    conditions: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    exceptions: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    amounts: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    time_periods: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    consequences: list[LegalIssueAttribute] = Field(default_factory=list, max_length=8)
    status: Literal["ready", "uncertain", "insufficient_context"]
    review_flags: list[str] = Field(default_factory=list)


class PlannedLegalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    query_id: str = Field(min_length=16, max_length=64)
    clause_id: str
    text: str = Field(min_length=8, max_length=500)
    covers_issue_ids: list[str] = Field(min_length=1, max_length=8)
    source_spans: list[LegalIssueSourceSpan] = Field(min_length=1, max_length=16)
    preserved_qualifiers: list[str] = Field(default_factory=list, max_length=16)
    validation_flags: list[str] = Field(default_factory=list)
    # Self-Correction RAG lineage. Root queries point to themselves; rewrites
    # retain the issue and source bindings of the original plan.
    root_query_id: str | None = Field(default=None, min_length=16, max_length=64)
    parent_query_id: str | None = Field(default=None, min_length=16, max_length=64)
    rewrite_depth: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def validate_root_lineage(self) -> PlannedLegalQuery:
        if self.rewrite_depth == 0:
            if self.parent_query_id is not None:
                raise ValueError("root query cannot have a parent")
            if self.root_query_id is None:
                object.__setattr__(self, "root_query_id", self.query_id)
        elif self.root_query_id is None or self.parent_query_id is None:
            raise ValueError("rewritten query requires root and parent identities")
        return self


class LegalQueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract_id: UUID
    ocr_run_id: UUID | None = None
    clause_id: str
    source_identity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    planner_version: str = "legal-query-planner-v1"
    status: Literal["ready", "partial", "blocked"]
    issues: list[LegalIssueEvidence] = Field(default_factory=list, max_length=32)
    planned_queries: list[PlannedLegalQuery] = Field(default_factory=list, max_length=12)
    uncovered_issue_ids: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_query_bindings(self) -> LegalQueryPlan:
        issue_map = {issue.issue_id: issue for issue in self.issues}
        if any(issue.contract_id != self.contract_id or issue.clause_id != self.clause_id
               or issue.ocr_run_id != self.ocr_run_id for issue in self.issues):
            raise ValueError("query plan issue identity mismatch")
        for query in self.planned_queries:
            if query.clause_id != self.clause_id or any(
                issue_id not in issue_map for issue_id in query.covers_issue_ids
            ):
                raise ValueError("planned query is not bound to a plan issue")
            allowed_spans = {
                (span.page_number, span.block_index, span.start_offset, span.end_offset,
                 span.source_sha256, span.source_text)
                for issue_id in query.covers_issue_ids for span in issue_map[issue_id].source_spans
            }
            if not query.source_spans or any((
                span.page_number, span.block_index, span.start_offset, span.end_offset,
                span.source_sha256, span.source_text,
            ) not in allowed_spans for span in query.source_spans):
                raise ValueError("planned query source span is not supported by covered issues")
        if not set(self.uncovered_issue_ids) <= set(issue_map):
            raise ValueError("uncovered issue is outside the plan")
        covered_issue_ids = {
            issue_id for query in self.planned_queries for issue_id in query.covers_issue_ids
        }
        if covered_issue_ids | set(self.uncovered_issue_ids) != set(issue_map):
            raise ValueError("query plan must account for every extracted issue")
        if self.status == "ready" and (self.uncovered_issue_ids or covered_issue_ids != set(issue_map)):
            raise ValueError("ready query plan must cover every issue")
        if self.status == "blocked" and self.planned_queries:
            raise ValueError("blocked query plan cannot contain retrievable queries")
        return self


class QueryRewriteProposal(BaseModel):
    """Untrusted rewrite proposal; it cannot authorize retrieval or evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    query_id: str = Field(min_length=16, max_length=64)
    root_query_id: str = Field(min_length=16, max_length=64)
    parent_query_id: str = Field(min_length=16, max_length=64)
    contract_id: UUID
    ocr_run_id: UUID | None = None
    clause_id: str
    issue_ids: list[str] = Field(min_length=1, max_length=8)
    source_spans: list[LegalIssueSourceSpan] = Field(min_length=1, max_length=16)
    source_identity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    text: str = Field(min_length=8, max_length=500)
    rewrite_depth: int = Field(ge=1, le=3)


class SelfCorrectionBudget(BaseModel):
    """Future workflow limits; no loop or provider calls are implemented here."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    max_rewrites_per_root: int = Field(default=2, ge=0, le=3)
    max_rewrites_per_contract: int = Field(default=6, ge=0, le=12)
    max_input_tokens_per_rewrite: int = Field(default=1024, ge=1, le=4096)
    max_output_tokens_per_rewrite: int = Field(default=256, ge=1, le=1024)
    minimum_similarity: float = Field(default=0.25, ge=0, le=1)
    maximum_similarity: float = Field(default=0.95, ge=0, le=1)

    @model_validator(mode="after")
    def valid_similarity_bounds(self) -> SelfCorrectionBudget:
        if self.minimum_similarity >= self.maximum_similarity:
            raise ValueError("similarity bounds must define a non-empty interval")
        return self


class SelfCorrectionTraceEvent(BaseModel):
    """Payload-free workflow trace suitable for operational logs."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    stage: Literal["retrieve", "grade_documents", "rewrite_query", "evidence_validation", "generate", "gen_check"]
    outcome: Literal["accepted", "rejected", "abstain", "retry"]
    query_id: str | None = Field(default=None, min_length=16, max_length=64)
    root_query_id: str | None = Field(default=None, min_length=16, max_length=64)
    clause_id: str | None = Field(default=None, max_length=128)
    issue_ids: list[str] = Field(default_factory=list, max_length=8)
    reason_code: str | None = Field(default=None, max_length=64)
    attempt: int = Field(default=0, ge=0, le=3)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class SelfCorrectionGenerationGate(BaseModel):
    """Pre-generation gate: validated evidence must exist before a draft is generated."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    validated_evidence_count: int = Field(ge=0)

    @property
    def may_generate(self) -> bool:
        return self.validated_evidence_count > 0


class SelfCorrectionGenCheckResult(BaseModel):
    """Post-generation checks; failure means abstain and never publish the draft."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    groundedness_check_passed: bool
    citation_check_passed: bool

    @property
    def may_publish(self) -> bool:
        return self.groundedness_check_passed and self.citation_check_passed


class LegalQueryGeneration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    clause_id: str
    status: Literal["ready", "partial", "insufficient_context", "uncertain"]
    legal_issues: list[str] = Field(default_factory=list, max_length=8)
    queries: list[LegalQuery] = Field(default_factory=list, max_length=3)
    review_flags: list[str] = Field(default_factory=list)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    request_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_status(self) -> LegalQueryGeneration:
        if self.status in {"ready", "partial"} and (not self.legal_issues or not self.queries):
            raise ValueError("retrievable generation requires issues and queries")
        if self.status == "partial" and not self.review_flags:
            raise ValueError("partial generation requires explicit review flags")
        if self.status in {"uncertain", "insufficient_context"} and self.queries:
            raise ValueError("uncertain generation cannot issue queries")
        return self


class QueryRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    query: LegalQuery
    planned_query: PlannedLegalQuery | None = None
    retrieved_candidates: list[RetrievedCandidate] = Field(default_factory=list)
    context_expanded_candidates: list[ContextExpandedCandidate] = Field(default_factory=list)
    validated_evidence: list[ValidatedEvidence] = Field(default_factory=list)


class ClauseRetrievalResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    clause: ContractClause
    generation: LegalQueryGeneration
    query_runs: list[QueryRetrievalResult] = Field(default_factory=list)
    query_plan: LegalQueryPlan | None = None
