"""Three-tier runtime contract, deterministic adapter and zero-trust quote boundaries."""

from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.adapter import (
    AnalysisContext,
    AnalysisEvidence,
    MockAIAdapter,
    PipelineOutput,
)
from app.schemas.reviews import (
    ContractQuote,
    ContractReviewReport,
    ContractReviewResponse,
    InputQualityEnum,
    LegalReference,
    LLMCandidateReport,
    OverallRiskLevelEnum,
)
from app.services.review_reports import (
    InvalidCandidate,
    build_report,
    generate_validated_report,
    verify_quote,
)


def candidate():
    return {
        "document_summary": "[DEMO] Hợp đồng giả lập dùng cho kiểm thử.",
        "findings": [],
        "overall_summary": "[DEMO] Chưa đủ bằng chứng để đánh giá pháp lý hợp đồng.",
        "overall_limitations": [],
    }


def finding():
    return {
        "category": "deposit",
        "severity": "high",
        "title": "[DEMO] Điều khoản",
        "quote_candidate_text": "Tiền cọc 3.000.000 đồng không bị mất.",
        "quote_candidate_page": 1,
        "explanation": "[DEMO] Cần đối chiếu và xác minh điều khoản trước khi quyết định.",
        "cited_law_keywords": [],
        "recommended_questions": [],
        "recommended_actions": [],
        "limitations": [],
    }


def evidence(*, quality="acceptable", sufficient=True, risk="medium", pages=None):
    return AnalysisEvidence(
        InputQualityEnum(quality),
        pages or {1: "Tiền cọc 3.000.000 đồng không bị mất."},
        sufficient,
        OverallRiskLevelEnum(risk),
    )


def report():
    return build_report(PipelineOutput(candidate(), evidence()), "demo-corpus-v1", lambda *_: [])


def envelope(status="completed", **changes):
    return {
        "review_id": str(uuid4()),
        "contract_id": str(uuid4()),
        "status": status,
        "error_code": None,
        "created_at": "2026-10-29T00:00:00Z",
        "started_at": "2026-10-29T00:00:01Z",
        "completed_at": "2026-10-29T00:00:02Z",
        "report": report().model_dump(mode="json"),
        **changes,
    }


@pytest.mark.parametrize(
    "status,error,payload",
    [
        ("queued", None, False),
        ("processing", None, False),
        ("completed", None, True),
        ("needs_attention", "DOCUMENT_UNREADABLE", False),
        ("failed", "SCHEMA_VALIDATION_FAILED", False),
        ("failed", "LLM_TIMEOUT", False),
        ("failed", "PIPELINE_ERROR", False),
        ("cancelled", "REVIEW_CANCELLED", False),
    ],
)
def test_valid_status_error_report_matrix(status, error, payload):
    data = envelope(status, error_code=error)
    if not payload:
        data["report"] = None
    assert ContractReviewResponse.model_validate(data).status == status


@pytest.mark.parametrize(
    "status,error,payload",
    [
        ("queued", None, True),
        ("processing", "PIPELINE_ERROR", False),
        ("completed", None, False),
        ("completed", "SCHEMA_VALIDATION_FAILED", True),
        ("failed", None, False),
        ("failed", "DOCUMENT_UNREADABLE", False),
        ("cancelled", None, False),
        ("needs_attention", None, False),
        ("needs_attention", "DOCUMENT_UNREADABLE", True),
    ],
)
def test_invalid_status_error_report_matrix(status, error, payload):
    data = envelope(status, error_code=error)
    if not payload:
        data["report"] = None
    with pytest.raises(ValidationError):
        ContractReviewResponse.model_validate(data)


def test_degraded_report_preserves_evidence_based_risk():
    result = build_report(
        PipelineOutput(candidate(), evidence(quality="degraded", risk="high")),
        "demo-corpus-v1",
        lambda *_: [],
    )
    assert result.overall_assessment.overall_risk_level == "high"
    ContractReviewResponse.model_validate(
        envelope("needs_attention", report=result.model_dump(mode="json"))
    )


def test_insufficient_evidence_never_defaults_low():
    result = build_report(
        PipelineOutput(candidate(), evidence(sufficient=False, risk="low")),
        "demo-corpus-v1",
        lambda *_: [],
    )
    assert result.overall_assessment.overall_risk_level == "undetermined"


@pytest.mark.parametrize(
    "text",
    [
        "Tiền cọc 30.000.000 đồng không bị mất.",
        "Tiền cọc 3.000.000 đồng bị mất.",
        "Tiền cọc 3.000.000 đồng chưa bị mất.",
        None,
    ],
)
def test_critical_quote_discrepancies_never_verified_or_unavailable(text):
    quote = verify_quote(text, 1, {1: "Tiền cọc 3.000.000 đồng không bị mất."})
    assert quote.quote_status == "uncertain"


def test_exact_quote_with_whitespace_normalization_only():
    quote = verify_quote(
        "Tiền cọc 3.000.000 đồng không bị mất.",
        None,
        {2: "Tiền  cọc\n3.000.000 đồng không bị mất."},
    )
    assert quote.quote_status == "verified"
    assert quote.page == 2


QUOTE_TOKEN_CASES = [
    pytest.param("31000000 đồng", "1000000 đồng", 2, "uncertain", id="longer-amount-prefix"),
    pytest.param("10000000 đồng", "1000000 đồng", 2, "uncertain", id="different-amount"),
    pytest.param("1000000 đồng", "1000000 đồng", 2, "verified", id="exact-amount"),
    pytest.param(
        "Tiền  cọc\n1000000\tđồng", "Tiền cọc 1000000 đồng", 2, "verified",
        id="whitespace-only",
    ),
    pytest.param("thuêphòng", "phòng", 2, "uncertain", id="inside-word-start"),
    pytest.param("phòngtrọ", "phòng", 2, "uncertain", id="inside-word-end"),
    pytest.param("1000000 đồng", "1000000 đồng", 1, "uncertain", id="wrong-page"),
    pytest.param("1000000 đồng", "1000000 đồng", None, "verified", id="page-unspecified"),
    pytest.param("31.000.000 đồng", "000.000 đồng", 2, "uncertain", id="grouped-amount"),
    pytest.param("31,000,000 đồng", "000,000 đồng", 2, "uncertain", id="comma-amount"),
    pytest.param("-1000000 đồng", "1000000 đồng", 2, "uncertain", id="negative-amount"),
    pytest.param("−1000000 đồng", "1000000 đồng", 2, "uncertain", id="unicode-minus"),
    pytest.param("31/10/2026", "1/10/2026", 2, "uncertain", id="partial-date"),
    pytest.param("Nguyễn-Văn", "Văn", 2, "uncertain", id="hyphenated-token"),
    pytest.param("A_phòng_B", "phòng", 2, "uncertain", id="underscore-token"),
    pytest.param("(1000000 đồng).", "1000000 đồng", 2, "verified", id="surrounding-punctuation"),
    pytest.param(
        "31000000 đồng; 1000000 đồng", "1000000 đồng", 2, "verified",
        id="later-complete-match",
    ),
    pytest.param("Tie\u0302\u0300n co\u0323c", "Tiền cọc", 2, "verified", id="unicode-nfc"),
]


@pytest.mark.parametrize("source,text,page,expected", QUOTE_TOKEN_CASES)
def test_quote_requires_complete_exact_tokens(source, text, page, expected):
    quote = verify_quote(text, page, {2: source})
    assert quote.quote_status == expected
    assert quote.text == text
    assert quote.page == (2 if expected == "verified" else page)


@pytest.mark.parametrize("source,text,page,expected", QUOTE_TOKEN_CASES)
def test_build_report_preserves_quote_token_boundary_checks(source, text, page, expected):
    item = {**finding(), "quote_candidate_text": text, "quote_candidate_page": page}
    output = PipelineOutput(
        {**candidate(), "findings": [item]}, evidence(pages={2: source})
    )
    result = build_report(output, "demo-corpus-v1", lambda *_: [])
    assert result.findings[0].contract_quote.quote_status == expected
    assert result.findings[0].contract_quote.text == text


@pytest.mark.parametrize(
    "status,text", [("unavailable", "fabricated text"), ("verified", ""), ("verified", None)]
)
def test_quote_cross_field_constraints(status, text):
    with pytest.raises(ValidationError):
        ContractQuote(text=text, page=None, quote_status=status)


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "1.0"),
        ("review_id", str(uuid4())),
        ("legal_references", []),
        ("overall_risk_level", "low"),
    ],
)
def test_candidate_cannot_assign_system_fields(field, value):
    with pytest.raises(ValidationError):
        LLMCandidateReport.model_validate({**candidate(), field: value})


@pytest.mark.parametrize(
    "field,value",
    [("quote_status", "verified"), ("finding_id", "forged"), ("legal_references", [])],
)
def test_candidate_finding_cannot_assign_authoritative_fields(field, value):
    data = candidate()
    data["findings"] = [{**finding(), field: value}]
    with pytest.raises(ValidationError):
        LLMCandidateReport.model_validate(data)


@pytest.mark.parametrize(
    "field,length",
    [
        ("document_summary", 9),
        ("document_summary", 1001),
        ("overall_summary", 19),
        ("overall_summary", 1501),
    ],
)
def test_candidate_report_bounds(field, length):
    with pytest.raises(ValidationError):
        LLMCandidateReport.model_validate({**candidate(), field: "x" * length})


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "x" * 4),
        ("title", "x" * 201),
        ("explanation", "x" * 19),
        ("explanation", "x" * 2001),
        ("quote_candidate_text", "x" * 1001),
        ("recommended_questions", ["x"] * 6),
        ("recommended_actions", ["x"] * 6),
        ("recommended_questions", ["x" * 301]),
        ("recommended_actions", ["x" * 301]),
    ],
)
def test_candidate_finding_bounds(field, value):
    with pytest.raises(ValidationError):
        LLMCandidateReport.model_validate(
            {**candidate(), "findings": [{**finding(), field: value}]}
        )


def test_candidate_exact_approved_boundaries():
    item = {
        **finding(),
        "title": "x" * 200,
        "explanation": "x" * 2000,
        "quote_candidate_text": "x" * 1000,
        "recommended_questions": ["x" * 300] * 5,
        "recommended_actions": ["x" * 300] * 5,
    }
    LLMCandidateReport.model_validate(
        {
            **candidate(),
            "document_summary": "x" * 1000,
            "overall_summary": "x" * 1500,
            "findings": [item] * 30,
        }
    )


def test_reference_corpus_must_match_and_no_arbitrary_extra():
    output = PipelineOutput(
        {**candidate(), "findings": [{**finding(), "cited_law_keywords": ["demo"]}]}, evidence()
    )
    ref = LegalReference(
        legal_document_id=uuid4(),
        document_number="DEMO",
        article_number="1",
        clause_number=None,
        source_url="https://example.invalid/legal",
        corpus_version="wrong",
    )
    with pytest.raises(ValidationError):
        build_report(output, "demo-corpus-v1", lambda *_: [ref])
    data = report().model_dump(mode="json")
    with pytest.raises(ValidationError):
        ContractReviewReport.model_validate({**data, "raw_ocr_text": "private"})


def test_missing_verified_sources_produce_limitation_not_fabrication():
    output = PipelineOutput(
        {**candidate(), "findings": [{**finding(), "cited_law_keywords": ["demo"]}]}, evidence()
    )
    result = build_report(output, "demo-corpus-v1", lambda *_: [])
    assert result.findings[0].legal_references == []
    assert result.overall_assessment.limitations


@pytest.mark.parametrize("timestamp", ["2026-10-29T00:00:01", "2026-10-28T00:00:00Z"])
def test_naive_or_reversed_timestamps_rejected(timestamp):
    with pytest.raises(ValidationError):
        ContractReviewResponse.model_validate(envelope(started_at=timestamp))


class SequenceAdapter:
    def __init__(self, candidates):
        self.candidates = candidates
        self.calls = []

    def analyze(self, context, *, regeneration=False):
        self.calls.append(regeneration)
        return PipelineOutput(
            deepcopy(self.candidates[min(len(self.calls) - 1, len(self.candidates) - 1)]),
            evidence(),
        )


def context():
    return AnalysisContext(
        uuid4(), uuid4(), "demo-corpus-v1", b"not-read-by-mock", "image/jpeg", 10
    )


def test_excess_findings_regenerated_once_never_truncated_or_persisted():
    invalid = {**candidate(), "findings": [finding()] * 31}
    adapter = SequenceAdapter([invalid])
    with pytest.raises(InvalidCandidate, match="SCHEMA_VALIDATION_FAILED"):
        generate_validated_report(adapter, context(), lambda *_: [])
    assert adapter.calls == [False, True]
    assert len(adapter.candidates[0]["findings"]) == 31


def test_valid_regeneration_is_accepted():
    adapter = SequenceAdapter([{**candidate(), "findings": [finding()] * 31}, candidate()])
    result, status = generate_validated_report(adapter, context(), lambda *_: [])
    assert status == "completed" and result is not None
    assert adapter.calls == [False, True]


def test_resolver_validation_error_is_not_retried_as_llm_schema_failure():
    adapter = SequenceAdapter([{**candidate(), "findings": [{**finding(), "cited_law_keywords": ["demo"]}]}])

    def broken_resolver(*_):
        return [LegalReference.model_validate({"private": "private-provider-data"})]

    with pytest.raises(ValueError, match="Invalid trusted pipeline metadata"):
        generate_validated_report(adapter, context(), broken_resolver)
    assert adapter.calls == [False]


def test_reference_from_wrong_corpus_is_pipeline_fault_not_regeneration():
    adapter = SequenceAdapter([{**candidate(), "findings": [{**finding(), "cited_law_keywords": ["demo"]}]}])
    ref = LegalReference(legal_document_id=uuid4(), document_number="DEMO", article_number="1",
                         clause_number=None, source_url="https://example.invalid/legal", corpus_version="wrong")
    with pytest.raises(ValueError, match="Invalid trusted pipeline metadata"):
        generate_validated_report(adapter, context(), lambda *_: [ref])
    assert adapter.calls == [False]


def test_mock_is_deterministic_explicit_and_does_not_claim_analysis():
    adapter = MockAIAdapter()
    first, status = generate_validated_report(adapter, context(), lambda *_: [])
    second, _ = generate_validated_report(adapter, context(), lambda *_: [])
    assert first == second
    assert status == "needs_attention"
    assert first.findings == []
    assert first.overall_assessment.overall_risk_level == "undetermined"
    assert "MOCK AI" in first.overall_assessment.limitations[0]


def test_unreadable_pipeline_has_no_report():
    class UnreadableAdapter:
        def analyze(self, context, *, regeneration=False):
            return PipelineOutput({}, evidence(quality="unreadable", sufficient=False))

    result, status = generate_validated_report(UnreadableAdapter(), context(), lambda *_: [])
    assert result is None and status == "needs_attention"
