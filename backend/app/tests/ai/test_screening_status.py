"""Task 10B: the service assigns screening status and reasons from what really happened.

Renderer tests go through ``render_clause``; service tests go through the real
``MvpContractReviewService`` with scripted reasoners. No network, no Gemini.
"""

import pytest

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError
from app.services import contract_risk_presentation as presentation
from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    INCOMPLETE_SCREENING_NOTE,
    NO_RISK_EXPLANATION,
    RiskPick,
    has_selectable_text,
    render_clause,
)
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    make_clause,
    quote_in,
    rendered_view,
)
from app.tests.ai.test_risk_selection_report import (
    FakeReasoner,
    choice,
    clause,
    picked,
    review,
)

TEXT = "Điều 6. Phòng ở. Bên thuê không được tự ý sửa chữa kết cấu phòng."
BASE = "Điều khoản có 1 điểm nên kiểm tra trước khi ký: Trách nhiệm hoặc phạm vi."


def _pick(c):
    return RiskPick("repair", "responsibility_scope", quote_in(c, "tự ý sửa chữa"), (), "keyword")


# ---- renderer ----------------------------------------------------------------------------

def test_incomplete_with_risks_appends_the_fixed_note():
    c = make_clause(TEXT)
    rendered = render_clause(c, [_pick(c)], [c], screening_complete=False)
    assert rendered.issue_explanation.endswith(" " + INCOMPLETE_SCREENING_NOTE)
    assert rendered.issue_explanation.startswith("Điều khoản có 1 điểm nên kiểm tra trước khi ký: ")
    assert len(rendered.potential_risks) == 1


def test_complete_with_risks_has_no_note():
    c = make_clause(TEXT)
    rendered = render_clause(c, [_pick(c)], [c], screening_complete=True)
    assert INCOMPLETE_SCREENING_NOTE not in rendered.issue_explanation


@pytest.mark.parametrize(("complete", "expected"), [
    (True, NO_RISK_EXPLANATION), (False, INCOMPLETE_NO_RISK_EXPLANATION),
])
def test_no_risk_sentence_follows_the_screening_status(complete, expected):
    c = make_clause(TEXT)
    rendered = render_clause(c, [], [c], screening_complete=complete)
    assert rendered.issue_explanation == expected
    assert rendered.screening_complete is complete


def test_new_fixed_sentences_are_neutral_distinct_and_never_claim_safety():
    sentences = [NO_RISK_EXPLANATION, INCOMPLETE_SCREENING_NOTE, INCOMPLETE_NO_RISK_EXPLANATION]
    assert len(set(sentences)) == 3
    for text in (INCOMPLETE_SCREENING_NOTE, INCOMPLETE_NO_RISK_EXPLANATION):
        assert "{" not in text and "chưa" in text
        for banned in ("an toàn", "không có rủi ro", "đã kiểm tra đầy đủ", "hợp lệ"):
            assert banned not in text.casefold()


def test_closed_vocabulary_rejects_the_no_risk_sentence_on_an_incomplete_clause():
    c = make_clause(TEXT)
    complete_view = rendered_view(c, render_clause(c, [], [c], screening_complete=True))
    wrong = rendered_view(c, render_clause(c, [], [c], screening_complete=False))
    wrong.issue_explanation = NO_RISK_EXPLANATION
    assert_closed_vocabulary(complete_view, [c])
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(wrong, [c])


def test_closed_vocabulary_accepts_the_incomplete_sentences_only_when_incomplete():
    c = make_clause(TEXT)
    for pick_list in ([], [_pick(c)]):
        view = rendered_view(c, render_clause(c, pick_list, [c], screening_complete=False))
        assert_closed_vocabulary(view, [c])
        swapped = rendered_view(c, render_clause(c, pick_list, [c], screening_complete=True))
        swapped.screening_status = "incomplete"   # a complete-sentence on an incomplete clause
        with pytest.raises(AssertionError):
            assert_closed_vocabulary(swapped, [c])


# ---- selectable body ---------------------------------------------------------------------

def test_has_selectable_text():
    assert has_selectable_text("Điều 6. Phòng ở. Bên thuê giữ gìn phòng.")
    assert has_selectable_text("Bên thuê giữ gìn phòng.")
    assert not has_selectable_text("")
    assert not has_selectable_text("  \n ")


def test_a_title_that_leaves_no_body_is_not_selectable(monkeypatch):
    text = "Điều 6. Sửa chữa."
    monkeypatch.setattr(presentation, "title_end", lambda _text: len(text))
    assert not presentation.has_selectable_text(text)


# ---- service: reasons ---------------------------------------------------------------------

def _only(report):
    (item,) = report.items
    return item


def test_no_reasoner_is_incomplete_with_its_reason_and_never_not_recorded():
    item = _only(review([clause(TEXT)], {"c1": ["repair"]}))
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["no_reasoner"]
    assert (item.screening_windows_total, item.screening_windows_completed) == (0, 0)
    assert INCOMPLETE_SCREENING_NOTE in item.issue_explanation
    assert NO_RISK_EXPLANATION != item.issue_explanation


def test_no_reasoner_and_no_risk_uses_the_incomplete_no_risk_sentence():
    item = _only(review([clause("Điều 4. Phòng. Bên A cho Bên B thuê phòng số 5.")]))
    assert item.potential_risks == []
    assert item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION


def test_source_blocked_clause_is_incomplete_and_not_sent_to_the_model():
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="b").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    reasoner = FakeReasoner()
    item = _only(review([blocked], {"b": ["electricity"]}, reasoner))
    assert reasoner.calls == []
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["source_blocked"]
    assert item.issue_explanation != NO_RISK_EXPLANATION


def test_blocked_clause_without_reasoner_lists_every_reason():
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="b").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    item = _only(review([blocked], {"b": ["electricity"]}))
    assert item.screening_incomplete_reasons == ["source_blocked", "no_reasoner"]


@pytest.mark.parametrize("code", ["provider_timeout", "provider_invalid_response",
                                  "generation_not_complete"])
def test_provider_failure_is_incomplete_and_the_fallback_is_never_complete(code):
    reasoner = FakeReasoner({"c1": GeminiReasoningError(code, request_count=1)})
    item = _only(review([clause(TEXT)], {"c1": ["repair"]}, reasoner))
    assert item.reasoning_status == "deterministic_fallback"
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["provider_error"]
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 0)
    assert len(item.potential_risks) == 1                      # keyword risk survives, still incomplete
    assert INCOMPLETE_SCREENING_NOTE in item.issue_explanation


def test_invalid_candidate_shape_is_treated_as_a_provider_error():
    class Broken:
        def generate_selection(self, *_args, **_kwargs):
            raise ValueError("bad candidate")

    item = _only(review([clause(TEXT)], {"c1": ["repair"]}, Broken()))
    assert item.reasoning_status == "deterministic_fallback"
    assert item.screening_incomplete_reasons == ["provider_error"]


def test_rejected_item_keeps_valid_items_and_is_incomplete():
    c = clause("Tiền đặt cọc được hoàn trả khi trả phòng. Bên A giữ cọc nếu chậm.")
    reasoner = FakeReasoner({"c1": picked(
        choice("một câu không có trong hợp đồng", "deposit_terms", "deposit"),
        choice("giữ cọc nếu chậm", "deposit_terms", "deposit"),
    )})
    item = _only(review([c], {"c1": ["deposit"]}, reasoner))
    assert item.screening_status == "incomplete"
    assert item.screening_incomplete_reasons == ["items_rejected"]
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 1)
    (risk,) = item.potential_risks
    assert "giữ cọc nếu chậm" in risk.description          # the valid item is kept
    assert INCOMPLETE_SCREENING_NOTE in item.issue_explanation


def test_rejected_item_with_no_surviving_risk_is_not_a_no_risk_claim():
    reasoner = FakeReasoner({"c1": picked(choice("một câu không có trong hợp đồng",
                                                 "deposit_terms", "deposit"))})
    item = _only(review([clause("Bên B giữ gìn phòng sạch sẽ.")], {"c1": ["deposit"]}, reasoner))
    assert item.potential_risks == []
    assert item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION


def test_valid_screening_is_complete_even_with_no_risk():
    reasoner = FakeReasoner({"c1": picked()})
    item = _only(review([clause("Bên B giữ gìn phòng sạch sẽ.")], {"c1": ["deposit"]}, reasoner))
    assert item.screening_status == "complete"
    assert item.screening_incomplete_reasons == []
    assert (item.screening_windows_total, item.screening_windows_completed) == (1, 1)
    assert item.issue_explanation == NO_RISK_EXPLANATION


def test_valid_screening_with_a_risk_is_complete_without_the_note():
    reasoner = FakeReasoner({"c1": picked(choice("tự ý sửa chữa", "responsibility_scope", "repair"))})
    item = _only(review([clause(TEXT)], {"c1": ["repair"]}, reasoner))
    assert item.screening_status == "complete"
    assert INCOMPLETE_SCREENING_NOTE not in item.issue_explanation
    assert len(item.potential_risks) == 1


def test_rejected_legal_note_only_flags_and_does_not_make_screening_incomplete():
    note = {"reference_index": 0, "exact_quote": "một đoạn không có trong tài liệu tham khảo"}
    reasoner = FakeReasoner({"c1": picked(
        choice("tự ý sửa chữa", "responsibility_scope", "repair"), notes=[note])})
    item = _only(review([clause(TEXT)], {"c1": ["repair"]}, reasoner))
    assert item.screening_status == "complete"
    assert "LEGAL_NOTE_REJECTED" in item.review_flags
    assert item.reasoning_status == "gemini_partial_source_checked"   # unchanged enum mapping


def test_clause_left_out_by_the_report_budget_is_incomplete_budget_exhausted():
    clauses = [clause("Tiền điện tính theo công tơ.", clause_id=f"n{i}") for i in range(4)]
    reasoner = FakeReasoner()
    report = review(clauses, {c.clause_id: ["electricity"] for c in clauses}, reasoner,
                    screening_limits=ScreeningLimits(max_requests=6))
    by_id = {item.clause_id: item for item in report.items}
    assert by_id["n3"].screening_status == "incomplete"
    assert by_id["n3"].screening_incomplete_reasons == ["budget_exhausted"]
    assert all(by_id[f"n{i}"].screening_status == "complete" for i in range(3))


def test_clause_without_selectable_text_is_never_complete(monkeypatch):
    text = "Điều 6. Sửa chữa."
    monkeypatch.setattr(presentation, "title_end", lambda _text: len(text))
    reasoner = FakeReasoner({"c1": picked()})
    item = _only(review([clause(text)], {"c1": ["repair"]}, reasoner))
    assert item.screening_status == "incomplete"
    assert "no_selectable_text" in item.screening_incomplete_reasons
    assert NO_RISK_EXPLANATION not in item.issue_explanation
    assert INCOMPLETE_SCREENING_NOTE in item.issue_explanation or         item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION


def test_status_is_independent_of_the_risk_list():
    complete_with_risk = _only(review(
        [clause(TEXT)], {"c1": ["repair"]},
        FakeReasoner({"c1": picked(choice("tự ý sửa chữa", "responsibility_scope", "repair"))})))
    incomplete_no_risk = _only(review([clause("Điều 4. Phòng. Bên A cho Bên B thuê phòng số 5.")]))
    assert (complete_with_risk.screening_status, bool(complete_with_risk.potential_risks)) == ("complete", True)
    assert (incomplete_no_risk.screening_status, bool(incomplete_no_risk.potential_risks)) == ("incomplete", False)


def test_no_new_item_is_left_as_not_recorded():
    clauses = [clause(TEXT, clause_id="a"), clause("Tiền điện tính theo công tơ.", clause_id="b")]
    for reasoner in (None, FakeReasoner({"a": GeminiReasoningError("provider_timeout", request_count=1)})):
        report = review(clauses, {"a": ["repair"], "b": ["electricity"]}, reasoner)
        assert all("not_recorded" not in item.screening_incomplete_reasons for item in report.items)
