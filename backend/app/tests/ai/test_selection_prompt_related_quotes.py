"""The selection prompt tells Gemini where a condition belongs (focus_quote vs related_quotes).

These tests check the INSTRUCTION text, the unchanged validator, and the service outcome for each shape
of answer, with fakes only. Whether Gemini actually follows the instruction is UNVERIFIED until a live
evaluation: nothing here calls a model.
"""

from __future__ import annotations

import pytest

from app.integrations.ai.gemini_legal_reasoning import build_selection_prompt
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services.clause_screening import unit_cost
from app.services.legal_reasoning_mvp import validate_risk_selection
from app.tests.ai.risk_report_invariants import make_clause
from app.tests.ai.test_gemini_risk_selection import clause as prompt_clause

# Size of the instruction text (everything before the one-line JSON data) of the prompt BEFORE this
# change, measured with the repository's own deterministic estimate unit_cost = ceil(UTF-8 bytes / 4).
OLD_INSTRUCTION_TOKEN_ESTIMATE = 613
MAX_EXTRA_TOKENS = 60

ONE_SENTENCE = "Điều 1. Hoàn cọc\nBên cho thuê hoàn trả tiền đặt cọc cho Bên thuê sau khi trừ các khoản bồi thường thiệt hại."
TWO_SENTENCES = ("Điều 1. Hoàn cọc\nBên cho thuê hoàn trả tiền đặt cọc cho Bên thuê. "
                 "Việc hoàn trả chỉ thực hiện sau khi trừ các khoản bồi thường thiệt hại.")


def instruction() -> str:
    prompt = build_selection_prompt(prompt_clause(), ["deposit"], [])
    return prompt[:prompt.rindex("\n") + 1]


def candidate(focus, related=(), risk_type="deposit_terms"):
    return RiskSelectionCandidate.model_validate({"items": [{
        "issue_code": "deposit", "risk_type": risk_type, "focus_quote": focus,
        "related_quotes": list(related)}], "legal_notes": []})


def outcome(text, focus, related=(), risk_type="deposit_terms"):
    result = validate_risk_selection(make_clause(text), candidate(focus, related, risk_type), [])
    return ("ACCEPTED", len(result.picks)) if result.picks else ("REJECTED", result.rejections)


# ---- the instruction text ------------------------------------------------------------------------

def test_the_instruction_separates_same_sentence_from_other_sentence_conditions():
    text = instruction()
    assert "in a different sentence than focus_quote" in text            # related only for other sentences
    assert "the whole sentence containing focus_quote is shown anyway" in text
    assert "leave related_quotes empty" in text                          # same-sentence: nothing to list
    assert "shortest" not in text                                        # no longer pushes to cut the condition


def test_the_instruction_still_protects_conditions_exceptions_and_negations():
    text = instruction()
    assert text.count("condition, negation or exception") >= 2
    assert "keeping any condition, negation or exception that changes its meaning" in text
    assert "verbatim" in text and "states the concern" in text


def test_the_other_instructions_are_untouched():
    text = instruction()
    for fragment in (
        "legal_notes: only verbatim quotes of a supplied reference excerpt, by reference_index.",
        "read_only_heading, when present, is the article title: context only, never the place to copy a quote from.",
        "If nothing in the clause deserves a question, return items: [].",
        "Every field is either an enum value or a quote copied character for character",
    ):
        assert fragment in text


def test_the_prompt_grew_by_at_most_60_estimated_tokens():
    growth = unit_cost(instruction()) - OLD_INSTRUCTION_TOKEN_ESTIMATE
    assert 0 <= growth <= MAX_EXTRA_TOKENS, growth


# ---- the validator is unchanged: what the instruction asks for is accepted, what it forbids is not ---

def test_one_sentence_clause_condition_in_the_same_sentence_with_empty_related_is_accepted():
    assert outcome(ONE_SENTENCE, "hoàn trả tiền đặt cọc cho Bên thuê") == ("ACCEPTED", 1)
    assert outcome(ONE_SENTENCE, "hoàn trả tiền đặt cọc cho Bên thuê sau khi trừ các khoản bồi thường thiệt hại") == (
        "ACCEPTED", 1)                                                    # a focus that carries the condition


def test_one_sentence_clause_with_the_same_sentence_condition_in_related_is_still_rejected():
    assert outcome(ONE_SENTENCE, "hoàn trả tiền đặt cọc",
                   ["sau khi trừ các khoản bồi thường thiệt hại."]) == ("REJECTED", ["item_structure_invalid"])


def test_multi_sentence_clause_with_the_condition_in_another_sentence_keeps_related_quotes():
    assert outcome(TWO_SENTENCES, "hoàn trả tiền đặt cọc cho Bên thuê",
                   ["chỉ thực hiện sau khi trừ các khoản bồi thường thiệt hại"]) == ("ACCEPTED", 1)


def test_possible_conflict_still_requires_a_related_quote_in_another_sentence():
    assert outcome(TWO_SENTENCES, "hoàn trả tiền đặt cọc cho Bên thuê", [], "possible_conflict") == (
        "REJECTED", ["item_structure_invalid"])
    assert outcome(TWO_SENTENCES, "hoàn trả tiền đặt cọc cho Bên thuê",
                   ["chỉ thực hiện sau khi trừ các khoản bồi thường thiệt hại"], "possible_conflict") == (
        "ACCEPTED", 1)
    assert outcome(ONE_SENTENCE, "hoàn trả tiền đặt cọc",
                   ["sau khi trừ các khoản bồi thường thiệt hại."], "possible_conflict") == (
        "REJECTED", ["item_structure_invalid"])


@pytest.mark.parametrize("focus", [
    "hoàn trả tiền đặt cọc ... sau khi trừ",              # two phrases joined to carry the condition
    "hoàn trả tiền đặt cọc cho Bên thuê, sau khi trừ các khoản bồi thường",   # punctuation that is not in the source
    "Hoàn trả tiền đặt cọc",                                # case changed
    "hoàn trả tiền đặt cọc cho bên thuê",                   # a word's case changed
])
def test_a_focus_quote_that_was_edited_or_joined_is_still_rejected(focus):
    assert outcome(ONE_SENTENCE, focus)[0] == "REJECTED"


def test_a_quote_must_still_be_verbatim_and_unique():
    repeated = "Điều 1. Hoàn cọc\nBên thuê đặt cọc. Bên cho thuê hoàn trả tiền đặt cọc cho Bên thuê."
    assert outcome(repeated, "đặt cọc") == ("REJECTED", ["quote_unmatched_or_ambiguous"])   # occurs twice
    assert outcome(ONE_SENTENCE, "một cụm không có trong hợp đồng") == (
        "REJECTED", ["quote_unmatched_or_ambiguous"])
    assert outcome(ONE_SENTENCE, "hoàn trả tiền đặt cọc")[0] == "ACCEPTED"


# ---- through the review service, with a fake reasoner (the user-visible outcome) ----------------

def _service_item(monkeypatch, focus, related):
    from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
    from app.tests.ai.test_reference_ranking import CLAUSE, Spy, review

    class Answer(Spy):
        def generate_selection(self, *_args, **_kwargs):
            return RiskSelectionResult(RiskSelectionCandidate.model_validate({"items": [{
                "issue_code": "deposit", "risk_type": "deposit_terms", "focus_quote": focus,
                "related_quotes": related}], "legal_notes": []}), 100, 40, 2)

    assert "hợp đồng kết thúc" in CLAUSE
    return review([], monkeypatch, spy=Answer())


def test_service_outcome_for_the_two_shapes_of_answer(monkeypatch):
    accepted = _service_item(monkeypatch, "hoàn trả khi hợp đồng kết thúc", [])
    assert accepted.screening_status == "complete" and "AI_RISK_ITEM_REJECTED" not in accepted.review_flags
    assert "AI_RISK_SELECTION_UNVERIFIED" in accepted.review_flags         # an AI risk was accepted
    rejected = _service_item(monkeypatch, "Tiền đặt cọc được hoàn trả", ["khi hợp đồng kết thúc."])
    assert rejected.screening_status == "incomplete" and "AI_RISK_ITEM_REJECTED" in rejected.review_flags
    assert rejected.screening_incomplete_reasons == ["items_rejected"]
