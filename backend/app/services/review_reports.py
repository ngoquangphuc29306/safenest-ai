"""Candidate validation and conservative exact quote verification; no fuzzy certainty."""

from collections.abc import Callable

from pydantic import ValidationError

from app.integrations.ai.adapter import AIAdapter, AnalysisContext, PipelineOutput
from app.integrations.ai.provenance import ComponentMetadata, generation, operation, report_digest
from app.schemas.legal_resolution import ResolutionResult
from app.schemas.reviews import (
    ContractReviewReport,
    ContractReviewReportV1_1,
    Finding,
    LegalReference,
    LLMCandidateReport,
    OverallAssessment,
)
from app.services import coverage_text
from app.services.coverage_validation import CoverageInvalid, finalize_coverage
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.services.reference_passages import attach_reference_passages
from app.services.review_policy import CandidatePolicyViolation, validate_candidate_policy
from app.services.review_quotes import verify_quote

ReferenceResolver = Callable[[list[str], str], list[LegalReference] | ResolutionResult]

DISCLAIMER = "Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức."


class InvalidCandidate(Exception):
    """Safe classification; never carries Pydantic input values or provider output."""


def _validated_candidate(data: dict, source_pages: dict[int, str] | None = None) -> LLMCandidateReport:
    candidate = LLMCandidateReport.model_validate(data)
    try:
        validate_candidate_policy(candidate, source_pages=source_pages)
    except CandidatePolicyViolation:
        raise InvalidCandidate("SCHEMA_VALIDATION_FAILED") from None
    return candidate


REPORT_SCHEMA_VERSIONS = ("1.0", "1.1")


def _with_coverage(report: ContractReviewReport, output: PipelineOutput, schema_version: str) -> ContractReviewReport:
    """v1.0: the report as before, and no draft may be present. v1.1: validate the child's draft against the trusted
    evidence pages and the backend-assigned findings, then return the report with its Coverage Ledger."""
    draft = output.coverage_draft
    if schema_version == "1.0":
        if draft is not None:
            raise ValueError("Invalid trusted pipeline metadata")
        return report
    if draft is None:
        raise ValueError("Invalid trusted pipeline metadata")
    ledger = finalize_coverage(
        draft, finding_ids=[finding.finding_id for finding in report.findings], pages=output.evidence.pages,
        uncertain_pages=output.evidence.uncertain_pages, finding_quotes=[finding.contract_quote for finding in report.findings],
        input_quality=report.input_quality)
    data = report.model_dump(mode="json")
    summary = ledger.summary
    # Fixed, reviewed sentences (U1): screening coverage, explicitly not legal verification. Codes stay in the ledger.
    explanation = [coverage_text.TEXT_COVERAGE_SCOPE, coverage_text.TEXT_COVERAGE_SUMMARY.format(
        total=len(ledger.items), risk_accepted=summary.risk_accepted, risk_rejected=summary.risk_rejected,
        no_risk_selected=summary.no_risk_selected, not_screened=summary.not_screened)]
    if ledger.extraction.preamble.classification in ("substantive", "unclassified"):
        explanation.append(coverage_text.TEXT_PREAMBLE[ledger.extraction.preamble.classification])
    limitations = data["overall_assessment"]["limitations"]
    data["overall_assessment"]["limitations"] = list(dict.fromkeys([*limitations, *explanation]))
    # Reference passages: re-verified by the parent already; here they are tied to the validated ledger. They are never legal references.
    references = attach_reference_passages(data, ledger.items, output.reference_passages)
    return ContractReviewReportV1_1.model_validate(
        {**data, "schema_version": "1.1", "coverage": ledger.model_dump(mode="json"), "reference_passages": references})

def build_report(
    output: PipelineOutput,
    corpus_version: str,
    resolve_references: ReferenceResolver,
) -> ContractReviewReport:
    candidate = _validated_candidate(output.candidate, output.evidence.pages)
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
    *, candidate_attempts: int = 2,
) -> tuple[ContractReviewReport | None, str]:
    """One initial candidate plus at most one regeneration (``candidate_attempts=1``: no regeneration); never
    truncate findings."""
    report, status, _, _ = _generate_validated_report(
        adapter, context, resolve_references, candidate_attempts=candidate_attempts)
    return report, status


def _generate_validated_report(
    adapter: AIAdapter, context: AnalysisContext, resolve_references: ReferenceResolver,
    *, assemble=_assemble_report, candidate_attempts: int = 2,
):
    """Shared candidate budget; the opt-in bridge may replace trusted assembly only."""
    if type(candidate_attempts) is not int or candidate_attempts not in (1, 2):
        raise ValueError("candidate_attempts must be 1 or 2")
    if context.schema_version not in REPORT_SCHEMA_VERSIONS:
        raise ValueError("Unsupported report schema version")  # refused before any (paid) analysis
    for attempt in range(candidate_attempts):
        with generation(attempt):
            output = adapter.analyze(context, regeneration=attempt == 1)
        if output.evidence.input_quality == "unreadable":
            if output.coverage_draft is not None:
                raise ValueError("Invalid trusted pipeline metadata")
            return None, "needs_attention", attempt, None
        with generation(attempt), operation(ComponentMetadata(
            stage="backend_validation", provider="backend", pipeline_version="review-validation-ledger-v1",
            corpus_version=context.corpus_version,
        )) as receipt:
            try:
                # Structural and policy failures share ONE candidate regeneration budget.
                candidate = _validated_candidate(output.candidate, output.evidence.pages)
            except (ValidationError, InvalidCandidate):
                receipt.outcome = "rejected"
                continue
            try:
                report = assemble(output, candidate, context.corpus_version, resolve_references)
                # Before the digest: the ledger is part of the validated, persisted artifact.
                report = _with_coverage(report, output, context.schema_version)
            except (ValidationError, InvalidCandidate, CandidatePolicyViolation, CoverageInvalid):
                raise ValueError("Invalid trusted pipeline metadata") from None
            receipt.artifact_digest = report_digest(report.model_dump(mode="json"))
        status = "needs_attention" if report.input_quality == "degraded" else "completed"
        return report, status, attempt, receipt
    raise InvalidCandidate("SCHEMA_VALIDATION_FAILED")
