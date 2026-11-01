"""Private MVP review output; not an HTTP or citation-approval contract."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.contract_legal_queries import ClauseSourceSegment, LegalIssueSourceSpan
from app.schemas.legal_chunker import SourceSpan

LEGAL_STATUS_UNVERIFIED = "Chưa xác minh hiệu lực pháp lý"
REFERENCE_STATUS_UNVERIFIED = "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
AI_REVIEW_DISCLAIMER = (
    "Kết quả được tạo bởi AI và chỉ mang tính tham khảo. Người dùng cần kiểm tra tình trạng "
    "hiệu lực, phạm vi áp dụng của văn bản pháp luật và tham khảo người có chuyên môn khi cần "
    "trước khi đưa ra quyết định."
)


class MvpQueryLineage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    root_query_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    parent_query_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    rewrite_depth: int = Field(ge=0, le=1)
    contract_id: UUID
    ocr_run_id: UUID
    clause_id: str
    source_identity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_segments: list[ClauseSourceSegment] = Field(min_length=1, max_length=500)
    issue_binding: Literal["clause_level_only", "source_topic_matched"] = "clause_level_only"
    bound_issue_codes: list[str] = Field(default_factory=list, max_length=8)


class MvpRetrievalAttempt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query_text: str = Field(min_length=8, max_length=500)
    lineage: MvpQueryLineage
    relevance_grade: Literal["relevant", "irrelevant", "insufficient"]
    retrieved_candidate_count: int = Field(ge=0)
    expanded_candidate_count: int = Field(ge=0)
    validated_evidence_count: int = Field(ge=0)
    source_checked_context_count: int = Field(default=0, ge=0)
    context_block_reason_counts: dict[str, int] = Field(default_factory=dict)
    outcome: Literal["accepted_reference", "retry", "abstain", "budget_blocked", "source_blocked"]


class MvpLegalReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str
    source_span: SourceSpan
    excerpt: str = Field(min_length=1, max_length=20_000)
    legal_status: Literal["Chưa xác minh hiệu lực pháp lý"] = LEGAL_STATUS_UNVERIFIED


class MvpReferenceContext(BaseModel):
    """Source-checked corpus passage for reference, without citation permission."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    namespace_id: str
    chunk_id: str
    document_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str
    source_span: SourceSpan
    excerpt: str = Field(min_length=1, max_length=20_000)
    legal_status: Literal["Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."] = (
        REFERENCE_STATUS_UNVERIFIED
    )


class MvpPotentialRisk(BaseModel):
    """A question for the tenant grounded only in the contract source."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    issue_code: str
    description: str
    reason: str
    source_spans: list[LegalIssueSourceSpan] = Field(min_length=1, max_length=8)
    basis: Literal["contract_text"] = "contract_text"


class MvpLegalObservation(BaseModel):
    """Source-bound paraphrase for human review, not a legal-validity finding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_index: int = Field(ge=0, le=23)
    exact_quote: str = Field(min_length=8, max_length=500)
    observation: str = Field(min_length=8, max_length=350)
    basis: Literal["validated_reference", "source_checked_reference"] = "validated_reference"
    document_id: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str = Field(min_length=1)
    legal_status: Literal[
        "Chưa xác minh hiệu lực pháp lý", "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
    ] = LEGAL_STATUS_UNVERIFIED


class MvpContractRiskItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    clause_id: str
    source_text: str = Field(min_length=1)
    source_segments: list[ClauseSourceSegment] = Field(min_length=1, max_length=500)
    source_identity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    ai_issue_suggestions: list[str] = Field(default_factory=list, max_length=8)
    source_matched_issue_suggestions: list[str] = Field(default_factory=list, max_length=8)
    issue_explanation: str
    potential_risks: list[MvpPotentialRisk] = Field(default_factory=list, max_length=8)
    unclear_points: list[str] = Field(default_factory=list, max_length=4)
    legal_observations: list[MvpLegalObservation] = Field(default_factory=list, max_length=2)
    reasoning_status: Literal[
        "gemini_source_checked", "gemini_partial_source_checked",
        "deterministic_fallback", "deterministic_only",
    ]
    reasoning_error_code: str | None = None
    reasoning_input_tokens: int | None = Field(default=None, ge=0)
    reasoning_output_tokens: int | None = Field(default=None, ge=0)
    reasoning_request_count: int = Field(default=0, ge=0, le=2)
    legal_context_explanation: str
    legal_context_status: Literal[
        "validated_reference_available", "source_checked_reference_available",
        "no_validated_reference",
    ]
    attention_level: Literal["clarify_before_signing", "human_review_needed"]
    attention_basis: str
    student_questions: list[str] = Field(default_factory=list, max_length=8)
    query_attempts: list[MvpRetrievalAttempt] = Field(default_factory=list, max_length=6)
    retrieved_candidate_count: int = Field(default=0, ge=0)
    legal_references: list[MvpLegalReference] = Field(default_factory=list, max_length=24)
    reference_contexts: list[MvpReferenceContext] = Field(default_factory=list, max_length=24)
    retrieval_status: Literal[
        "references_found", "candidates_not_validated", "insufficient_information", "blocked",
    ]
    review_flags: list[str] = Field(default_factory=list)


class MvpContractRiskReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_id: UUID
    ocr_run_id: UUID
    status: Literal["ready_for_human_review", "needs_review", "insufficient_information"]
    legal_status: Literal["Chưa xác minh hiệu lực pháp lý"] = LEGAL_STATUS_UNVERIFIED
    attention_legend: str = (
        "Mức lưu ý chỉ biểu thị nội dung nên được hỏi lại trước khi ký; đây không phải đánh giá "
        "mức độ trái pháp luật hay kết luận pháp lý."
    )
    disclaimer: Literal[
        "Kết quả được tạo bởi AI và chỉ mang tính tham khảo. Người dùng cần kiểm tra tình trạng "
        "hiệu lực, phạm vi áp dụng của văn bản pháp luật và tham khảo người có chuyên môn khi cần "
        "trước khi đưa ra quyết định."
    ] = AI_REVIEW_DISCLAIMER
    items: list[MvpContractRiskItem] = Field(default_factory=list, max_length=20)
    review_flags: list[str] = Field(default_factory=list)
