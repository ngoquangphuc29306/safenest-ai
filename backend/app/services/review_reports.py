"""Candidate validation and conservative exact quote verification; no fuzzy certainty."""

import unicodedata
from collections.abc import Callable

from pydantic import ValidationError

from app.integrations.ai.adapter import AIAdapter, AnalysisContext, PipelineOutput
from app.schemas.reviews import (
    ContractQuote,
    ContractReviewReport,
    Finding,
    LegalReference,
    LLMCandidateReport,
    OverallAssessment,
)

DISCLAIMER = "Thông tin chỉ mang tính chất tham khảo, không phải tư vấn pháp lý chính thức."


class InvalidCandidate(Exception):
    """Safe classification; never carries Pydantic input values or provider output."""


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _token_character(character: str) -> bool:
    return character == "_" or unicodedata.category(character)[0] in {"L", "M", "N"}


def _token_boundary(source: str, offset: int) -> bool:
    if offset in (0, len(source)):
        return True
    left, right = source[offset - 1], source[offset]
    if _token_character(left) and _token_character(right):
        return False
    # Treat joined amounts, dates and names conservatively as one token. A plain
    # word boundary would still accept 000.000 inside 31.000.000, or Văn in Nguyễn-Văn.
    joiners = ".,:/-'’"
    if (
        left in joiners and offset > 1
        and _token_character(source[offset - 2]) and _token_character(right)
    ) or (
        right in joiners and offset + 1 < len(source)
        and _token_character(left) and _token_character(source[offset + 1])
    ):
        return False
    # Do not remove a numeric sign from the source, even at the start of a page.
    return not (left in "+-−" and right.isdecimal())


def _exact_token_match(quote: str, source: str) -> bool:
    start = source.find(quote)
    while start != -1:
        if _token_boundary(source, start) and _token_boundary(source, start + len(quote)):
            return True
        # A partial first occurrence must not hide a later complete occurrence.
        start = source.find(quote, start + 1)
    return False


def verify_quote(
    text: str | None, page: int | None, pages: dict[int, str], uncertain_pages: tuple[int, ...] = ()
) -> ContractQuote:
    quote = normalized(text) if text else ""
    if quote:
        candidates = pages.items() if page is None else [(page, pages.get(page, ""))]
        for number, source in candidates:
            if number in uncertain_pages:
                continue
            if _exact_token_match(quote, normalized(source)):
                return ContractQuote(text=text, page=number, quote_status="verified")
    # Failure to locate a quote never proves a clause is absent. Preserve uncertainty.
    return ContractQuote(text=text, page=page, quote_status="uncertain")


def build_report(
    output: PipelineOutput,
    corpus_version: str,
    resolve_references: Callable[[list[str], str], list[LegalReference]],
) -> ContractReviewReport:
    candidate = LLMCandidateReport.model_validate(output.candidate)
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
            # Only a malformed LLM candidate is eligible for schema regeneration.
            LLMCandidateReport.model_validate(output.candidate)
        except ValidationError:
            # Do not stringify/log the exception: it contains the rejected private input.
            continue
        try:
            report = build_report(output, context.corpus_version, resolve_references)
        except ValidationError:
            # A valid candidate cannot repair trusted evidence/resolver metadata. Treat this
            # as a pipeline fault, never blame the LLM or spend a regeneration attempt.
            raise ValueError("Invalid trusted pipeline metadata") from None
        return report, "needs_attention" if report.input_quality == "degraded" else "completed"
    raise InvalidCandidate("SCHEMA_VALIDATION_FAILED")
