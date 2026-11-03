"""Task 10F: final regression - invariants that must hold for ANY report the service builds.

One report mixes every outcome (complete, windowed, unit too long, rejected evidence, provider
failure, source blocked, budget exhausted) and is checked under several budgets. The invariants are
the contract of Tasks 10A-10E taken together; none of them depends on how the model answered.
"""

import pytest

from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    INCOMPLETE_SCREENING_NOTE,
    NO_RISK_EXPLANATION,
)
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.risk_report_invariants import assert_spans_match_source
from app.tests.ai.test_clause_screening import (
    WindowModel,
    choose,
    force_proposal,
    long_clause,
    quote,
    run,
    sentence,
)
from app.tests.ai.test_risk_selection_report import clause


def mixed_clauses():
    huge = "Bên B " + "rất " * 150 + "phải thanh toán."
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="c_blocked").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    return [
        clause(f"Điều 1. Cọc. {sentence(0)}", clause_id="c_ok"),
        long_clause(10, "c_long"),
        clause(f"Điều 3. Khác. {sentence(1)} {huge} {sentence(2)}", clause_id="c_toolong"),
        clause(f"Điều 4. Phạt. {sentence(3)} MARK_REJECT", clause_id="c_reject"),
        clause(f"Điều 5. Lỗi. {sentence(4)} MARK_FAIL", clause_id="c_fail"),
        blocked,
        clause(f"Điều 7. Cuối. {sentence(5)}", clause_id="c_last"),
    ]


def script(text):
    if "MARK_FAIL" in text:
        raise ValueError("the stand-in model failed")
    if "MARK_REJECT" in text:
        return [{"issue_code": "tenant_obligation", "risk_type": "vague_term",
                 "focus_quote": "một câu không có trong hợp đồng", "related_quotes": []}]
    for i in range(10):
        if quote(i) in text and i in (0, 3, 5):
            return [choose(i)]
    return []


BUDGETS = [
    pytest.param(ScreeningLimits(), id="default"),
    pytest.param(ScreeningLimits(max_requests=12), id="12-requests"),
    pytest.param(ScreeningLimits(max_requests=5), id="5-requests"),
    pytest.param(ScreeningLimits(max_input_tokens=900), id="900-input"),
    pytest.param(ScreeningLimits(max_output_tokens=2100), id="2100-output"),
]


@pytest.fixture
def report_and_model(monkeypatch, request):
    force_proposal(monkeypatch, capacity_of_units=3)
    model = WindowModel(script=script)
    clauses = mixed_clauses()
    report = run(clauses, model, limit=300, screening_limits=request.param)[0]
    return report, model, clauses


@pytest.mark.parametrize("report_and_model", BUDGETS, indirect=True)
def test_every_report_satisfies_the_screening_invariants(report_and_model):
    report, model, clauses = report_and_model
    by_id = {c.clause_id: c for c in clauses}
    assert [item.clause_id for item in report.items] == [c.clause_id for c in clauses]
    cov = report.screening_coverage

    for item in report.items:
        source = by_id[item.clause_id]
        assert item.source_text == source.source_text                   # identity and provenance
        for risk in item.potential_risks:
            assert_spans_match_source(source, risk.source_spans)
        reasons = item.screening_incomplete_reasons
        assert "not_recorded" not in reasons
        if item.screening_status == "complete":
            assert reasons == []
            assert item.screening_windows_total == item.screening_windows_completed >= 1
            assert "AI_RISK_ITEM_REJECTED" not in item.review_flags
            assert "SCREENING_BUDGET_OVERRUN" not in item.review_flags
        else:
            assert reasons                                              # always says why
            assert NO_RISK_EXPLANATION not in item.issue_explanation    # never "nothing found"
            assert (INCOMPLETE_SCREENING_NOTE in item.issue_explanation
                    or item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION)
        assert ("LONG_CLAUSE_WINDOWED" in item.review_flags) == (item.screening_windows_total > 1)
        assert item.screening_windows_completed <= item.screening_windows_total
        if "budget_exhausted" in reasons:
            assert "LEGAL_REASONING_BUDGET_EXCEEDED" in item.review_flags or \
                "SCREENING_BUDGET_OVERRUN" in item.review_flags
        if "source_blocked" in reasons:
            assert item.reasoning_request_count == 0 and item.reasoning_status == "deterministic_only"

    complete = [i for i in report.items if i.screening_status == "complete"]
    assert cov.total_clauses == len(report.items)
    assert cov.complete_clauses == len(complete)
    assert cov.complete_clauses + cov.incomplete_clauses == cov.total_clauses
    assert cov.eligible_clauses == sum(
        "source_blocked" not in i.screening_incomplete_reasons for i in report.items)
    assert (report.screening_status == "complete") == (len(complete) == len(report.items))
    assert cov.requests_used <= cov.requests_limit
    assert cov.input_tokens_used <= cov.input_tokens_limit
    assert cov.output_tokens_used <= cov.output_tokens_limit
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags        # the budget is never exceeded


def test_with_the_default_budget_the_outcomes_are_the_expected_mix(monkeypatch):
    force_proposal(monkeypatch, capacity_of_units=3)
    report = run(mixed_clauses(), WindowModel(script=script), limit=300)[0]
    by_id = {i.clause_id: i for i in report.items}
    assert by_id["c_ok"].screening_status == "complete"
    assert by_id["c_long"].screening_status == "complete"
    assert by_id["c_long"].screening_windows_total > 1
    assert by_id["c_toolong"].screening_incomplete_reasons == ["unit_too_long"]
    assert by_id["c_reject"].screening_incomplete_reasons == ["items_rejected"]
    assert by_id["c_fail"].screening_incomplete_reasons == ["provider_error"]
    assert by_id["c_blocked"].screening_incomplete_reasons == ["source_blocked"]
    assert by_id["c_last"].screening_status == "complete"
    assert report.screening_status == "incomplete"
    assert report.screening_coverage.incomplete_by_reason == {
        "unit_too_long": 1, "items_rejected": 1, "provider_error": 1, "source_blocked": 1}


def test_a_reordered_contract_gives_the_same_per_clause_outcome(monkeypatch):
    force_proposal(monkeypatch, capacity_of_units=3)
    forward = run(mixed_clauses(), WindowModel(script=script), limit=300)[0]
    backward = run(list(reversed(mixed_clauses())), WindowModel(script=script), limit=300)[0]
    outcome = {i.clause_id: (i.screening_status, i.screening_incomplete_reasons,
                             [r.issue_code for r in i.potential_risks]) for i in forward.items}
    assert outcome == {i.clause_id: (i.screening_status, i.screening_incomplete_reasons,
                                     [r.issue_code for r in i.potential_risks])
                       for i in backward.items}
