"""Task 10D: a quote is accepted only inside the selectable body of the window being screened.

The heading is context, never evidence. Binding stays exact: one place in the whole clause, one
hashed segment, no Unicode normalisation.
"""

import unicodedata

import pytest

from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services.contract_risk_presentation import SelectionWindow, default_window, title_end
from app.services.legal_reasoning_mvp import validate_risk_selection
from app.tests.ai.risk_report_invariants import make_clause

HEADING = "Điều 4. Chấm dứt hợp đồng."
FIRST = "Bên A được đơn phương chấm dứt hợp đồng bất cứ lúc nào."
SECOND = "Bên B phải trả phòng trong vòng 3 ngày kể từ ngày nhận thông báo."
THIRD = "Bên B được hoàn lại tiền cọc khi trả phòng."
TEXT = f"{HEADING} {FIRST} {SECOND} {THIRD}"


def one_clause(text=TEXT):
    return make_clause(text)


def candidate(focus, related=(), risk_type="discretion"):
    return RiskSelectionCandidate.model_validate({"items": [{
        "issue_code": "termination", "risk_type": risk_type,
        "focus_quote": focus, "related_quotes": list(related)}], "legal_notes": []})


def window_of(c, *sentences):
    """The selectable range covering the given consecutive sentences of the clause."""
    start = c.source_text.index(sentences[0])
    end = c.source_text.index(sentences[-1]) + len(sentences[-1])
    return SelectionWindow(start, end)


def run(c, cand, window):
    return validate_risk_selection(c, cand, [], selectable=window)


def test_the_default_window_is_the_body_after_the_title():
    c = one_clause()
    window = default_window(c.source_text)
    assert (window.start, window.end) == (title_end(c.source_text), len(c.source_text))
    assert c.source_text[:window.start].strip() == HEADING
    assert default_window("Bên A được vào phòng.").start == 0


def test_a_quote_inside_the_window_is_accepted_with_no_rejection():
    c = one_clause()
    result = run(c, candidate("bất cứ lúc nào"), window_of(c, FIRST, SECOND))
    assert [p.focus.exact_quote for p in result.picks] == ["bất cứ lúc nào"]
    assert result.rejected_items == 0 and result.rejections == []


def test_a_quote_that_exists_only_in_another_window_is_rejected():
    c = one_clause()
    result = run(c, candidate("hoàn lại tiền cọc"), window_of(c, FIRST, SECOND))
    assert result.picks == [] and result.rejected_items == 1
    assert result.rejections == ["quote_outside_window"]


def test_a_quote_from_the_heading_is_rejected_even_when_it_is_unique():
    c = one_clause()
    result = run(c, candidate("Chấm dứt hợp đồng"), default_window(c.source_text))
    assert result.picks == [] and result.rejections == ["quote_in_heading"]


def test_a_quote_repeated_in_the_whole_clause_is_rejected_even_if_once_in_the_window():
    text = f"{HEADING} Bên A giữ tiền cọc. {SECOND} Bên B nộp tiền cọc."
    c = one_clause(text)
    window = window_of(c, "Bên A giữ tiền cọc.")
    result = run(c, candidate("tiền cọc"), window)
    assert result.picks == [] and result.rejections == ["quote_unmatched_or_ambiguous"]


def test_a_valid_hashed_quote_outside_the_window_is_still_rejected():
    c = one_clause()
    window = window_of(c, THIRD)
    result = run(c, candidate("đơn phương chấm dứt hợp đồng"), window)    # unique, hashed, elsewhere
    assert result.picks == [] and result.rejections == ["quote_outside_window"]


def test_a_quote_that_starts_in_the_window_and_ends_outside_it_is_rejected():
    c = one_clause()
    window = window_of(c, FIRST)
    straddling = "lúc nào. Bên B"
    result = run(c, candidate(straddling), window)
    assert result.picks == [] and result.rejected_items == 1


def test_a_related_quote_outside_the_window_rejects_the_item():
    c = one_clause()
    result = run(c, candidate("bất cứ lúc nào", related=["hoàn lại tiền cọc"],
                              risk_type="possible_conflict"), window_of(c, FIRST, SECOND))
    assert result.picks == [] and result.rejections == ["quote_outside_window"]


def test_a_related_quote_inside_the_window_is_kept():
    c = one_clause()
    result = run(c, candidate("bất cứ lúc nào", related=["trong vòng 3 ngày"],
                              risk_type="possible_conflict"), window_of(c, FIRST, SECOND))
    assert len(result.picks) == 1 and len(result.picks[0].related) == 1


def test_an_empty_window_accepts_nothing():
    c = one_clause()
    assert validate_risk_selection(c, candidate("bất cứ lúc nào"), [],
                                   selectable=SelectionWindow(0, 0)).rejections == ["quote_outside_window"]


def test_a_quote_without_a_segment_hash_is_rejected():
    c = one_clause()
    segment = c.source_segments[0].model_copy(update={"source_sha256": None})
    unhashed = c.model_copy(update={"source_segments": [segment]})
    result = run(unhashed, candidate("bất cứ lúc nào"), window_of(unhashed, FIRST))
    assert result.picks == [] and result.rejections == ["quote_source_hash_missing"]


def test_a_quote_in_another_unicode_form_does_not_match():
    c = one_clause()
    decomposed = unicodedata.normalize("NFD", "bất cứ lúc nào")
    assert decomposed != "bất cứ lúc nào"
    result = run(c, candidate(decomposed), window_of(c, FIRST))
    assert result.picks == [] and result.rejections == ["quote_unmatched_or_ambiguous"]


def test_a_quote_with_edge_whitespace_is_rejected():
    c = one_clause()
    result = run(c, candidate(" bất cứ lúc nào"), window_of(c, FIRST))
    assert result.picks == [] and result.rejections == ["quote_has_edge_whitespace"]


def test_a_quote_not_in_the_clause_is_rejected_as_unmatched():
    c = one_clause()
    result = run(c, candidate("một câu không có trong hợp đồng"), window_of(c, FIRST))
    assert result.rejections == ["quote_unmatched_or_ambiguous"]


def test_each_rejected_item_leaves_one_reason_in_order_and_valid_items_survive():
    c = one_clause()
    cand = RiskSelectionCandidate.model_validate({"items": [
        {"issue_code": "termination", "risk_type": "discretion", "focus_quote": "hoàn lại tiền cọc",
         "related_quotes": []},
        {"issue_code": "termination", "risk_type": "discretion", "focus_quote": "bất cứ lúc nào",
         "related_quotes": []},
        {"issue_code": "termination", "risk_type": "vague_term", "focus_quote": "Chấm dứt hợp đồng",
         "related_quotes": []},
    ], "legal_notes": []})
    result = run(c, cand, window_of(c, FIRST, SECOND))
    assert [p.focus.exact_quote for p in result.picks] == ["bất cứ lúc nào"]
    assert result.rejected_items == 2
    assert result.rejections == ["quote_outside_window", "quote_in_heading"]


def test_a_quote_on_another_page_follows_the_same_rules():
    c = make_clause(f"{HEADING} {FIRST}", SECOND, THIRD)
    window = window_of(c, SECOND)
    assert len(run(c, candidate("trong vòng 3 ngày"), window).picks) == 1
    assert run(c, candidate("bất cứ lúc nào"), window).rejections == ["quote_outside_window"]
    assert run(c, candidate("hoàn lại tiền cọc"), window).rejections == ["quote_outside_window"]


def test_without_a_window_nothing_changes():
    c = one_clause()
    result = validate_risk_selection(c, candidate("Chấm dứt hợp đồng"), [])
    assert len(result.picks) == 1 and result.rejections == []     # legacy callers keep today's behaviour


@pytest.mark.parametrize("bad", [(5, 3), (-1, 4)])
def test_a_malformed_window_is_refused(bad):
    with pytest.raises(ValueError):
        SelectionWindow(*bad)
