"""W1-T3: quotes and uncertainty in a clause made of MANY OCR blocks (segments).

Two facts established offline on origin/dev 51ea372 (plan hypothesis: "a quote crossing two blocks may be produced and then rejected by
_check_links"):

1. NOT confirmed. The AI core binds a quote to exactly ONE segment (_bind_exact), so a quote that crosses two blocks is rejected there and can
   never become a finding; and the parent's _check_links accepts a finding quote only when it lies inside ONE segment slice, so a forged
   cross-segment quote is refused too ("finding_link"). The two layers agree, and neither stitches text across a gap.
2. CONFIRMED regression of PR #11: a quote could only be bound in segment index 0..7 (SemanticSourceQuote.segment_index <= 7 and
   MAX_PICK_SEGMENT_INDEX = 7) while a clause may now have up to MAX_SEGMENTS = 50 segments (one per OCR line/bullet). A risk written in the 9th or a
   later bullet was dropped as an unmatched quote and its clause reported incomplete. The bound now follows MAX_SEGMENTS.
All text is synthetic.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.schemas.contract_risk_selection import RiskSelectionCandidate, RiskSelectionItem
from app.schemas.coverage import MAX_SEGMENTS
from app.services import clause_screening
from app.services import mvp_contract_review as review_module
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.contract_risk_presentation import MAX_RISKS
from app.services.coverage_validation import CoverageInvalid
from app.services.legal_reasoning_mvp import MAX_PICK_SEGMENT_INDEX, validate_risk_selection
from app.tests import coverage_fixtures as fixtures
from app.tests.coverage_fixtures import RISKS, PerfectModel, make_extraction
from app.tests.test_coverage_validation import CONTINUATION, check, prepared

RISKY = RISKS["deposit"][1]            # "Bên A không hoàn lại tiền cọc trong bất kỳ trường hợp nào."


def deposit_item(quote):
    return RiskSelectionCandidate(items=[RiskSelectionItem(issue_code="deposit", risk_type="deposit_terms", focus_quote=quote)])


def bulleted_article(position, total=15):
    """Article 1 as one OCR block per bullet; the risky bullet is the `position`-th block after the heading."""
    lines = ["HỢP ĐỒNG THUÊ PHÒNG TRỌ", "Điều 1. Đặt cọc"] + [f"- Mục {i}: Bên B giữ gìn phòng sạch sẽ." for i in range(1, total + 1)]
    lines[1 + position] = f"- {RISKY}"
    return [lines]


def test_the_pick_bounds_follow_the_ledger_segment_limit():
    from app.integrations.ai.gemini_semantic_query_planner import SemanticSourceQuote

    assert MAX_PICK_SEGMENT_INDEX == MAX_SEGMENTS - 1
    assert SemanticSourceQuote.model_fields["segment_index"].metadata[1].le == MAX_SEGMENTS - 1


@pytest.mark.parametrize("position", [1, 7, 8, 9, 14, 30, 49])
def test_a_risk_in_any_bullet_of_a_long_article_binds_to_its_own_segment(position):
    pages = bulleted_article(position, total=max(15, position + 1))
    clause = extract_contract_clauses(make_extraction(pages))[0]
    index = next(i for i, s in enumerate(clause.source_segments) if RISKY in s.source_text)
    result = validate_risk_selection(clause, deposit_item(RISKY), [])
    assert index == position and len(result.picks) == 1            # was: 0 picks from index 8 up
    assert result.picks[0].focus.segment_index == index


def test_a_quote_that_is_not_in_any_segment_is_still_refused():
    clause = extract_contract_clauses(make_extraction(bulleted_article(9)))[0]
    assert validate_risk_selection(clause, deposit_item("Bên A giữ lại toàn bộ tiền cọc khi trả phòng."), []).picks == []


def test_a_quote_crossing_two_blocks_is_refused_by_the_ai_core():
    """A sentence OCR wrapped onto two lines: each block alone does not contain the sentence, and the core never stitches blocks together."""
    first, second = RISKY[:30], RISKY[31:]
    lines = ["HỢP ĐỒNG", "Điều 1. Đặt cọc", f"- {first}", second, "- Mục 3: Bên B giữ gìn phòng sạch sẽ."]
    clause = extract_contract_clauses(make_extraction([lines]))[0]
    assert len(clause.source_segments) >= 4
    assert validate_risk_selection(clause, deposit_item(RISKY), []).picks == []


def test_the_whole_review_accepts_a_risk_in_the_tenth_bullet_and_the_ledger_validates(tmp_path):
    run, draft, quotes = prepared(tmp_path, bulleted_article(10), reasoner=True)
    entry = next(e for e in draft.entries if e.article_number == 1)
    assert len(entry.segments) > 8
    assert entry.outcome == "risk_accepted" and entry.completion == "complete" and entry.incomplete_reasons == []
    assert len(quotes) == 1 and RISKY in quotes[0].text
    check(run, draft, quotes)                                      # was: the item was rejected -> incomplete clause, no finding


# ---- the parent never accepts a quote stitched across segments ------------------------------------------------------------------------
def test_a_forged_quote_that_crosses_two_segments_is_refused_by_the_parent(tmp_path):
    run, draft, quotes = prepared(tmp_path, bulleted_article(3), reasoner=True)
    check(run, draft, quotes)
    page = run.pages[1]
    cut = page.index(RISKY)
    crossing = page[cut - 12:cut] + " " + RISKY[:20]                # tail of the previous bullet + head of the risky one: contiguous page text
    assert RISKY[:20] in crossing and crossing not in RISKY
    forged = [SimpleNamespace(text=crossing, page=quotes[0].page)]
    with pytest.raises(CoverageInvalid) as caught:
        check(run, draft, forged)
    assert caught.value.code == "finding_link"


# ---- uncertainty on page 2 of a clause that spans two pages ---------------------------------------------------------------------------
def test_uncertainty_on_the_second_page_of_a_cross_page_clause_marks_every_clause_on_that_page(tmp_path):
    run, draft, quotes = prepared(tmp_path, CONTINUATION, reasoner=False, uncertain=(1, 0, 10, 16))   # page 2, block 0, in the middle: an uncertain EDGE would (correctly) keep the pages from being joined
    assert run.uncertain_pages == (2,) and draft.extraction.uncertain_spans == 1
    by_article = {e.article_number: e for e in draft.entries}
    assert len(by_article[2].segments) == 2 and {s.page for s in by_article[2].segments} == {1, 2}
    assert by_article[2].source == "ocr_uncertain" and by_article[3].source == "ocr_uncertain"
    assert by_article[1].source == "clear"                          # page 1 only: not an uncertain page
    check(run, draft, quotes)


# ---- what the finding quotes: one segment, never joined text ---------------------------------------------------------------------------
def test_a_single_block_clause_keeps_the_whole_clause_as_its_quote_and_a_multi_block_clause_quotes_the_risky_bullet(tmp_path):
    from app.tests.coverage_fixtures import run_case

    single = run_case(tmp_path / "single", [["HỢP ĐỒNG", f"Điều 1. Đặt cọc\n{RISKY}"]], reasoner=True)
    finding = single.bridged.candidate["findings"][0]
    assert finding["quote_candidate_text"] == single.clauses[0].source_text
    multi = run_case(tmp_path / "multi", bulleted_article(5), reasoner=True)
    finding = multi.bridged.candidate["findings"][0]
    assert finding["quote_candidate_text"] == f"- {RISKY}" and finding["quote_candidate_page"] == 1
    assert any("một phần" in text for text in finding["limitations"])        # labelled as a partial quote, never presented as the whole clause


# ---- a risk that cannot be shown is never reported as "no risk, complete" ------------------------------------------------------------------
def test_a_risk_whose_source_needs_too_many_spans_makes_the_clause_incomplete(tmp_path):
    """One long sentence wrapped over 12 OCR lines (no sentence end until the last): its display unit needs 13 spans, a risk can list 8."""
    wrapped = [f"Bên B đồng ý rằng điều kiện số {i} của việc sử dụng phòng" for i in range(11)] + [RISKY, "theo thỏa thuận này."]
    run, draft, quotes = prepared(tmp_path, [["HỢP ĐỒNG THUÊ PHÒNG TRỌ", "Điều 1. Đặt cọc", *wrapped]], reasoner=True)
    entry = draft.entries[0]
    assert len(entry.segments) > 8
    assert entry.completion == "incomplete" and "items_rejected" in entry.incomplete_reasons       # was: complete / no_risk_selected
    assert entry.outcome != "no_risk_selected"
    check(run, draft, quotes)

# ---- the risk cap (MAX_RISKS = 8) is not a way to lose a risk silently (PR #16 review) ---------------------------------------------------
def distinct_deposit_clause(count):
    """Article 1 with `count` distinct deposit sentences, one OCR block each; a fake model that screens two sentences per window, so the
    AI core really sends more than MAX_RISKS distinct, valid picks to the renderer."""
    return [f"Bên A không hoàn lại tiền cọc trong trường hợp thứ {number}." for number in range(count)]


class TwoPerWindow(PerfectModel):
    def generate_selection(self, clause, suggested_topics, references, *, window=None, admit=None, input_limit=None):
        text = clause.source_text
        low, high = (window.start, window.end) if window else (0, len(text))
        found = [s for s in distinct_deposit_clause(20) if low <= text.find(s) and 0 <= text.find(s) and text.find(s) + len(s) <= high]
        items = [RiskSelectionItem(issue_code="deposit", risk_type="deposit_terms", focus_quote=s) for s in found[:4]]
        return RiskSelectionResult(candidate=RiskSelectionCandidate(items=items, legal_notes=[]), input_tokens=100, output_tokens=40,
                                   request_count=2)


def run_with_distinct_risks(tmp_path, monkeypatch, count):
    seen = []
    real = review_module.render_clause

    def spy(clause, picks, clauses, **kw):
        rendered = real(clause, picks, clauses, **kw)
        seen.append((rendered, kw["screening_complete"]))
        return rendered

    monkeypatch.setattr(review_module, "render_clause", spy)
    monkeypatch.setattr(fixtures, "PerfectModel", TwoPerWindow)
    monkeypatch.setattr(clause_screening, "proposal_capacity", lambda *a, **k: 60)      # a small window budget: several windows per clause
    pages = [["HỢP ĐỒNG THUÊ PHÒNG TRỌ", "Điều 1. Đặt cọc", *distinct_deposit_clause(count)]]
    run, draft, quotes = prepared(tmp_path, pages, reasoner=True)
    return run, draft, quotes, seen


@pytest.mark.parametrize("count", [8, 9])
def test_the_renderer_receives_every_distinct_pick_and_only_the_ninth_is_dropped_by_the_cap(tmp_path, monkeypatch, count):
    _, _, _, seen = run_with_distinct_risks(tmp_path, monkeypatch, count)
    rendered = seen[0][0]                                                               # article 1 (the only clause)
    assert len(rendered.traces) + len(rendered.dropped) == count                        # all picks reached the renderer, none lost earlier
    assert len(rendered.traces) == min(count, MAX_RISKS)
    assert [d.reason for d in rendered.dropped] == (["risk_cap"] if count > MAX_RISKS else [])


def test_eight_accepted_risks_stay_a_complete_screening_in_the_ai_core(tmp_path, monkeypatch):
    run, draft, quotes, seen = run_with_distinct_risks(tmp_path, monkeypatch, MAX_RISKS)
    assert seen[0][1] is True and not seen[0][0].dropped
    assert run.report.items[0].screening_status == "complete" and run.report.items[0].screening_incomplete_reasons == []
    assert "items_rejected" not in draft.entries[0].incomplete_reasons      # (the bridge may add presentation_excluded: a different, existing rule)
    check(run, draft, quotes)


def test_nine_accepted_risks_are_never_reported_as_completely_screened(tmp_path, monkeypatch):
    """The ninth genuine risk is dropped by the cap. The clause must say so instead of staying "complete" (was: complete, no reason)."""
    run, draft, quotes, seen = run_with_distinct_risks(tmp_path, monkeypatch, MAX_RISKS + 1)
    assert [d.reason for d in seen[0][0].dropped] == ["risk_cap"] and seen[-1][1] is False      # re-rendered as incomplete
    item = run.report.items[0]
    assert item.screening_status == "incomplete" and "items_rejected" in item.screening_incomplete_reasons
    assert len(item.potential_risks) == MAX_RISKS                                       # the eight shown risks are unchanged
    entry = draft.entries[0]
    assert entry.completion == "incomplete" and "items_rejected" in entry.incomplete_reasons
    assert entry.outcome == "risk_accepted"                                             # a shown risk is still a finding, not "not screened"
    check(run, draft, quotes)                                                           # the parent ledger accepts the incomplete state
