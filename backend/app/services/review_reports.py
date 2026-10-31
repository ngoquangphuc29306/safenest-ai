"""Candidate validation and conservative exact quote verification; no fuzzy certainty."""

from collections.abc import Callable

from pydantic import ValidationError

from app.integrations.ai.adapter import AIAdapter, AnalysisContext, PipelineOutput
from app.integrations.ai.provenance import ComponentMetadata, generation, operation, report_digest
from app.schemas.legal_resolution import ResolutionResult
from app.schemas.reviews import (
    ContractReviewReport,
    Finding,
    LegalReference,
    LLMCandidateReport,
    OverallAssessment,
)
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.services.review_policy import CandidatePolicyViolation, validate_candidate_policy
from app.services.review_quotes import verify_quote

ReferenceResolver = Callable[[list[str], str], list[LegalReference] | ResolutionResult]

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
    resolve_references: ReferenceResolver,
) -> ContractReviewReport:
    candidate = _validated_candidate(output.candidate)
    return _assemble_report(output, candidate, corpus_version, resolve_references)


def _assemble_report(
    output: PipelineOutput,
    candidate: LLMCandidateReport,
    corpus_version: str,
    resolve_references: ReferenceResolver,
) -> ContractReviewReport:
    evidence = output.evidence
    if evidence.input_quality == "unreadable":
        raise InvalidCandidate("Unreadable input must be handled without a report")
    findings = []
    for index, item in enumerate(candidate.findings, 1):
        references = []
        finding_limitations = list(item.limitations)
        if item.cited_law_keywords:
            with operation(ComponentMetadata(
                stage="retrieval", provider="backend", pipeline_version="resolver-dispatch-v1",
                corpus_version=corpus_version,
            )) as receipt:
                resolved = resolve_references(item.cited_law_keywords, corpus_version)
                if isinstance(resolved, ResolutionResult):
                    references = list(resolved.references)
                    finding_limitations.extend(resolved.limitations)
                else:
                    references = resolved
                if not references:
                    receipt.outcome = "not_configured" if getattr(resolve_references, "__name__", "") == "_no_references" else "succeeded"
        # With no search hints there is still no verified legal basis. The model
        # cannot suppress a backend limitation simply by leaving hints empty.
        if not references:
            finding_limitations.append(UNVERIFIED_BASIS)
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
                limitations=list(dict.fromkeys(finding_limitations)),
            )
        )
    limitations = list(candidate.overall_limitations)
    if any(not finding.legal_references for finding in findings):
        limitations = list(dict.fromkeys((*limitations, UNVERIFIED_BASIS)))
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
    resolve_references: ReferenceResolver,
) -> tuple[ContractReviewReport | None, str]:
    """One initial candidate plus at most one regeneration; never truncate findings."""
    report, status, _, _ = _generate_validated_report(adapter, context, resolve_references)
    return report, status


def _generate_validated_report(
    adapter: AIAdapter, context: AnalysisContext, resolve_references: ReferenceResolver,
    *, assemble=_assemble_report,
):
    """Shared candidate budget; the opt-in bridge may replace trusted assembly only."""
    for attempt in range(2):
        with generation(attempt):
            output = adapter.analyze(context, regeneration=attempt == 1)
        if output.evidence.input_quality == "unreadable":
            return None, "needs_attention", attempt, None
        with generation(attempt), operation(ComponentMetadata(
            stage="backend_validation", provider="backend", pipeline_version="review-validation-ledger-v1",
            corpus_version=context.corpus_version,
        )) as receipt:
            try:
                # Structural and policy failures share ONE candidate regeneration budget.
                candidate = _validated_candidate(output.candidate)
            except (ValidationError, InvalidCandidate):
                receipt.outcome = "rejected"
                continue
            try:
                report = assemble(output, candidate, context.corpus_version, resolve_references)
            except (ValidationError, InvalidCandidate, CandidatePolicyViolation):
                raise ValueError("Invalid trusted pipeline metadata") from None
            receipt.artifact_digest = report_digest(report.model_dump(mode="json"))
        status = "needs_attention" if report.input_quality == "degraded" else "completed"
        return report, status, attempt, receipt
    raise InvalidCandidate("SCHEMA_VALIDATION_FAILED")
