"""Task 10E: windowed screening of a clause through the real service.

The model is a stand-in that behaves like the real reasoner at the edges that matter here: it
sees only the text of the window it is given, counts that text, refuses (``input_token_budget``)
when the count is over the per-request limit, asks ``admit``, and answers with scripted choices.
"""

import json
from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiReasoningError,
    RiskSelectionResult,
    build_selection_prompt,
)
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services import clause_screening
from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    NO_RISK_EXPLANATION,
    ORIGIN_SENTENCE,
    SelectionWindow,
    clause_units,
)
from app.services.mvp_contract_review import MvpContractReviewService
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.test_gemini_token_preflight import Sdk, reasoner
from app.tests.ai.test_risk_selection_report import (
    CONTRACT_ID,
    FakeGenerator,
    NoRetrieval,
    clause,
    review,
)

HEAD = "Điều 7. Nghĩa vụ chung."


def sentence(i, width=0):
    return f"Bên B phải thực hiện nghĩa vụ số {i} đúng hạn theo hợp đồng này{' xx' * width}."


def body(count, **kw):
    return " ".join(sentence(i, **kw) for i in range(count))


def long_clause(count, cid="c1", **kw):
    return clause(f"{HEAD} {body(count, **kw)}", clause_id=cid)


def quote(i):
    return f"nghĩa vụ số {i} đúng hạn"


def choose(i, *, topic="tenant_obligation", risk_type="responsibility_scope", related=()):
    return {"issue_code": topic, "risk_type": risk_type, "focus_quote": quote(i),
            "related_quotes": list(related)}


class WindowModel:
    """Sees only the window text; 1 token per character plus a fixed overhead."""

    def __init__(self, *, overhead=50, script=None, fail_generate=(), usage=(40,)):
        self.overhead, self.script = overhead, script or (lambda text: [])
        self.fail_generate = set(fail_generate)
        self.windows, self.accepted, self.generated = [], [], 0

    def generate_selection(self, clause_, topics, references, *, window=None, admit=None,
                           input_limit=None):
        text = clause_.source_text[window.start:window.end]
        self.windows.append((window.start, window.end))
        counted = self.overhead + len(text)
        if counted > input_limit:
            raise GeminiReasoningError(
                "input_token_budget", operation="risk_selection_count_tokens",
                request_count=1, counted_input_tokens=counted)
        if admit is not None and not admit(counted):
            raise GeminiReasoningError(
                "screening_budget_exhausted", operation="risk_selection_count_tokens",
                request_count=1, counted_input_tokens=counted)
        self.generated += 1
        if self.generated in self.fail_generate:
            raise GeminiReasoningError(
                "provider_timeout", operation="risk_selection_generation",
                request_count=2, counted_input_tokens=counted)
        self.accepted.append((window.start, window.end))
        candidate = RiskSelectionCandidate.model_validate(
            {"items": self.script(text), "legal_notes": []})
        return RiskSelectionResult(candidate, counted, 40, 2, "c")


def force_proposal(monkeypatch, capacity_of_units=None, capacity=None):
    """Make the first proposal as large as needed (the estimate is only a proposal)."""
    if capacity_of_units is not None:
        def fixed(clause_, topics, input_limit):
            units = clause_units(clause_.source_text)
            costs = [clause_screening.unit_cost(clause_.source_text[a:b]) for a, b in units]
            n = min(capacity_of_units, len(costs))
            return max(sum(costs[i:i + n]) for i in range(len(costs) - n + 1))
        monkeypatch.setattr(clause_screening, "proposal_capacity", fixed)
    else:
        monkeypatch.setattr(clause_screening, "proposal_capacity", lambda *_a: capacity)


def run(clauses, model, *, limit=300, generator=None, **options):
    report = review(clauses, generator, model, reasoning_input_token_limit=limit, **options)
    return report, {item.clause_id: item for item in report.items}


def covered_units(clause_, windows):
    units = clause_units(clause_.source_text)
    return {i for i, (a, b) in enumerate(units)
            if any(start <= a and b <= end for start, end in windows)}


# ---- a window that fits ----------------------------------------------------------------------

def test_a_clause_that_fits_is_one_window_over_the_body_only():
    c = long_clause(3)
    model = WindowModel()
    report, items = run([c], model, limit=2048)
    assert len(model.windows) == 1
    start, end = model.windows[0]
    assert c.source_text[:start].strip() == HEAD and end == len(c.source_text)
    item = items["c1"]
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 1)
    assert item.screening_status == "complete" and "LONG_CLAUSE_WINDOWED" not in item.review_flags
    assert item.reasoning_request_count == 2


# ---- recursive splitting ---------------------------------------------------------------------

def test_a_window_over_the_limit_is_split_by_units_until_every_leaf_fits(monkeypatch):
    c = long_clause(12)
    force_proposal(monkeypatch, capacity=10**6)             # propose one window; counts must split it
    model = WindowModel()
    report, items = run([c], model, limit=300)
    item = items["c1"]
    units = clause_units(c.source_text)
    boundaries = {a for a, _ in units} | {b for _, b in units}
    assert all(s in boundaries and e in boundaries for s, e in model.windows)   # never inside a unit
    assert all(model.overhead + (e - s) <= 300 for s, e in model.accepted)      # leaves fit
    assert covered_units(c, model.accepted) == set(range(len(units)))           # nothing lost
    assert item.screening_status == "complete" and report.screening_status == "complete"
    assert item.screening_windows_total == item.screening_windows_completed == len(model.accepted)
    assert "LONG_CLAUSE_WINDOWED" in item.review_flags
    refused = len(model.windows) - len(model.accepted)
    assert item.reasoning_request_count == refused * 1 + len(model.accepted) * 2   # parents are charged
    cov = report.screening_coverage
    assert cov.requests_used == item.reasoning_request_count
    assert cov.input_tokens_used == sum(model.overhead + (e - s) for s, e in model.accepted)  # leaves only


def test_the_proposal_is_used_before_any_split_and_the_estimate_is_only_a_proposal(monkeypatch):
    c = long_clause(9)
    force_proposal(monkeypatch, capacity_of_units=3)        # propose three-unit windows
    model = WindowModel()
    run([c], model, limit=2048)                              # everything fits: no split at all
    units = clause_units(c.source_text)
    assert len(model.windows) == len(model.accepted) == 4    # (0,3) (2,5) (4,7) (6,9) with overlap
    assert model.windows[0] == (units[0][0], units[2][1])
    assert model.windows[1][0] == units[2][0]                # one unit of overlap


# ---- a single unit that is too long ---------------------------------------------------------

def test_a_single_unit_over_the_limit_is_unit_too_long_and_is_never_cut(monkeypatch):
    huge = "Bên B " + "rất " * 120 + "phải thanh toán."
    text = f"{HEAD} {sentence(0)} {sentence(1)} {huge} {sentence(3)} {sentence(4)}"
    c = clause(text)
    force_proposal(monkeypatch, capacity=10**6)
    model = WindowModel(script=lambda t: [choose(0)] if quote(0) in t else [])
    report, items = run([c], model, limit=300)
    item = items["c1"]
    units = clause_units(text)
    huge_index = next(i for i, (a, b) in enumerate(units) if "rất" in text[a:b])
    hugs = units[huge_index]
    assert (hugs[0], hugs[1]) in model.windows                               # it was tried alone
    assert all(not (s < hugs[1] and hugs[0] < e and (s, e) != hugs and (e - s) <= (hugs[1] - hugs[0]))
               for s, e in model.windows)                                    # and never cut
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["unit_too_long"]
    assert model.windows.count(hugs) == 1                    # proven too long once, not re-counted
    assert item.screening_windows_total - item.screening_windows_completed >= 1
    assert [r.issue_code for r in item.potential_risks] == ["tenant_obligation"]   # other leaves kept
    assert item.issue_explanation != NO_RISK_EXPLANATION
    assert item.reasoning_error_code == "input_token_budget"
    assert report.screening_status == "incomplete"


def test_a_clause_that_is_one_unit_too_long_has_one_unit_too_long_leaf():
    c = clause(f"{HEAD} Bên B " + "rất " * 200 + "phải thanh toán.")
    model = WindowModel()
    (item,) = run([c], model, limit=300)[0].items
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 0)
    assert item.screening_incomplete_reasons == ["unit_too_long"]
    assert item.reasoning_status == "deterministic_fallback"
    assert model.accepted == [] and item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION


# ---- overlap + dedup ------------------------------------------------------------------------

def test_a_risk_in_the_overlap_unit_is_chosen_twice_and_shown_once(monkeypatch):
    c = long_clause(3)
    force_proposal(monkeypatch, capacity_of_units=2)
    model = WindowModel(script=lambda t: [choose(1)] if quote(1) in t else [])
    report, items = run([c], model, limit=2048)
    item = items["c1"]
    assert len(model.accepted) == 2                          # windows (0,2) and (1,3) both saw unit 1
    assert [r.issue_code for r in item.potential_risks] == ["tenant_obligation"]
    assert item.screening_status == "complete" and item.screening_windows_total == 2


def test_different_risk_types_in_the_overlap_unit_are_both_kept(monkeypatch):
    c = long_clause(3)
    force_proposal(monkeypatch, capacity_of_units=2)

    def script(text):
        if quote(1) not in text:
            return []
        kind = "vague_term" if "số 0" in text else "responsibility_scope"
        return [choose(1, risk_type=kind)]

    (item,) = run([c], WindowModel(script=script), limit=2048)[0].items
    assert len(item.potential_risks) == 2


# ---- evidence must lie in the window being screened -------------------------------------------

@pytest.mark.parametrize("picked", ["other_window", "heading", "invented", "repeated", "related"])
def test_a_quote_outside_the_window_or_in_the_heading_or_not_unique_is_rejected(monkeypatch, picked):
    repeated = f"{HEAD} {sentence(0)} {sentence(1)} {sentence(2)} {sentence(3)} {sentence(0)}"
    c = clause(repeated if picked == "repeated" else f"{HEAD} {body(6)}")
    force_proposal(monkeypatch, capacity_of_units=2)

    def script(text):
        if picked == "other_window":                     # a unit the first window never contained
            return [choose(5)] if quote(0) in text else []
        if picked == "heading":
            return [{"issue_code": "tenant_obligation", "risk_type": "vague_term",
                     "focus_quote": "Nghĩa vụ chung", "related_quotes": []}] if quote(0) in text else []
        if picked == "invented":
            return [{"issue_code": "tenant_obligation", "risk_type": "vague_term",
                     "focus_quote": "một câu không có trong hợp đồng", "related_quotes": []}]
        if picked == "repeated":
            return [choose(0)] if quote(0) in text else []
        if quote(0) in text:                              # related quote from a far unit
            return [choose(0, risk_type="possible_conflict", related=[quote(5)])]
        return []

    report, items = run([c], WindowModel(script=script), limit=2048)
    item = items["c1"]
    assert item.potential_risks == []
    assert "items_rejected" in item.screening_incomplete_reasons
    assert item.screening_status == "incomplete" and "AI_RISK_ITEM_REJECTED" in item.review_flags
    assert item.screening_windows_completed == item.screening_windows_total    # the calls succeeded


# ---- failures keep what already worked ---------------------------------------------------------

def test_a_provider_failure_in_one_window_keeps_the_risks_of_the_others(monkeypatch):
    c = long_clause(6)
    force_proposal(monkeypatch, capacity_of_units=3)
    model = WindowModel(script=lambda t: [choose(0)] if quote(0) in t else [], fail_generate={2})
    report, items = run([c], model, limit=2048)
    item = items["c1"]
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["provider_error"]
    assert item.screening_windows_total == 3 and item.screening_windows_completed == 2
    assert [r.issue_code for r in item.potential_risks] == ["tenant_obligation"]
    assert item.reasoning_status == "gemini_partial_source_checked"
    assert "LEGAL_REASONING_FALLBACK" in item.review_flags and "LONG_CLAUSE_WINDOWED" in item.review_flags
    assert report.screening_coverage.incomplete_by_reason == {"provider_error": 1}


def test_budget_ending_in_the_middle_of_a_clause_leaves_unprocessed_leaves(monkeypatch):
    c1, c2 = long_clause(6, "c1"), long_clause(6, "c2")
    force_proposal(monkeypatch, capacity_of_units=3)
    model = WindowModel(script=lambda t: [choose(0)] if quote(0) in t else [])
    report, items = run([c1, c2], model, limit=2048, screening_limits=ScreeningLimits(max_requests=4))
    first, second = items["c1"], items["c2"]
    assert len(model.accepted) == 2                                    # 2 requests per window
    assert (first.screening_windows_total, first.screening_windows_completed) == (3, 2)
    assert first.screening_incomplete_reasons == ["budget_exhausted"]
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" in first.review_flags
    assert [r.issue_code for r in first.potential_risks] == ["tenant_obligation"]   # kept
    assert second.screening_incomplete_reasons == ["budget_exhausted"]
    assert second.screening_windows_total == 3 and second.screening_windows_completed == 0
    assert second.reasoning_status == "deterministic_only" and second.reasoning_request_count == 0
    assert report.screening_coverage.requests_used == 4 and report.screening_status == "incomplete"


def test_a_refused_split_parent_is_charged_to_requests_but_not_to_input(monkeypatch):
    c = long_clause(4)
    force_proposal(monkeypatch, capacity=10**6)
    model = WindowModel()
    report, _ = run([c], model, limit=250)
    cov = report.screening_coverage
    refused = len(model.windows) - len(model.accepted)
    assert refused >= 1 and cov.requests_used == refused + 2 * len(model.accepted)
    assert cov.input_tokens_used == sum(model.overhead + e - s for s, e in model.accepted)


# ---- conditions, negations and exceptions at a boundary -----------------------------------------

U0 = "Bên A được tăng giá thuê hàng năm."
U1 = "Trừ trường hợp hai bên có thỏa thuận khác bằng văn bản."
U2 = "Bên B phải thanh toán đúng hạn."
U3 = "Bên A không được tăng giá trong 12 tháng đầu."


def test_an_exception_next_to_the_boundary_is_seen_with_both_neighbours(monkeypatch):
    c = clause(f"{HEAD} {U0} {U1} {U2}")
    force_proposal(monkeypatch, capacity_of_units=2)
    seen = []

    def script(text):
        seen.append(text)
        if "tăng giá thuê" in text:
            return [{"issue_code": "price_change", "risk_type": "price_change",
                     "focus_quote": "tăng giá thuê", "related_quotes": [U1[:-1]]}]
        return []

    (item,) = run([c], WindowModel(script=script), limit=2048)[0].items
    assert U1 in seen[0] and U1 in seen[1]                   # the exception is in both windows
    assert item.screening_status == "complete"
    risk = item.potential_risks[0]
    assert any(U1[:-1] in span.source_text for span in risk.source_spans)    # shown with the risk


def test_a_qualifier_more_than_one_unit_away_is_not_visible_to_the_window(monkeypatch):
    # Documented limit of windowing (design 5.3): the related quote must lie in the same window.
    c = clause(f"{HEAD} {U0} {U1} {U2} {U3}")
    force_proposal(monkeypatch, capacity_of_units=2)

    def script(text):
        if "tăng giá thuê" in text:
            return [{"issue_code": "price_change", "risk_type": "possible_conflict",
                     "focus_quote": "tăng giá thuê", "related_quotes": ["không được tăng giá"]}]
        return []

    (item,) = run([c], WindowModel(script=script), limit=2048)[0].items
    assert not any(r.reason.endswith(ORIGIN_SENTENCE["ai"]) for r in item.potential_risks)
    assert "items_rejected" in item.screening_incomplete_reasons    # the far qualifier cannot be related


# ---- no topic --------------------------------------------------------------------------------

def test_a_long_clause_without_any_topic_is_still_screened_in_windows(monkeypatch):
    c = long_clause(8)
    force_proposal(monkeypatch, capacity_of_units=3)
    model = WindowModel(script=lambda t: [choose(4)] if quote(4) in t else [])
    report, items = run([c], model, limit=2048, generator=None)
    item = items["c1"]
    assert item.ai_issue_suggestions == [] and len(model.accepted) >= 3
    assert item.screening_status == "complete"
    assert [r.issue_code for r in item.potential_risks] == ["tenant_obligation"]


def test_the_long_clause_flag_does_not_depend_on_risks_or_status(monkeypatch):
    c = long_clause(6)
    force_proposal(monkeypatch, capacity_of_units=3)
    quiet = run([c], WindowModel(), limit=2048)[1]["c1"]
    failing = run([c], WindowModel(fail_generate={1, 2, 3}), limit=2048)[1]["c1"]
    risky = run([c], WindowModel(script=lambda t: [choose(0)] if quote(0) in t else []),
                limit=2048)[1]["c1"]
    for item in (quiet, failing, risky):
        assert "LONG_CLAUSE_WINDOWED" in item.review_flags and item.screening_windows_total > 1
    assert (quiet.screening_status, failing.screening_status) == ("complete", "incomplete")
    assert quiet.potential_risks == [] and risky.potential_risks


# ---- the real reasoner: what is really sent -----------------------------------------------------

def test_each_prompt_carries_only_its_window_and_the_heading_as_read_only_context():
    c = long_clause(60)
    empty = build_selection_prompt(c, [], [], window=SelectionWindow(0, 0))
    sdk = Sdk(count=lambda prompt: 500 + (len(prompt) - len(empty)), payload={"items": [], "legal_notes": []})
    service = MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=reasoner(sdk),
                                       screening_limits=ScreeningLimits(max_requests=200))
    report = service.review_clauses([c], contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    (item,) = report.items
    prompts = [call["contents"] for kind, call in sdk.seen if kind == "generate"]
    assert len(prompts) > 1 and item.screening_windows_total == len(prompts)
    units = clause_units(c.source_text)
    seen_units = set()
    for prompt in prompts:
        payload = json.loads(prompt.splitlines()[-1])
        text = " ".join(segment["text"] for segment in payload["source_segments"])
        assert payload["read_only_heading"] == HEAD
        assert text != c.source_text and HEAD not in text           # not the whole clause, no heading
        present = [i for i, (a, b) in enumerate(units) if c.source_text[a:b].strip() in text]
        assert present == list(range(present[0], present[-1] + 1))  # contiguous run of whole units
        seen_units.update(present)
    assert seen_units == set(range(len(units)))
    assert item.screening_status == "complete" and "LONG_CLAUSE_WINDOWED" in item.review_flags
    cov = report.screening_coverage
    assert cov.requests_used == item.reasoning_request_count <= cov.requests_limit


def test_window_prompt_slices_a_segment_instead_of_sending_it_whole():
    c = clause(f"{HEAD} {sentence(0)} {sentence(1)} {sentence(2)}")
    units = clause_units(c.source_text)
    window = SelectionWindow(units[1][0], units[1][1])
    payload = json.loads(build_selection_prompt(c, [], [], window=window).splitlines()[-1])
    (segment,) = payload["source_segments"]
    assert segment["text"] == sentence(1) and sentence(0) not in segment["text"]
    assert payload["read_only_heading"] == HEAD


def test_a_window_spanning_two_pages_sends_one_slice_per_page():
    c = clause(f"{HEAD} {sentence(0)} Bên B phải trả", "tiền thuê đúng hạn. " + sentence(2))
    units = clause_units(c.source_text)
    spanning = next(u for u in units if "\n" in c.source_text[u[0]:u[1]])
    payload = json.loads(build_selection_prompt(
        c, [], [], window=SelectionWindow(*spanning)).splitlines()[-1])
    assert [s["page"] for s in payload["source_segments"]] == [1, 2]
    assert [s["text"] for s in payload["source_segments"]] == ["Bên B phải trả", "tiền thuê đúng hạn."]


# ---- unit counts follow the real leaves ----------------------------------------------------------

def test_windows_counted_are_leaf_windows_not_covered_regions(monkeypatch):
    c = long_clause(5)
    force_proposal(monkeypatch, capacity_of_units=2)
    model = WindowModel()
    (item,) = run([c], model, limit=2048)[0].items
    assert item.screening_windows_total == len(model.accepted) == 4     # (0,2) (1,3) (2,4) (3,5)
    assert item.screening_windows_completed == 4
    total = sum(e - s for s, e in model.accepted)
    assert total > len(c.source_text) - len(HEAD)                       # overlap sent twice, counted as windows


def test_complete_needs_every_unit_inside_a_successful_leaf(monkeypatch):
    c = long_clause(6)
    force_proposal(monkeypatch, capacity_of_units=3)
    model = WindowModel(fail_generate={2})
    (item,) = run([c], model, limit=2048)[0].items
    assert item.screening_status == "incomplete"                        # a unit may be covered only by the failed leaf
    ok = covered_units(c, model.accepted)
    assert len(ok) < len(clause_units(c.source_text)) or item.screening_incomplete_reasons


# ---- title-only and one-sentence articles (forms from the repo's clause tests) -----------------

@pytest.mark.parametrize("text", [
    "Điều 3. Tiền nước", "Điều 6. Sửa chữa.", "Điều 4. Bên thuê phải trả tiền thuê đúng hạn.",
])
def test_an_article_with_no_body_is_screened_whole_as_one_window(text):
    model = WindowModel()
    (item,) = run([clause(text)], model, limit=2048)[0].items
    assert model.windows == [(0, len(text))]                 # nothing is excluded as a "title"
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 1)
    assert item.screening_status == "complete" and "LONG_CLAUSE_WINDOWED" not in item.review_flags


def test_a_title_line_with_a_body_screens_only_the_body_and_keeps_the_title_as_context():
    text = "Điều 1. Tiền đặt cọc\nBên thuê đặt cọc 2.000.000 đồng. Tiền cọc được hoàn khi trả phòng."
    model = WindowModel()
    (item,) = run([clause(text)], model, limit=2048)[0].items
    (start, end) = model.windows[0]
    assert text[:start].strip() == "Điều 1. Tiền đặt cọc" and end == len(text)
    assert item.screening_status == "complete"
