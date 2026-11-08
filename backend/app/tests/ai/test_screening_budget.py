"""Task 10C: ScreeningBudget, the full-clause queue and report-level coverage.

Transitional note (until Task 10D): the budget is enforced by a worst-case reservation made
BEFORE each call (2 requests, the per-request input limit, the output reservation) and by the
real usage charged AFTER it. There is no ``count_tokens`` preflight yet, so input tokens are
not hard-guaranteed per request; the tests below pin what is guaranteed today.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError, RiskSelectionResult
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    INCOMPLETE_SCREENING_NOTE,
    NO_RISK_EXPLANATION,
)
from app.services.mvp_contract_review import MvpContractReviewService
from app.services.screening_budget import ScreeningBudget, ScreeningLimits
from app.tests.ai.test_risk_selection_report import (
    CONTRACT_ID,
    PRIORITY_ISSUES,
    PRIORITY_TEXTS,
    FakeGenerator,
    NoRetrieval,
    choice,
    clause,
    picked,
    review,
)


class Scripted:
    """Selection API stand-in with configurable usage per call and scripted outcomes.

    Like the real reasoner it asks ``admit`` with the counted tokens before "generating"; the
    admit answer is what makes it raise the budget-exhausted error.
    """

    def __init__(self, *, input_tokens=100, output_tokens=40, request_count=2, outcomes=None,
                 observed_input_tokens=None):
        self.input_tokens, self.output_tokens = input_tokens, output_tokens
        self.request_count = request_count
        self.observed_input_tokens = observed_input_tokens
        self.outcomes = outcomes or {}
        self.calls = []
        self.kwargs = []

    def generate_selection(self, clause_, topics, references, *, window=None, admit=None,
                           input_limit=None):
        self.calls.append((clause_.clause_id, tuple(topics)))
        self.kwargs.append({"window": window, "admit": admit, "input_limit": input_limit})
        outcome = self.outcomes.get(clause_.clause_id, picked())
        if isinstance(outcome, Exception):
            raise outcome
        if admit is not None and not admit(self.input_tokens):
            raise GeminiReasoningError(
                "screening_budget_exhausted", operation="risk_selection_count_tokens",
                request_count=1, counted_input_tokens=self.input_tokens)
        return RiskSelectionResult(RiskSelectionCandidate.model_validate(outcome),
                                   self.input_tokens, self.output_tokens, self.request_count, "c",
                                   observed_input_tokens=self.observed_input_tokens)

    @property
    def called(self):
        return [cid for cid, _ in self.calls]


def many(count, text="Bên B giữ gìn phòng sạch sẽ."):
    return [clause(text, clause_id=f"k{i:02d}") for i in range(count)]


def limits(**values):
    return ScreeningLimits(**values)


# ---- limits -----------------------------------------------------------------------------

def test_default_limits_are_the_approved_starting_configuration():
    default = ScreeningLimits()
    assert (default.max_requests, default.max_input_tokens, default.max_output_tokens) == (
        60, 60_000, 30_720)
    assert default.output_reserve_per_request == 1024


@pytest.mark.parametrize("bad", [
    {"max_requests": 0}, {"max_requests": -1}, {"max_input_tokens": 0},
    {"max_output_tokens": 0}, {"output_reserve_per_request": 0}, {"max_requests": True},
    {"max_requests": 1.5},
])
def test_invalid_limits_are_rejected(bad):
    with pytest.raises(ValueError):
        ScreeningLimits(**bad)


def test_limits_can_be_configured_above_the_defaults():
    assert ScreeningLimits(max_requests=200, max_input_tokens=500_000).max_requests == 200


def test_limits_from_environment():
    env = {"SAFENEST_SCREENING_MAX_REQUESTS": "10", "SAFENEST_SCREENING_MAX_INPUT_TOKENS": "5000",
           "SAFENEST_SCREENING_MAX_OUTPUT_TOKENS": "4096"}
    configured = ScreeningLimits.from_environ(env)
    assert (configured.max_requests, configured.max_input_tokens, configured.max_output_tokens) == (
        10, 5000, 4096)
    assert ScreeningLimits.from_environ({}) == ScreeningLimits()
    for bad in ("abc", "0", "-3", "2.5", ""):
        with pytest.raises(ValueError):
            ScreeningLimits.from_environ({"SAFENEST_SCREENING_MAX_REQUESTS": bad})


# ---- budget boundaries --------------------------------------------------------------------

def budget(**values):
    reserve = values.pop("input_reserve", 100)
    return ScreeningBudget(limits(**values), input_reserve_per_request=reserve)


def test_requests_boundary_needs_two_requests_left():
    b = budget(max_requests=60)
    b.requests_used = 58
    assert b.can_start()                      # 58 + 2 == 60
    b.requests_used = 59
    assert not b.can_start()


def test_can_start_needs_some_input_budget_left_and_admit_decides_the_rest():
    b = budget(max_input_tokens=1000, input_reserve=100)
    b.input_tokens_used = 999
    assert b.can_start()                      # exact fit is decided by the counted tokens at admit
    b.input_tokens_used = 1000
    assert not b.can_start()


def test_output_boundary_reserves_the_output_allowance():
    b = budget(max_output_tokens=2048, output_reserve_per_request=1024)
    b.output_tokens_used = 1024
    assert b.can_start()
    b.output_tokens_used = 1025
    assert not b.can_start()


def _result(**kw):
    values = dict(input_tokens=300, output_tokens=40, request_count=2)
    values.update(kw)
    return SimpleNamespace(**values)


def test_success_is_charged_by_real_usage_and_reservation_when_output_is_unknown():
    b = budget(output_reserve_per_request=1024)
    b.charge_success(_result())
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == (2, 300, 40)
    b.charge_success(_result(output_tokens=None))
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == (4, 600, 1064)


@pytest.mark.parametrize(("requests", "expected"), [
    (0, (0, 0, 0)),              # failed before any request (e.g. source blocked)
    (1, (1, 100, 0)),            # count step only: input counted but unknown -> reserve; no generate
    (2, (2, 100, 1024)),         # generate attempted: output allowance stays reserved
])
def test_failed_calls_are_charged_by_the_requests_they_made(requests, expected):
    b = budget(input_reserve=100)
    b.charge_failure(requests, preflight=requests == 0)
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == expected


def test_unknown_failure_is_charged_as_a_whole_call():
    b = budget(input_reserve=100)
    b.charge_failure(None)
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == (2, 100, 1024)


# ---- the full-clause queue ----------------------------------------------------------------

def test_every_unblocked_clause_is_screened_when_budget_allows():
    clauses = many(20)
    topics = {c.clause_id: ["deposit"] for c in clauses[:10]}      # the other 10 have no topic
    reasoner = Scripted()
    report = review(clauses, topics, reasoner)
    assert sorted(reasoner.called) == [c.clause_id for c in clauses]
    assert all(i.screening_status == "complete" for i in report.items)
    assert report.screening_status == "complete"
    cov = report.screening_coverage
    assert (cov.total_clauses, cov.eligible_clauses, cov.complete_clauses, cov.incomplete_clauses) == (
        20, 20, 20, 0)
    assert (cov.requests_used, cov.input_tokens_used, cov.output_tokens_used) == (40, 2000, 800)
    assert (cov.requests_limit, cov.input_tokens_limit, cov.output_tokens_limit) == (60, 60_000, 30_720)


def test_no_topic_clause_is_screened():
    reasoner = Scripted()
    (item,) = review(many(1), None, reasoner).items
    assert reasoner.calls == [("k00", ())]
    assert item.screening_status == "complete" and item.screening_incomplete_reasons == []


def test_a_model_choice_on_a_no_topic_clause_is_shown():
    text = "Bên A được vào phòng bất cứ lúc nào."
    reasoner = Scripted(outcomes={"k00": picked(choice("bất cứ lúc nào", "discretion", "privacy"))})
    (item,) = review([clause(text, clause_id="k00")], None, reasoner).items
    assert [r.issue_code for r in item.potential_risks] == ["privacy"]
    assert item.reasoning_status == "gemini_source_checked"


def test_blocked_clause_is_not_queued_and_the_others_still_are():
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="b").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    reasoner = Scripted()
    report = review([blocked, *many(2)], None, reasoner)
    assert "b" not in reasoner.called and len(reasoner.called) == 2
    cov = report.screening_coverage
    assert (cov.total_clauses, cov.eligible_clauses, cov.complete_clauses) == (3, 2, 2)
    assert cov.incomplete_by_reason == {"source_blocked": 1}
    assert report.screening_status == "incomplete"


def test_prompt_size_never_excludes_a_clause_before_the_model():
    huge = clause("Tiền điện tính theo công tơ. " + "điện " * 3000, clause_id="huge")
    reasoner = Scripted(input_tokens=40)
    (item,) = review([huge], {"huge": ["electricity"]}, reasoner, reasoning_input_token_limit=50).items
    assert reasoner.called == ["huge"]
    assert "budget_exhausted" not in item.screening_incomplete_reasons


def test_queue_order_follows_priority_not_report_order_and_every_clause_is_reached():
    clauses = [clause(text, clause_id=cid) for cid, text in PRIORITY_TEXTS.items()]
    reasoner = Scripted()
    report = review(clauses, PRIORITY_ISSUES, reasoner)
    # (-unmatched suggested topics, -topic count, report order): cD, cB, cC, cA, cE
    assert reasoner.called == ["cD", "cB", "cC", "cA", "cE"]
    assert [i.clause_id for i in report.items] == list(PRIORITY_TEXTS)       # output keeps report order
    assert all(i.screening_status == "complete" for i in report.items)


def test_no_topic_clauses_come_after_topic_clauses_and_keep_report_order():
    clauses = [*many(2), clause("Tiền điện tính theo công tơ.", clause_id="topic")]
    reasoner = Scripted()
    review(clauses, {"topic": ["electricity"]}, reasoner)
    assert reasoner.called == ["topic", "k00", "k01"]


# ---- budget exhaustion ---------------------------------------------------------------------

def test_budget_stops_at_the_request_limit_and_never_exceeds_it():
    reasoner = Scripted(request_count=2)
    report = review(many(6), None, reasoner, screening_limits=limits(max_requests=7))
    assert len(reasoner.calls) == 3                                  # 0, 2, 4 -> next needs 6 + 2 > 7
    cov = report.screening_coverage
    assert cov.requests_used == 6 <= cov.requests_limit == 7
    done = [i for i in report.items if i.screening_status == "complete"]
    left = [i for i in report.items if i.screening_status == "incomplete"]
    assert len(done) == 3 and len(left) == 3
    assert all(i.screening_incomplete_reasons == ["budget_exhausted"] for i in left)
    assert all(i.reasoning_status == "deterministic_only" and i.reasoning_request_count == 0 for i in left)
    assert all(i.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION for i in left)
    assert report.screening_status == "incomplete"


def test_budget_stops_at_the_input_token_limit_using_the_counted_tokens():
    reasoner = Scripted(input_tokens=100)
    report = review(many(6), None, reasoner, reasoning_input_token_limit=100,
                    screening_limits=limits(max_input_tokens=350))
    # calls at used 0, 100, 200 succeed; at 300 the count (100) is asked for, admit refuses
    # (300 + 100 > 350) and nothing is generated; the queue is then closed.
    assert len(reasoner.calls) == 4
    cov = report.screening_coverage
    assert cov.input_tokens_used == 300 and cov.requests_used == 7       # 3 x 2 + the refused count
    assert cov.incomplete_by_reason == {"budget_exhausted": 3}
    assert report.items[3].reasoning_status == "deterministic_only"


def test_budget_stops_at_the_output_reservation_when_usage_is_unknown():
    reasoner = Scripted(output_tokens=None)
    report = review(many(6), None, reasoner, screening_limits=limits(max_output_tokens=2500))
    assert len(reasoner.calls) == 2                                  # 0, 1024 -> 2048 + 1024 > 2500
    assert report.screening_coverage.output_tokens_used == 2048


def test_real_output_usage_replaces_the_reservation():
    reasoner = Scripted(output_tokens=40)
    report = review(many(6), None, reasoner, screening_limits=limits(max_output_tokens=2500))
    assert len(reasoner.calls) == 6 and report.screening_status == "complete"


def test_no_call_is_made_once_the_budget_is_gone():
    reasoner = Scripted()
    review(many(6), None, reasoner, screening_limits=limits(max_requests=2))
    assert len(reasoner.calls) == 1


def test_queue_order_is_kept_when_budget_runs_out():
    clauses = [clause(text, clause_id=cid) for cid, text in PRIORITY_TEXTS.items()]
    reasoner = Scripted()
    report = review(clauses, PRIORITY_ISSUES, reasoner, screening_limits=limits(max_requests=4))
    assert reasoner.called == ["cD", "cB"]
    by_id = {i.clause_id: i for i in report.items}
    assert {cid for cid, i in by_id.items() if i.screening_incomplete_reasons == ["budget_exhausted"]} \
        == {"cC", "cA", "cE"}
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" in by_id["cC"].review_flags
    assert len(by_id["cA"].potential_risks) == 1                      # keyword risks are still shown


def test_budget_exhausted_is_never_used_for_no_topic_or_long_clauses():
    huge = clause("Bên B giữ gìn phòng. " + "điện " * 3000, clause_id="huge")
    reasoner = Scripted(input_tokens=40)
    report = review([huge, *many(2)], None, reasoner, reasoning_input_token_limit=50)
    assert not any("budget_exhausted" in i.screening_incomplete_reasons for i in report.items)
    assert report.screening_coverage.incomplete_by_reason == {}


def test_failed_call_is_charged_to_the_budget():
    error = GeminiReasoningError("provider_timeout", request_count=2)
    reasoner = Scripted(outcomes={"k00": error})
    report = review(many(3), None, reasoner, reasoning_input_token_limit=100,
                    screening_limits=limits(max_requests=5))
    # k00 fails (2 requests), k01 succeeds (2): used 4; 4 + 2 > 5 so k02 is not called
    assert reasoner.called == ["k00", "k01"]
    cov = report.screening_coverage
    assert cov.requests_used == 4
    assert cov.incomplete_by_reason == {"provider_error": 1, "budget_exhausted": 1}


def test_count_only_failure_is_charged_one_request():
    reasoner = Scripted(outcomes={"k00": GeminiReasoningError("input_token_budget", request_count=1)})
    report = review(many(1), None, reasoner)
    assert report.screening_coverage.requests_used == 1


def test_unexpected_reasoner_exception_is_charged_as_a_whole_call():
    reasoner = Scripted(outcomes={"k00": ValueError("broken")})
    report = review(many(1), None, reasoner, reasoning_input_token_limit=100)
    cov = report.screening_coverage
    assert (cov.requests_used, cov.input_tokens_used, cov.output_tokens_used) == (2, 100, 1024)
    assert report.items[0].screening_incomplete_reasons == ["provider_error"]


def _violations_of(**usage):
    b = budget(input_reserve=100)
    return b.charge_success(_result(**usage)), b


@pytest.mark.parametrize(("usage", "name"), [
    ({"request_count": 3}, "request_count"),
    ({"input_tokens": 101}, "input_tokens"),
    ({"output_tokens": 1025}, "output_tokens"),
])
def test_a_call_beyond_its_reservation_is_a_violation_that_stops_the_budget(usage, name):
    violated, b = _violations_of(**usage)
    assert violated and name in b.violations
    assert not b.can_start()                       # even though plenty of every limit is left


def test_a_call_within_its_reservation_is_not_a_violation():
    violated, b = _violations_of(request_count=2, input_tokens=100, output_tokens=1024)
    assert not violated and b.violations == [] and b.can_start()


def test_a_call_that_pushes_a_limit_over_is_a_limit_violation():
    b = budget(max_input_tokens=150, input_reserve=100)
    assert b.charge_success(_result(input_tokens=200))
    assert {"input_tokens", "input_limit"} <= set(b.violations)
    assert b.input_tokens_used == 200              # the observed value is kept, not clamped


def test_a_failed_call_beyond_two_requests_is_a_violation():
    b = budget()
    b.charge_failure(3)
    assert b.violations == ["request_count"] and not b.can_start()


OVERRUNS = [
    pytest.param({"request_count": 3}, id="requests"),
    pytest.param({"input_tokens": 101}, id="input"),
    pytest.param({"output_tokens": 1025}, id="output"),
]


@pytest.mark.parametrize("usage", OVERRUNS)
def test_overrun_never_releases_a_complete_clause_or_report_and_stops_the_queue(usage):
    text = "Bên A được vào phòng bất cứ lúc nào."
    clauses = [clause(text, clause_id="k00"), *many(4)[1:]]
    reasoner = Scripted(outcomes={"k00": picked(choice("bất cứ lúc nào", "discretion", "privacy"))},
                        **usage)
    report = review(clauses, None, reasoner, reasoning_input_token_limit=100)
    assert reasoner.called == ["k00"]                          # nothing is called after the overrun
    first, *rest = report.items
    assert first.screening_status == "incomplete"
    assert first.screening_incomplete_reasons == ["budget_exhausted"]
    assert "SCREENING_BUDGET_OVERRUN" in first.review_flags
    assert [r.issue_code for r in first.potential_risks] == ["privacy"]   # the valid risk is kept
    assert first.reasoning_status == "gemini_source_checked"
    assert first.potential_risks[0].source_spans[0].source_text == text
    assert first.issue_explanation != NO_RISK_EXPLANATION
    assert INCOMPLETE_SCREENING_NOTE in first.issue_explanation
    for item in rest:                                          # still in the queue: never called
        assert item.screening_incomplete_reasons == ["budget_exhausted"]
        assert item.reasoning_status == "deterministic_only"
        assert item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION
    assert report.screening_status == "incomplete"
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags
    cov = report.screening_coverage
    assert cov.complete_clauses == 0 and cov.incomplete_by_reason == {"budget_exhausted": 4}
    assert cov.requests_used <= cov.requests_limit and cov.input_tokens_used <= cov.input_tokens_limit
    assert cov.output_tokens_used <= cov.output_tokens_limit
    observed = first.reasoning_request_count, first.reasoning_input_tokens, first.reasoning_output_tokens
    assert observed == (usage.get("request_count", 2), usage.get("input_tokens", 100),
                        usage.get("output_tokens", 40))          # the item keeps what was observed


class ScriptedThenOverrun(Scripted):
    def __init__(self, overrun_on):
        super().__init__(input_tokens=100)
        self.overrun_on = overrun_on

    def generate_selection(self, clause_, topics, references, **_kwargs):
        result = super().generate_selection(clause_, topics, references)
        if clause_.clause_id == self.overrun_on:
            return RiskSelectionResult(result.candidate, 101, 40, 2, "c")
        return result


def test_overrun_does_not_invalidate_clauses_finished_before_it():
    reasoner = ScriptedThenOverrun(overrun_on="k01")
    report = review(many(3), None, reasoner, reasoning_input_token_limit=100)
    by_id = {i.clause_id: i for i in report.items}
    assert reasoner.called == ["k00", "k01"]
    assert by_id["k00"].screening_status == "complete"
    assert by_id["k01"].screening_incomplete_reasons == ["budget_exhausted"]
    assert by_id["k02"].screening_incomplete_reasons == ["budget_exhausted"]
    assert report.screening_coverage.complete_clauses == 1 and report.screening_status == "incomplete"


def test_failed_call_beyond_two_requests_stops_the_queue():
    reasoner = Scripted(outcomes={"k00": GeminiReasoningError("provider_timeout", request_count=3)})
    report = review(many(3), None, reasoner)
    assert reasoner.called == ["k00"]
    assert report.items[0].screening_incomplete_reasons == ["provider_error"]
    assert [i.screening_incomplete_reasons for i in report.items[1:]] == [["budget_exhausted"]] * 2
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags


def test_diagnostics_keep_the_observed_usage_that_the_dto_caps():
    service = MvpContractReviewService(
        FakeGenerator(), NoRetrieval(),
        reasoner=Scripted(input_tokens=100, observed_input_tokens=5000),   # the count passed admit
        reasoning_input_token_limit=100, screening_limits=limits(max_input_tokens=1000))
    report, _traces, usage = service.review_clauses_diagnosed(
        many(2), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert report.screening_coverage.input_tokens_used == 1000          # charged/capped value
    assert usage.input_tokens == 5000                                   # observed value
    assert {"input_tokens", "input_limit"} <= set(usage.violations)
    assert usage.requests == 2 and usage.output_tokens == 40


def test_diagnostics_without_an_overrun_equal_the_coverage():
    service = MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=Scripted())
    report, _t, usage = service.review_clauses_diagnosed(
        many(3), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    cov = report.screening_coverage
    assert (usage.requests, usage.input_tokens, usage.output_tokens) == (
        cov.requests_used, cov.input_tokens_used, cov.output_tokens_used)
    assert usage.violations == ()


# ---- invalid usage from the provider fails closed ------------------------------------------

INVALID_COUNTS = [-1, True, 1.5, 2.0, "2"]


def _assert_charged_as_a_whole_unknown_call(b):
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == (2, 100, 1024)
    assert "invalid_usage" in b.violations and not b.can_start()


@pytest.mark.parametrize("bad", INVALID_COUNTS)
@pytest.mark.parametrize("field", ["request_count", "input_tokens", "output_tokens"])
def test_invalid_usage_in_a_success_never_lowers_a_counter_and_stops_the_budget(field, bad):
    b = budget(input_reserve=100)
    assert b.charge_success(_result(**{field: bad})) is True
    _assert_charged_as_a_whole_unknown_call(b)


def test_unknown_output_usage_is_still_valid():
    b = budget(input_reserve=100)
    assert b.charge_success(_result(input_tokens=100, output_tokens=None)) is False
    assert b.violations == []


@pytest.mark.parametrize("bad", [-1, True, 1.5, 2.0, "2"])
def test_invalid_failure_request_count_fails_closed(bad):
    b = budget(input_reserve=100)
    b.charge_failure(bad)
    _assert_charged_as_a_whole_unknown_call(b)


def test_negative_usage_cannot_buy_back_budget_already_spent():
    b = budget(max_requests=4, input_reserve=100)
    b.charge_success(_result(input_tokens=100, output_tokens=40))
    before = (b.requests_used, b.input_tokens_used, b.output_tokens_used)
    b.charge_success(_result(request_count=-5, input_tokens=-5000, output_tokens=-5000))
    assert all(after >= was for after, was in zip(
        (b.requests_used, b.input_tokens_used, b.output_tokens_used), before, strict=True))
    assert not b.can_start()


@pytest.mark.parametrize(("usage", "reason", "status"), [
    pytest.param({"request_count": -1}, "provider_error", "deterministic_fallback", id="requests"),
    pytest.param({"output_tokens": -1}, "provider_error", "deterministic_fallback", id="output"),
    pytest.param({"request_count": True}, "provider_error", "deterministic_fallback", id="bool"),
    # invalid counted input never reaches generate: admit refuses it and the budget closes
    pytest.param({"input_tokens": -1}, "budget_exhausted", "deterministic_only", id="input"),
    pytest.param({"input_tokens": 1.5}, "budget_exhausted", "deterministic_only", id="float"),
])
def test_invalid_provider_usage_is_never_complete_and_stops_the_queue(usage, reason, status):
    reasoner = Scripted(outcomes={"k00": picked(choice("giữ gìn phòng", "responsibility_scope", "repair"))},
                        **usage)
    report = review(many(3), {"k00": ["repair"]}, reasoner, reasoning_input_token_limit=100)
    assert reasoner.called == ["k00"]
    first, *rest = report.items
    assert first.screening_status == "incomplete"
    assert first.screening_incomplete_reasons == [reason]
    assert first.reasoning_status == status
    assert (first.reasoning_input_tokens, first.reasoning_output_tokens) == (None, None)
    assert first.reasoning_request_count == 0
    assert first.issue_explanation != NO_RISK_EXPLANATION
    assert all(i.screening_incomplete_reasons == ["budget_exhausted"] for i in rest)
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags
    assert report.screening_status == "incomplete"
    cov = report.screening_coverage
    assert cov.complete_clauses == 0


def test_invalid_failure_request_count_from_the_provider_stops_the_queue():
    error = GeminiReasoningError("provider_timeout", request_count=-3)
    reasoner = Scripted(outcomes={"k00": error})
    report = review(many(3), None, reasoner)
    assert reasoner.called == ["k00"]
    assert report.items[0].screening_incomplete_reasons == ["provider_error"]
    assert report.screening_coverage.requests_used == 2
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags


# ---- Task 10D: admit, exact accounting per branch, request-count consistency ------------------

def test_admit_accepts_what_fits_and_refuses_what_does_not_and_then_closes_the_budget():
    b = budget(max_input_tokens=300, input_reserve=100)
    b.input_tokens_used = 100
    assert b.admit(200) is True and b.can_start()
    assert b.admit(201) is False and not b.can_start()       # refusal closes the budget


@pytest.mark.parametrize("bad", [-1, True, 1.5, None, "9"])
def test_admit_with_an_invalid_count_fails_closed(bad):
    b = budget()
    assert b.admit(bad) is False
    assert "invalid_usage" in b.violations and not b.can_start()


def test_admit_also_checks_the_output_allowance():
    b = budget(max_output_tokens=2048, output_reserve_per_request=1024)
    b.output_tokens_used = 1025
    assert b.admit(10) is False


def test_the_request_cap_of_a_call_depends_on_references():
    b = budget(max_requests=60)
    b.requests_used = 57
    assert b.can_start(requests_cap=3)
    b.requests_used = 58
    assert not b.can_start(requests_cap=3) and b.can_start(requests_cap=2)


def test_a_third_request_is_a_violation_unless_the_call_could_recount():
    b = budget()
    assert b.charge_success(_result(input_tokens=100, request_count=3), requests_cap=3) is False
    b = budget()
    assert b.charge_success(_result(input_tokens=100, request_count=3), requests_cap=2) is True
    assert "request_count" in b.violations


@pytest.mark.parametrize("requests", [0, 1])
def test_a_success_with_fewer_than_two_requests_is_inconsistent_and_fails_closed(requests):
    b = budget(input_reserve=100)
    assert b.charge_success(_result(input_tokens=100, request_count=requests)) is True
    _assert_charged_as_a_whole_unknown_call(b)


def test_observed_prompt_tokens_above_the_count_are_what_is_charged():
    b = budget(input_reserve=300)
    assert b.charge_success(_result(input_tokens=200, observed_input_tokens=230)) is False
    assert b.input_tokens_used == 230
    b = budget(input_reserve=300)
    assert b.charge_success(_result(input_tokens=200, observed_input_tokens=150)) is False
    assert b.input_tokens_used == 200                       # never below the counted tokens


def test_observed_prompt_tokens_beyond_the_per_request_cap_are_a_violation():
    b = budget(input_reserve=300)
    assert b.charge_success(_result(input_tokens=200, observed_input_tokens=301)) is True
    assert "input_tokens" in b.violations and b.input_tokens_used == 301


def test_invalid_observed_prompt_tokens_fail_closed():
    b = budget(input_reserve=300)
    assert b.charge_success(_result(input_tokens=200, observed_input_tokens=-5)) is True
    assert "invalid_usage" in b.violations


@pytest.mark.parametrize(("kwargs", "expected"), [
    ({"request_count": 1, "counted_input_tokens": 5000, "generated": False}, (1, 0, 0)),
    ({"request_count": 1, "counted_input_tokens": None, "generated": False}, (1, 0, 0)),
    ({"request_count": 3, "counted_input_tokens": 400, "generated": False, "requests_cap": 3}, (3, 0, 0)),
    ({"request_count": 2, "counted_input_tokens": 80, "generated": True}, (2, 80, 1024)),
    ({"request_count": 2, "counted_input_tokens": None, "generated": True}, (2, 100, 1024)),
    ({"request_count": 0, "counted_input_tokens": None, "generated": None, "preflight": True}, (0, 0, 0)),
])
def test_failure_accounting_by_branch(kwargs, expected):
    b = budget(input_reserve=300)
    b.input_reserve = 100
    b.charge_failure(kwargs.pop("request_count"), **kwargs)
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == expected
    assert b.violations == []


def test_failure_counted_beyond_the_cap_after_a_generate_is_a_violation():
    b = budget(input_reserve=100)
    b.charge_failure(2, counted_input_tokens=150, generated=True)
    assert "input_tokens" in b.violations


@pytest.mark.parametrize("kwargs", [
    {"request_count": 0},                                            # not a preflight, no request?
    {"request_count": 0, "counted_input_tokens": 120, "generated": False, "preflight": True},
])
def test_inconsistent_failure_metadata_fails_closed(kwargs):
    b = budget(input_reserve=100)
    b.charge_failure(kwargs.pop("request_count"), **kwargs)
    assert "inconsistent_usage" in b.violations and not b.can_start()
    assert (b.requests_used, b.input_tokens_used, b.output_tokens_used) == (2, 100, 1024)


def test_the_service_hands_the_reasoner_a_window_an_admit_and_the_input_limit():
    reasoner = Scripted()
    text = "Điều 6. Phòng ở. Bên A được vào phòng bất cứ lúc nào."
    review([clause(text, clause_id="k00")], None, reasoner, reasoning_input_token_limit=500)
    (kwargs,) = reasoner.kwargs
    assert (kwargs["window"].start, kwargs["window"].end) == (text.index("Bên A"), len(text)) or \
        kwargs["window"].start <= text.index("Bên A")
    assert kwargs["window"].end == len(text) and callable(kwargs["admit"])
    assert kwargs["input_limit"] == 500


def test_admit_refusal_charges_the_count_request_only_and_stops_the_queue():
    reasoner = Scripted(input_tokens=100)
    report = review(many(5), None, reasoner, screening_limits=limits(max_input_tokens=250))
    assert len(reasoner.calls) == 3                                    # 3rd is refused at admit
    cov = report.screening_coverage
    assert (cov.requests_used, cov.input_tokens_used, cov.output_tokens_used) == (5, 200, 80)
    assert cov.incomplete_by_reason == {"budget_exhausted": 3}
    refused = report.items[2]
    assert refused.screening_incomplete_reasons == ["budget_exhausted"]
    assert refused.reasoning_status == "deterministic_only" and refused.reasoning_request_count == 0
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" in refused.review_flags
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags        # a refusal is not an overrun


def test_generate_timeout_is_charged_the_counted_input_and_the_output_allowance():
    error = GeminiReasoningError("provider_timeout", operation="risk_selection_generation",
                                 request_count=2, counted_input_tokens=150)
    report = review(many(2), None, Scripted(outcomes={"k00": error}), reasoning_input_token_limit=200)
    cov = report.screening_coverage
    assert (cov.requests_used, cov.input_tokens_used) == (4, 250)      # 150 counted + 100 of k01
    assert cov.output_tokens_used == 1024 + 40
    assert report.items[0].screening_incomplete_reasons == ["provider_error"]


def test_count_failure_is_one_request_and_no_tokens_and_the_queue_continues():
    error = GeminiReasoningError("provider_timeout", operation="risk_selection_count_tokens",
                                 request_count=1)
    reasoner = Scripted(outcomes={"k00": error})
    report = review(many(2), None, reasoner)
    cov = report.screening_coverage
    assert reasoner.called == ["k00", "k01"] and cov.requests_used == 3
    assert cov.input_tokens_used == 100 and cov.output_tokens_used == 40


def test_a_prompt_over_the_limit_costs_one_request_and_does_not_stop_the_queue():
    error = GeminiReasoningError("input_token_budget", operation="risk_selection_count_tokens",
                                 request_count=1, counted_input_tokens=5000)
    reasoner = Scripted(outcomes={"k00": error})
    report = review(many(2), None, reasoner)
    assert reasoner.called == ["k00", "k01"]
    assert report.items[0].screening_incomplete_reasons == ["unit_too_long"]   # one unit over the limit
    assert report.items[0].reasoning_error_code == "input_token_budget"
    assert report.items[1].screening_status == "complete"
    assert "SCREENING_BUDGET_OVERRUN" not in report.review_flags


def test_preflight_error_with_no_request_is_free():
    reasoner = Scripted(outcomes={"k00": GeminiReasoningError("reasoning_context_budget")})
    report = review(many(2), None, reasoner)
    assert report.screening_coverage.requests_used == 2               # only k01 cost anything
    assert report.items[0].screening_incomplete_reasons == ["provider_error"]


def test_an_error_that_claims_no_requests_after_leaving_preflight_fails_closed():
    error = GeminiReasoningError("provider_timeout", operation="risk_selection_generation",
                                 request_count=0)
    reasoner = Scripted(outcomes={"k00": error})
    report = review(many(3), None, reasoner)
    assert reasoner.called == ["k00"]
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags
    assert [i.screening_incomplete_reasons for i in report.items[1:]] == [["budget_exhausted"]] * 2


@pytest.mark.parametrize("requests", [0, 1])
def test_a_success_claiming_fewer_than_two_requests_is_never_complete(requests):
    reasoner = Scripted(request_count=requests)
    report = review(many(3), None, reasoner)
    assert reasoner.called == ["k00"]
    first = report.items[0]
    assert first.screening_status == "incomplete" and first.screening_incomplete_reasons == ["provider_error"]
    assert report.screening_status == "incomplete" and report.screening_coverage.complete_clauses == 0


def test_observed_prompt_tokens_within_the_cap_are_charged():
    reasoner = Scripted(input_tokens=100, observed_input_tokens=150)
    report = review(many(1), None, reasoner, reasoning_input_token_limit=200)
    assert report.screening_coverage.input_tokens_used == 150
    assert report.items[0].screening_status == "complete"


def test_observed_prompt_tokens_beyond_the_cap_are_an_overrun_not_a_complete_clause():
    reasoner = Scripted(input_tokens=100, observed_input_tokens=250)
    report = review(many(3), None, reasoner, reasoning_input_token_limit=200)
    assert reasoner.called == ["k00"]
    assert report.items[0].screening_incomplete_reasons == ["budget_exhausted"]
    assert "SCREENING_BUDGET_OVERRUN" in report.review_flags


def test_a_quote_from_the_heading_is_rejected_for_the_clause_being_screened():
    text = "Điều 6. Phòng ở. Bên A được vào phòng bất cứ lúc nào."
    reasoner = Scripted(outcomes={"k00": picked(choice("Phòng ở", "vague_term", "privacy"))})
    (item,) = review([clause(text, clause_id="k00")], None, reasoner).items
    assert item.potential_risks == []
    assert item.screening_incomplete_reasons == ["items_rejected"]
    assert item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION


def test_a_body_quote_is_accepted_for_the_clause_being_screened():
    text = "Điều 6. Phòng ở. Bên A được vào phòng bất cứ lúc nào."
    reasoner = Scripted(outcomes={"k00": picked(choice("bất cứ lúc nào", "discretion", "privacy"))})
    (item,) = review([clause(text, clause_id="k00")], None, reasoner).items
    assert item.screening_status == "complete" and len(item.potential_risks) == 1


# ---- disabled screening ---------------------------------------------------------------------

def test_zero_reasoning_clauses_disables_screening_without_a_budget_reason():
    reasoner = Scripted()
    report = review(many(2), None, reasoner, max_reasoning_clauses=0)
    assert reasoner.calls == []
    assert all(i.screening_incomplete_reasons == ["no_reasoner"] for i in report.items)
    assert report.screening_coverage.requests_used == 0


def test_max_reasoning_clauses_is_not_a_cap_any_more():
    reasoner = Scripted()
    review(many(5), None, reasoner, max_reasoning_clauses=1)
    assert len(reasoner.calls) == 5
    MvpContractReviewService(FakeGenerator(), NoRetrieval(), max_reasoning_clauses=100)
    with pytest.raises(ValueError):
        MvpContractReviewService(FakeGenerator(), NoRetrieval(), max_reasoning_clauses=-1)


# ---- report coverage ------------------------------------------------------------------------

def test_report_coverage_counts_by_reason():
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="a").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    clauses = [blocked, clause("Bên B giữ gìn phòng sạch sẽ.", clause_id="b"),
               clause("Bên B giữ gìn phòng sạch sẽ.", clause_id="c"),
               clause("Tiền đặt cọc được hoàn trả khi trả phòng. Bên A giữ cọc nếu chậm.", clause_id="d"),
               clause("Bên B giữ gìn phòng sạch sẽ.", clause_id="e")]
    reasoner = Scripted(outcomes={
        "c": GeminiReasoningError("provider_timeout", request_count=1),
        "d": picked(choice("một câu không có trong hợp đồng", "deposit_terms", "deposit")),
    })
    # queue: d (has a topic), then b, c, e by report order. d: 2 requests, b: 2, c: fails after 1 -> 5;
    # e would need 5 + 2 = 7 > 6.
    report = review(clauses, {"d": ["deposit"]}, reasoner, screening_limits=limits(max_requests=6))
    cov = report.screening_coverage
    assert reasoner.called == ["d", "b", "c"]
    by_id = {i.clause_id: i.screening_incomplete_reasons for i in report.items}
    assert by_id == {"a": ["source_blocked"], "b": [], "c": ["provider_error"],
                     "d": ["items_rejected"], "e": ["budget_exhausted"]}
    assert (cov.total_clauses, cov.eligible_clauses, cov.complete_clauses, cov.incomplete_clauses) == (
        5, 4, 1, 4)
    assert cov.incomplete_by_reason == {"source_blocked": 1, "provider_error": 1, "items_rejected": 1,
                                        "budget_exhausted": 1}
    assert cov.requests_used == 5 and cov.requests_limit == 6
    assert report.screening_status == "incomplete"


def test_report_without_a_reasoner_has_coverage_and_is_incomplete():
    report = review(many(2), None, None)
    cov = report.screening_coverage
    assert report.screening_status == "incomplete"
    assert (cov.complete_clauses, cov.incomplete_clauses, cov.requests_used) == (0, 2, 0)
    assert cov.incomplete_by_reason == {"no_reasoner": 2}


def test_report_is_complete_only_when_every_clause_is_complete():
    clauses = many(3)
    report = review(clauses, None, Scripted())
    assert report.screening_status == "complete" and report.screening_coverage is not None
    worse = review(clauses, None, Scripted(outcomes={"k01": GeminiReasoningError(
        "provider_timeout", request_count=1)}))
    assert worse.screening_status == "incomplete"
    assert worse.screening_coverage.complete_clauses == 2


def test_empty_contract_is_never_a_complete_screening():
    service = MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=Scripted())
    report = service.review_clauses([], contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert report.screening_status == "incomplete"
    assert report.screening_coverage.total_clauses == 0


def test_service_reads_limits_from_the_environment_when_not_given(monkeypatch):
    monkeypatch.setenv("SAFENEST_SCREENING_MAX_REQUESTS", "4")
    reasoner = Scripted()
    report = review(many(5), None, reasoner)
    assert len(reasoner.calls) == 2 and report.screening_coverage.requests_limit == 4
