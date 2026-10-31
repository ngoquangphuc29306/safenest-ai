"""Candidate validation and conservative exact quote verification; no fuzzy certainty."""

from collections.abc import Callable

from pydantic import ValidationError

from app.integrations.ai.adapter import AIAdapter, AnalysisContext, PipelineOutput
from app.schemas.reviews import (
    ContractReviewReport,
    Finding,
    LegalReference,
    LLMCandidateReport,
    OverallAssessment,
)
from app.services.review_policy import CandidatePolicyViolation, validate_candidate_policy
from app.services.review_quotes import verify_quote

DISCLAIMER = "Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức."


class InvalidCandidate(Exception):
    """Safe classification; never carries Pydantic input values or provider output."""


def _validated_candidate(data: dict) -> LLMCandidateReport:
    candidate = LLMCandidateReport.model_validate(data)
    try:
        validate_candidate_policy(candidate)
    except CandidatePolicyViolation:
        raise InvalidCandidate("SCHEMA_VALIDATION_FAILED") from None
    return candidate


def build_report(
    output: PipelineOutput,
    corpus_version: str,
    resolve_references: Callable[[list[str], str], list[LegalReference]],
) -> ContractReviewReport:
    candidate = _validated_candidate(output.candidate)
    return _assemble_report(output, candidate, corpus_version, resolve_references)


def _assemble_report(
    output: PipelineOutput,
    candidate: LLMCandidateReport,
    corpus_version: str,
    resolve_references: Callable[[list[str], str], list[LegalReference]],
) -> ContractReviewReport:
    evidence = output.evidence
    if evidence.input_quality == "unreadable":
        raise InvalidCandidate("Unreadable input must be handled without a report")
    findings = []
    for index, item in enumerate(candidate.findings, 1):
        references = (
            resolve_references(item.cited_law_keywords, corpus_version)
            if item.cited_law_keywords
            else []
        )
        # Resolver is trusted backend retrieval, never candidate-supplied metadata.
        findings.append(
            Finding(
                finding_id=f"finding-{index}",
                category=item.category,
                severity=item.severity,
                title=item.title,
                explanation=item.explanation,
                contract_quote=verify_quote(
                    item.quote_candidate_text,
                    item.quote_candidate_page,
                    evidence.pages,
                    evidence.uncertain_pages,
                ),
                legal_references=references,
                recommended_questions=item.recommended_questions,
                recommended_actions=item.recommended_actions,
                limitations=item.limitations,
            )
        )
    limitations = list(candidate.overall_limitations)
    if any(
        item.cited_law_keywords and not finding.legal_references
        for item, finding in zip(candidate.findings, findings, strict=True)
    ):
        limitations.append("Chưa xác minh được căn cứ pháp luật tương ứng trong corpus đã chọn.")
    risk = evidence.assessed_risk if evidence.evidence_sufficient else "undetermined"
    return ContractReviewReport(
        schema_version="1.0",
        corpus_version=corpus_version,
        input_quality=evidence.input_quality,
        document_summary=candidate.document_summary,
        findings=findings,
        overall_assessment=OverallAssessment(
            summary=candidate.overall_summary, overall_risk_level=risk, limitations=limitations
        ),
        disclaimer=DISCLAIMER,
    )


def generate_validated_report(
    adapter: AIAdapter,
    context: AnalysisContext,
    resolve_references: Callable[[list[str], str], list[LegalReference]],
) -> tuple[ContractReviewReport | None, str]:
    """One initial candidate plus at most one regeneration; never truncate findings."""
    for attempt in range(2):
        output = adapter.analyze(context, regeneration=attempt == 1)
        if output.evidence.input_quality == "unreadable":
            return None, "needs_attention"
        try:
            # Structural and policy failures share ONE candidate regeneration budget.
            candidate = _validated_candidate(output.candidate)
        except (ValidationError, InvalidCandidate):
            # Do not stringify/log the exception: it contains the rejected private input.
            continue
        try:
            report = _assemble_report(output, candidate, context.corpus_version, resolve_references)
        except (ValidationError, InvalidCandidate, CandidatePolicyViolation):
            # A valid candidate cannot repair trusted evidence/resolver metadata. Treat this
            # as a pipeline fault, never blame the LLM or spend a regeneration attempt.
            raise ValueError("Invalid trusted pipeline metadata") from None
        return report, "needs_attention" if report.input_quality == "degraded" else "completed"
    raise InvalidCandidate("SCHEMA_VALIDATION_FAILED")
