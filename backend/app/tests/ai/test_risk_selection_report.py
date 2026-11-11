"""End-to-end report behaviour of the deterministic (keyword) branch (Phase 1, Task 7).

Everything here goes through ``MvpContractReviewService.review_clauses`` and checks what a
student would read in the final report, not how a regex matched.
"""

from uuid import uuid4

import pytest

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError, RiskSelectionResult
from app.schemas.contract_legal_queries import LegalQueryGeneration
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.services.contract_risk_presentation import (
    INCOMPLETE_NO_RISK_EXPLANATION,
    ORIGIN_SENTENCE,
    title_end,
)
from app.services.mvp_contract_review import _ANCHORS, _ISSUE_COPY, MvpContractReviewService
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    assert_reference_provenance,
    assert_spans_match_source,
    make_clause,
)

CONTRACT_ID = uuid4()


class FakeGenerator:
    """Query Generator v1 stand-in: fixed topics per clause, no retrieval queries."""

    def __init__(self, issues_by_clause=None):
        self.issues_by_clause = issues_by_clause or {}

    def generate(self, clause):
        issues = list(self.issues_by_clause.get(clause.clause_id, []))
        # "uncertain" is the valid status for topics without retrieval queries.
        return LegalQueryGeneration(clause_id=clause.clause_id, status="uncertain", legal_issues=issues)


class NoRetrieval:
    def retrieve(self, _query):
        raise AssertionError("no retrieval query is expected")

    def expand(self, _candidates):
        raise AssertionError("no retrieval query is expected")


def clause(*texts, clause_id="c1", first_page=1):
    return make_clause(*texts, clause_id=clause_id, first_page=first_page, contract_id=CONTRACT_ID)


def review(clauses, issues_by_clause=None, reasoner=None, **service_options):
    """Review through the real service; every report built here must satisfy the invariants."""
    service = MvpContractReviewService(
        FakeGenerator(issues_by_clause), NoRetrieval(), reasoner=reasoner, **service_options,
    )
    report = service.review_clauses(clauses, contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    for item in report.items:
        assert_closed_vocabulary(item, clauses)
    assert_reference_provenance(report, clauses)
    return report


def test_keyword_report_satisfies_closed_vocabulary_for_every_topic():
    clauses = [
        clause("Điều 1. Cọc. Bên B đặt cọc 3.000.000 đồng; tiền đặt cọc được hoàn khi trả phòng.", clause_id="c1"),
        clause("Điều 2. Điện. Tiền điện được tính theo công tơ.", clause_id="c2"),
        clause("Điều 3. Giá. Bên A được điều chỉnh giá thuê mỗi 6 tháng.", clause_id="c3"),
        clause("Điều 4. Phòng. Bên A cho Bên B thuê phòng số 5.", clause_id="c4"),
    ]
    report = review(clauses, {"c1": ["deposit"], "c2": ["electricity"]})
    assert [item.reasoning_status for item in report.items] == ["deterministic_only"] * 4
    for item in report.items:
        assert_closed_vocabulary(item, clauses)
    assert_reference_provenance(report, clauses)
    assert [len(item.potential_risks) for item in report.items] == [1, 1, 1, 0]


def test_keyword_report_keeps_exact_span_and_hash():
    text = "Điều 1. Cọc. Bên B đặt cọc 3.000.000 đồng; tiền đặt cọc được hoàn khi trả phòng."
    clauses = [clause(text, clause_id="c1")]
    (item,) = review(clauses, {"c1": ["deposit"]}).items
    (risk,) = item.potential_risks
    assert_spans_match_source(clauses[0], risk.source_spans)
    assert risk.source_spans[0].source_sha256 == clauses[0].source_segments[0].source_sha256
    assert "tiền đặt cọc" in risk.description and "tiền đặt cọc" in risk.source_spans[0].source_text
    assert item.source_matched_issue_suggestions == ["deposit"]


def test_price_change_is_found_by_anchor_without_a_query_generator_topic():
    clauses = [clause("Điều 3. Giá. Bên A được điều chỉnh giá thuê mỗi 6 tháng.", clause_id="c3")]
    report = review(clauses)
    (item,) = report.items
    assert [r.issue_code for r in item.potential_risks] == ["price_change"]
    assert item.ai_issue_suggestions == [] and item.source_matched_issue_suggestions == []
    assert item.attention_level == "clarify_before_signing"
    assert report.status == "needs_review"


def test_price_change_anchors_pair_a_change_verb_with_a_price_object():
    anchors = _ANCHORS["price_change"]
    assert anchors
    assert all(any(verb in anchor for verb in ("tăng", "điều chỉnh"))
               and any(obj in anchor for obj in ("giá thuê", "tiền thuê", "phí dịch vụ"))
               for anchor in anchors)


@pytest.mark.parametrize("text", [
    "Điều 3. Phí. Phí dịch vụ 100.000 đồng/tháng.",
    "Điều 3. Giá. Tiền thuê 3.000.000 đồng/tháng, trả đầu tháng.",
])
def test_service_fee_or_rent_amount_alone_is_not_a_price_change(text):
    clauses = [clause(text, clause_id="c3")]
    (item,) = review(clauses).items
    assert item.potential_risks == []
    assert item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION
    assert item.attention_level == "human_review_needed"


def test_negated_price_change_still_shows_the_negation():
    clauses = [clause("Điều 3. Giá. Bên A không tăng giá thuê trong thời hạn thuê.", clause_id="c3")]
    (item,) = review(clauses).items
    # Known limitation: the keyword matches although the clause promises no increase (an extra
    # reminder, measured as "over-flagging"). It must never read as an increase.
    for risk in item.potential_risks:
        assert "không tăng giá thuê" in risk.source_spans[0].source_text
    assert_closed_vocabulary(item, clauses)


def test_questions_that_presuppose_a_party_or_a_rule_are_not_displayed():
    texts = [
        "Điều 1. Cọc. Bên B đặt cọc; tiền đặt cọc được hoàn khi trả phòng.",
        "Điều 2. Chấm dứt. Hai bên có thể chấm dứt hợp đồng khi thông báo trước.",
        "Điều 3. Vào phòng. Chủ nhà được vào phòng khi cần kiểm tra.",
        "Điều 4. Điện. Tiền điện tính theo công tơ.",
        "Điều 5. Sửa chữa. Bên A sửa chữa hư hỏng của phòng.",
    ]
    clauses = [clause(text, clause_id=f"c{i}") for i, text in enumerate(texts, start=1)]
    report = review(clauses, {"c1": ["deposit"], "c2": ["termination"], "c3": ["privacy"],
                              "c4": ["electricity"], "c5": ["repair"]})
    legacy_copy = [sentence for _, questions in _ISSUE_COPY.values() for sentence in questions]
    legacy_copy += [description for description, _ in _ISSUE_COPY.values()]
    for item in report.items:
        shown = [item.issue_explanation, *item.unclear_points, *item.student_questions,
                 *(f"{r.description} {r.reason}" for r in item.potential_risks)]
        assert not any(old in text for old in legacy_copy for text in shown)
        assert "Trường hợp nào chủ nhà được vào phòng?" not in item.student_questions
        assert_closed_vocabulary(item, clauses)


C4 = "Điều 4. Chấm dứt. Bên A không được đơn phương chấm dứt hợp đồng, trừ trường hợp quy định tại Điều 8."
C8 = "Điều 8. Trường hợp đặc biệt. Bên A được dừng hợp đồng khi Bên B chậm thanh toán quá 15 ngày."


def test_keyword_reference_block_is_traceable_to_a_clause_of_the_same_report():
    clauses = [clause(C4, clause_id="c4", first_page=3), clause(C8, clause_id="c8", first_page=5)]
    report = review(clauses, {"c4": ["termination"]})
    item = report.items[0]
    assert f"Phần được dẫn chiếu — Điều 8 (trang 5; mục c8): “{C8}”" in item.potential_risks[0].reason
    assert "REFERENCED_PROVISION_INCLUDED" in item.review_flags
    assert_reference_provenance(report, clauses)
    assert_closed_vocabulary(item, clauses)


def test_multi_page_clause_shows_the_negation_and_exception_from_the_other_page():
    clauses = [clause(
        "Điều 6. Phòng ở. Bên thuê không được tự ý sửa chữa kết cấu phòng,",
        "nếu chưa có văn bản đồng ý của chủ nhà, trừ việc thay bóng đèn.",
        clause_id="c6", first_page=4,
    )]
    (item,) = review(clauses, {"c6": ["repair"]}).items
    (risk,) = item.potential_risks
    assert [s.page_number for s in risk.source_spans] == [4, 5]
    assert "không được" in risk.source_spans[0].source_text
    assert "trừ việc thay bóng đèn" in risk.source_spans[1].source_text
    assert_spans_match_source(clauses[0], risk.source_spans)
    assert_closed_vocabulary(item, clauses)


def test_keyword_anchor_prefers_the_article_body_over_the_title():
    clauses = [clause("Điều 6. Sửa chữa. Bên thuê không được tự ý sửa chữa kết cấu phòng.", clause_id="c6")]
    (item,) = review(clauses, {"c6": ["repair"]}).items
    (risk,) = item.potential_risks
    assert [s.source_text for s in risk.source_spans] == ["Bên thuê không được tự ý sửa chữa kết cấu phòng."]
    assert "ISSUE_ANCHOR_ONLY_IN_TITLE" not in item.review_flags
    assert item.source_matched_issue_suggestions == ["repair"]
    assert_closed_vocabulary(item, clauses)


@pytest.mark.parametrize(("text", "topic", "unmatched_flags"), [
    ("Điều 6. Sửa chữa. Bên thuê giữ gìn phòng sạch sẽ.", "repair", True),
    ("Điều 6. Sửa chữa\nBên thuê giữ gìn phòng sạch sẽ.", "repair", True),
    ("Điều 7. Điều chỉnh giá thuê. Hai bên thống nhất theo hợp đồng này.", None, False),
])
def test_topic_only_in_the_title_is_flagged_and_gives_no_risk(text, topic, unmatched_flags):
    clauses = [clause(text, clause_id="c6")]
    (item,) = review(clauses, {"c6": [topic]} if topic else None).items
    assert item.potential_risks == [] and item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION
    assert item.source_matched_issue_suggestions == []
    assert item.attention_level == "human_review_needed"
    assert "ISSUE_ANCHOR_ONLY_IN_TITLE" in item.review_flags
    # a topic the query generator suggested but the body does not support keeps the legacy flags
    assert ("ISSUE_SUGGESTION_NOT_SOURCE_MATCHED" in item.review_flags) is unmatched_flags


def test_clause_without_a_title_has_no_title_flag():
    clauses = [clause("Bên thuê không được tự ý sửa chữa kết cấu phòng.", clause_id="c6")]
    (item,) = review(clauses, {"c6": ["repair"]}).items
    assert len(item.potential_risks) == 1 and "ISSUE_ANCHOR_ONLY_IN_TITLE" not in item.review_flags


def test_anchor_beyond_the_supported_segment_index_is_flagged_not_crashed():
    texts = [f"đoạn {i} của một câu rất dài," for i in range(50)] + ["cần sửa chữa kết cấu phòng."]   # the 51st segment (bound is 49, was 7)
    clauses = [clause(*texts, clause_id="c9")]
    (item,) = review(clauses, {"c9": ["repair"]}).items
    assert item.potential_risks == [] and item.issue_explanation == INCOMPLETE_NO_RISK_EXPLANATION
    assert "RISK_ANCHOR_OUTSIDE_SUPPORTED_SEGMENTS" in item.review_flags
    assert item.source_matched_issue_suggestions == ["repair"]


class FailingReasoner:
    """Selection API that raises, as a provider failure would."""

    def __init__(self, error):
        self.error = error

    def generate_selection(self, *_args, **_kwargs):
        raise self.error


class InvalidItemReasoner:
    """Returns a well-formed selection whose only quote is not in the clause."""

    def generate_selection(self, clause_, topics, _references, **_kwargs):
        item = {"issue_code": topics[0], "risk_type": "responsibility_scope",
                "focus_quote": "một câu không có trong hợp đồng", "related_quotes": []}
        return RiskSelectionResult(
            RiskSelectionCandidate.model_validate({"items": [item], "legal_notes": []}), 100, 50, 2,
        )


def test_when_gemini_fails_the_report_is_rendered_from_the_catalog():
    clauses = [clause("Điều 6. Phòng ở. Bên thuê không được tự ý sửa chữa kết cấu phòng.", clause_id="c6")]
    failing = FailingReasoner(GeminiReasoningError("provider_timeout", request_count=1))
    (item,) = review(clauses, {"c6": ["repair"]}, reasoner=failing).items
    assert (item.reasoning_status, item.reasoning_error_code) == ("deterministic_fallback", "provider_timeout")
    assert "LEGAL_REASONING_FALLBACK" in item.review_flags
    assert len(item.potential_risks) == 1
    assert_spans_match_source(clauses[0], item.potential_risks[0].source_spans)


def test_a_selection_whose_every_item_is_invalid_is_partial_not_a_fallback():
    """Replaces the old 'invalid proposal => fallback' case: items are now checked one by one."""
    clauses = [clause("Điều 6. Phòng ở. Bên thuê không được tự ý sửa chữa kết cấu phòng.", clause_id="c6")]
    (item,) = review(clauses, {"c6": ["repair"]}, reasoner=InvalidItemReasoner()).items
    assert (item.reasoning_status, item.reasoning_error_code) == ("gemini_partial_source_checked", None)
    assert {"AI_RISK_ITEM_REJECTED"} <= set(item.review_flags)
    assert "AI_RISK_SELECTION_UNVERIFIED" not in item.review_flags      # nothing from the model is shown
    (risk,) = item.potential_risks                                      # the keyword risk covers the topic
    assert risk.reason.endswith(ORIGIN_SENTENCE["keyword"])


def test_keyword_picks_are_exact_quotes_at_the_anchor():
    from app.services.legal_reasoning_mvp import keyword_picks, reason_from_contract

    c = clause("Điều 1. Cọc. Hoàn lại tiền đặt cọc khi trả phòng.", clause_id="c1")
    grounded, _, _ = reason_from_contract(c, ["deposit"], _ANCHORS, _ISSUE_COPY)
    (pick,) = keyword_picks(c, grounded)
    segment = c.source_segments[pick.focus.segment_index]
    assert segment.source_text[pick.focus.start_offset:pick.focus.end_offset] == pick.focus.exact_quote
    assert (pick.issue_code, pick.risk_type, pick.origin, pick.related) == (
        "deposit", "deposit_terms", "keyword", (),
    )


# ---------------------------------------------------------------------------------------
# Task 10: two passes, clause selection, the model's choices, status and flags
# ---------------------------------------------------------------------------------------

class FakeReasoner:
    """Selection API stand-in: scripted outcome per clause, and a record of every call."""

    def __init__(self, outcomes=None):
        self.outcomes = outcomes or {}
        self.calls = []

    def generate_selection(self, clause_, topics, references, **_kwargs):
        self.calls.append((clause_.clause_id, tuple(topics), len(references)))
        outcome = self.outcomes.get(clause_.clause_id, {"items": [], "legal_notes": []})
        if isinstance(outcome, Exception):
            raise outcome
        return RiskSelectionResult(RiskSelectionCandidate.model_validate(outcome), 300, 40, 2, "corr")

    @property
    def called(self):
        return [call[0] for call in self.calls]


def choice(focus, risk_type, topic, related=()):
    return {"issue_code": topic, "risk_type": risk_type, "focus_quote": focus,
            "related_quotes": list(related)}


def picked(*items, notes=()):
    return {"items": list(items), "legal_notes": list(notes)}


def visible(item):
    """All text a student reads on an item."""
    parts = [item.issue_explanation, *item.unclear_points, *item.student_questions]
    for risk in item.potential_risks:
        parts += [risk.description, risk.reason, *(span.source_text for span in risk.source_spans)]
    return "\n".join(parts)


PRIORITY_TEXTS = {
    "cA": "Tiền điện tính theo công tơ.",
    "cB": "Bên B giữ gìn phòng sạch sẽ.",
    "cC": "Tiền điện tính theo công tơ. Tiền nước tính theo đồng hồ.",
    "cD": "Tiền nước tính theo đồng hồ. Bên B giữ gìn phòng sạch sẽ.",
    "cE": "Tiền đặt cọc được hoàn trả khi trả phòng.",
}
PRIORITY_ISSUES = {"cA": ["electricity"], "cB": ["deposit"], "cC": ["electricity", "water"],
                   "cD": ["repair", "water"], "cE": ["deposit"]}


def test_queue_prefers_unmatched_v1_topics_then_topic_count_then_order_and_reaches_everyone():
    clauses = [clause(text, clause_id=cid) for cid, text in PRIORITY_TEXTS.items()]
    reasoner = FakeReasoner()
    report = review(clauses, PRIORITY_ISSUES, reasoner)
    # cD and cB each have a suggested topic with no evidence (cD has two topics), then cC has
    # two matched topics, then cA and cE tie on one topic. The order says who goes first only.
    assert reasoner.called == ["cD", "cB", "cC", "cA", "cE"]
    for item in report.items:
        assert "LEGAL_REASONING_BUDGET_EXCEEDED" not in item.review_flags
        assert item.reasoning_status == "gemini_source_checked"


def test_only_a_blocked_clause_is_left_out_of_the_queue():
    blocked = clause("Tiền điện tính theo công tơ.", clause_id="blocked").model_copy(
        update={"review_flags": ["OCR_UNCERTAIN_SPAN"]})
    huge = clause("Tiền điện tính theo công tơ. " + "điện " * 3000, clause_id="huge")
    normal = [clause("Tiền điện tính theo công tơ.", clause_id=f"n{i}") for i in range(4)]
    issues = {c.clause_id: ["electricity"] for c in [blocked, huge, *normal]}
    reasoner = FakeReasoner()
    report = review([blocked, huge, *normal], issues, reasoner)
    assert reasoner.called == ["huge", "n0", "n1", "n2", "n3"]       # size and count never exclude
    by_id = {item.clause_id: item for item in report.items}
    assert by_id["blocked"].reasoning_status == "deterministic_only"
    assert all("LEGAL_REASONING_BUDGET_EXCEEDED" not in item.review_flags for item in report.items)


def test_a_smaller_input_token_limit_no_longer_excludes_clauses():
    clauses = [clause("Tiền điện tính theo công tơ.", clause_id="c1")]
    small = FakeReasoner()
    review(clauses, {"c1": ["electricity"]}, small, reasoning_input_token_limit=50)
    assert small.called == ["c1"]        # bytes/4 is not an eligibility test any more


def test_reasoning_options_are_validated():
    for options in ({"reasoning_input_token_limit": 0}, {"reasoning_input_token_limit": 5000},
                    {"max_reasoning_clauses": -1}):
        with pytest.raises(ValueError):
            MvpContractReviewService(FakeGenerator(), NoRetrieval(), **options)


def test_a_reasoner_without_the_selection_api_is_refused_instead_of_silently_falling_back():
    class LegacyReasoner:
        def generate(self, *_args):
            raise AssertionError("not used")

    for reasoner in (LegacyReasoner(), object()):
        with pytest.raises(ValueError, match="generate_selection"):
            MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=reasoner)
    MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=FakeReasoner())


def test_no_reasoner_means_no_call_and_no_budget_flag():
    clauses = [clause("Tiền điện tính theo công tơ.", clause_id="c1")]
    (item,) = review(clauses, {"c1": ["electricity"]}).items
    assert item.reasoning_status == "deterministic_only" and "LEGAL_REASONING_BUDGET_EXCEEDED" not in item.review_flags


def test_zero_reasoning_clauses_switches_screening_off_and_never_calls():
    clauses = [clause("Tiền điện tính theo công tơ.", clause_id="c1")]
    reasoner = FakeReasoner()
    (item,) = review(clauses, {"c1": ["electricity"]}, reasoner, max_reasoning_clauses=0).items
    assert reasoner.calls == [] and item.screening_incomplete_reasons == ["no_reasoner"]
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" not in item.review_flags


def test_clause_without_keyword_match_but_v1_topic_reaches_the_model():
    clauses = [clause("Bên B giữ gìn phòng sạch sẽ.", clause_id="c1")]
    reasoner = FakeReasoner({"c1": picked(choice("giữ gìn phòng", "deposit_terms", "deposit"))})
    (item,) = review(clauses, {"c1": ["deposit"]}, reasoner).items
    assert reasoner.calls == [("c1", ("deposit",), 0)]
    assert item.reasoning_status == "gemini_source_checked" and item.reasoning_error_code is None
    (risk,) = item.potential_risks
    assert risk.issue_code == "deposit" and risk.reason.endswith(ORIGIN_SENTENCE["ai"])
    assert "AI_RISK_SELECTION_UNVERIFIED" in item.review_flags
    assert item.source_matched_issue_suggestions == []             # the keyword scan still found nothing
    assert "ISSUE_SUGGESTION_NOT_SOURCE_MATCHED" in item.review_flags
    assert (item.reasoning_input_tokens, item.reasoning_output_tokens, item.reasoning_request_count) == (300, 40, 2)


def test_empty_items_is_valid_without_fallback_flags():
    clauses = [clause("Tiền đặt cọc được hoàn trả khi trả phòng.", clause_id="c1")]
    reasoner = FakeReasoner({"c1": picked()})
    (item,) = review(clauses, {"c1": ["deposit"]}, reasoner).items
    assert item.reasoning_status == "gemini_source_checked" and item.reasoning_error_code is None
    assert not {"LEGAL_REASONING_FALLBACK", "AI_RISK_ITEM_REJECTED", "AI_RISK_SELECTION_UNVERIFIED"} \
        & set(item.review_flags)
    (risk,) = item.potential_risks
    assert risk.reason.endswith(ORIGIN_SENTENCE["keyword"])        # grounded topic stays covered


@pytest.mark.parametrize(("error", "code", "requests"), [
    (GeminiReasoningError("provider_timeout", request_count=1), "provider_timeout", 1),
    (GeminiReasoningError("provider_invalid_response", request_count=2), "provider_invalid_response", 2),
    (GeminiReasoningError("generation_not_complete", request_count=2), "generation_not_complete", 2),
    # input_token_budget is no longer a provider failure: one unit over the limit is
    # `unit_too_long` (see test_clause_screening.py / test_screening_budget.py)
])
def test_provider_or_candidate_failure_falls_back_with_the_error_code(error, code, requests):
    clauses = [clause("Tiền đặt cọc được hoàn trả khi trả phòng.", clause_id="c1")]
    (item,) = review(clauses, {"c1": ["deposit"]}, FakeReasoner({"c1": error})).items
    assert (item.reasoning_status, item.reasoning_error_code) == ("deterministic_fallback", code)
    assert item.reasoning_request_count == requests and item.reasoning_input_tokens is None
    assert "LEGAL_REASONING_FALLBACK" in item.review_flags
    assert "AI_RISK_SELECTION_UNVERIFIED" not in item.review_flags
    assert len(item.potential_risks) == 1                          # the keyword risk survives


def test_rejected_item_marks_partial_and_keeps_the_good_item():
    clauses = [clause("Tiền đặt cọc được hoàn trả khi trả phòng. Bên A giữ cọc nếu chậm.", clause_id="c1")]
    reasoner = FakeReasoner({"c1": picked(
        choice("một câu không có trong hợp đồng", "deposit_terms", "deposit"),
        choice("giữ cọc nếu chậm", "deposit_terms", "deposit"),
    )})
    (item,) = review(clauses, {"c1": ["deposit"]}, reasoner).items
    assert item.reasoning_status == "gemini_partial_source_checked"
    assert {"AI_RISK_ITEM_REJECTED", "AI_RISK_SELECTION_UNVERIFIED"} <= set(item.review_flags)
    (risk,) = item.potential_risks
    assert "giữ cọc nếu chậm" in risk.description and risk.reason.endswith(ORIGIN_SENTENCE["ai"])


def test_uncovered_grounded_topic_gets_a_keyword_item_without_partial():
    clauses = [clause("Tiền đặt cọc được hoàn trả. Tiền điện tính theo công tơ.", clause_id="c1")]
    reasoner = FakeReasoner({"c1": picked(choice("hoàn trả", "deposit_terms", "deposit"))})
    (item,) = review(clauses, {"c1": ["deposit", "electricity"]}, reasoner).items
    assert item.reasoning_status == "gemini_source_checked"
    assert "AI_RISK_ITEM_REJECTED" not in item.review_flags
    assert [r.issue_code for r in item.potential_risks] == ["deposit", "electricity"]
    assert [r.reason.endswith(ORIGIN_SENTENCE[o]) for r, o in zip(
        item.potential_risks, ("ai", "keyword"), strict=True)] == [True, True]


def test_the_model_cannot_add_a_claim_through_a_quote_or_a_wrong_risk_type():
    cases = [   # (source, v1 topics, claim a model might want to make, valid but misleading choice)
        ("Chủ nhà được tăng giá thuê sau mỗi 12 tháng.", [], "bất cứ lúc nào",
         choice("sau mỗi 12 tháng", "condition_trigger", "price_change")),
        ("Tiền điện được tính theo chỉ số công tơ.", ["electricity"], "cao hơn mức quy định",
         choice("theo chỉ số công tơ", "penalty_or_compensation", "electricity")),
        ("Bên thuê chịu trách nhiệm sửa chữa hư hỏng do mình gây ra.", ["repair"], "Chủ nhà chịu trách nhiệm",
         choice("hư hỏng do mình gây ra", "discretion", "repair")),
    ]
    for source, topics, claim, valid in cases:
        clauses = [clause(source, clause_id="c1")]
        smuggled = choice(claim_quote := source.split()[0] + " " + claim, "vague_term", "repair")
        assert claim_quote not in source
        for outcome in (picked(valid), picked(smuggled), picked(valid, smuggled)):
            (item,) = review(clauses, {"c1": topics}, FakeReasoner({"c1": outcome})).items
            assert claim not in visible(item), (source, claim)
            assert source in visible(item) or all(
                span in source for r in item.potential_risks for span in [r.source_spans[0].source_text])


def test_traced_report_equals_the_public_report_and_traces_align():
    clauses = [clause(text, clause_id=cid) for cid, text in PRIORITY_TEXTS.items()]
    options = dict(contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    make = lambda: MvpContractReviewService(  # noqa: E731
        FakeGenerator(PRIORITY_ISSUES), NoRetrieval(),
        reasoner=FakeReasoner({"cB": picked(choice("giữ gìn phòng", "deposit_terms", "deposit"))}),
    )
    report, traces = make().review_clauses_traced(clauses, **options)
    assert report == make().review_clauses(clauses, **options)
    assert [t.clause_id for t in traces] == [c.clause_id for c in clauses]
    for trace, item in zip(traces, report.items, strict=True):
        assert len(trace.risks) == len(item.potential_risks)
    assert [t.origin for t in traces[1].risks] == ["ai"]


# --- documented recall paths: Gemini picks, eligibility skips, or deterministic fallback -------

SHORT_UNTITLED = "Điều 6. Bên thuê phải sửa chữa. Chủ nhà kiểm tra phòng."


def test_recall_short_untitled_clause_misread_as_a_title():
    text = SHORT_UNTITLED
    assert 0 < title_end(text) < text.index("Chủ nhà")             # the limitation: read as a title
    clauses = [clause(text, clause_id="r1")]
    (keyword_only,) = review(clauses, {"r1": ["repair"]}).items
    assert keyword_only.potential_risks == [] and "ISSUE_ANCHOR_ONLY_IN_TITLE" in keyword_only.review_flags

    # path 1 used to be "rescued by the model". With the window-scoped check (Task 10D) the
    # misread title is heading, and a heading is never evidence: the pick is refused, the clause
    # stays incomplete. This is the known cost of the title heuristic, kept visible here.
    chosen = FakeReasoner({"r1": picked(choice("phải sửa chữa", "responsibility_scope", "repair"))})
    (refused,) = review(clauses, {"r1": ["repair"]}, chosen).items
    assert chosen.called == ["r1"] and refused.potential_risks == []
    assert refused.screening_incomplete_reasons == ["items_rejected"]
    assert refused.reasoning_status == "gemini_partial_source_checked"

    asked = FakeReasoner()
    (none_suggested,) = review(clauses, {}, asked).items                   # path 2: no topic is still asked
    assert asked.calls == [("r1", (), 0)] and none_suggested.potential_risks == []
    assert none_suggested.reasoning_status == "gemini_source_checked"
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" not in none_suggested.review_flags

    failing = FakeReasoner({"r1": GeminiReasoningError("provider_timeout", request_count=1)})
    (fallback,) = review(clauses, {"r1": ["repair"]}, failing).items       # path 3: deterministic fallback
    assert fallback.reasoning_status == "deterministic_fallback" and fallback.potential_risks == []
    assert {"LEGAL_REASONING_FALLBACK", "ISSUE_ANCHOR_ONLY_IN_TITLE"} <= set(fallback.review_flags)


TITLE_ONLY = "Điều 3. Tiền đặt cọc\nBên B nộp 3 triệu đồng khi ký hợp đồng và được hoàn lại khi trả phòng."


def test_recall_topic_only_in_the_title_while_the_body_uses_other_words():
    clauses = [clause(TITLE_ONLY, clause_id="r2")]
    chosen = FakeReasoner({"r2": picked(choice("nộp 3 triệu đồng", "deposit_terms", "deposit"))})
    (picked_item,) = review(clauses, {"r2": ["deposit"]}, chosen).items     # path 1: chosen by the model
    assert chosen.called == ["r2"] and len(picked_item.potential_risks) == 1
    assert "nộp 3 triệu đồng" in picked_item.potential_risks[0].source_spans[0].source_text

    nothing = FakeReasoner({"r2": picked()})
    (declined,) = review(clauses, {"r2": ["deposit"]}, nothing).items       # the model finds nothing to flag
    assert declined.potential_risks == [] and declined.reasoning_status == "gemini_source_checked"
    assert "ISSUE_ANCHOR_ONLY_IN_TITLE" in declined.review_flags

    asked = FakeReasoner({"r2": picked(choice("nộp 3 triệu đồng", "deposit_terms", "deposit"))})
    (reached,) = review(clauses, {}, asked).items                           # path 2: no topic, still reached
    assert asked.called == ["r2"] and len(reached.potential_risks) == 1


def test_recall_price_change_is_not_a_query_generator_topic():
    # (a) anchor phrase present: grounded by keyword, so the clause is eligible even with no v1 topic
    anchored = [clause("Điều 8. Giá. Bên A được điều chỉnh giá thuê mỗi 6 tháng.", clause_id="p1")]
    reasoner = FakeReasoner()
    (item,) = review(anchored, {}, reasoner).items
    assert reasoner.calls == [("p1", ("price_change",), 0)]
    assert [r.issue_code for r in item.potential_risks] == ["price_change"]
    assert item.potential_risks[0].reason.endswith(ORIGIN_SENTENCE["keyword"])

    # (b) other wording and no v1 topic: it used to be skipped (a documented recall gap); the
    # full-clause queue now asks the model, so the model's choice is shown
    reworded_text = "Giá thuê sẽ được cập nhật theo thị trường mỗi quý."
    reworded = [clause(reworded_text, clause_id="p2")]
    now = FakeReasoner({"p2": picked(choice("cập nhật theo thị trường", "price_change", "price_change"))})
    (reached,) = review(reworded, {}, now).items
    assert now.calls == [("p2", (), 0)]
    assert [r.issue_code for r in reached.potential_risks] == ["price_change"]
    assert reached.screening_status == "complete"

    # (c) the same wording becomes reachable only when v1 suggested some other topic
    asked = FakeReasoner({"p2": picked(choice("cập nhật theo thị trường", "price_change", "price_change"))})
    (found,) = review(reworded, {"p2": ["deposit"]}, asked).items
    assert asked.calls == [("p2", ("deposit",), 0)]
    assert [r.issue_code for r in found.potential_risks] == ["price_change"]
    assert found.potential_risks[0].reason.endswith(ORIGIN_SENTENCE["ai"])


def test_recall_price_change_keyword_item_survives_when_the_budget_runs_out_before_it():
    unmatched = [clause("Bên B giữ gìn phòng sạch sẽ.", clause_id=f"u{i}") for i in range(3)]
    price = clause("Điều 8. Giá. Bên A được điều chỉnh giá thuê mỗi 6 tháng.", clause_id="p1")
    reasoner = FakeReasoner()
    report = review([*unmatched, price], {c.clause_id: ["deposit"] for c in unmatched}, reasoner,
                    screening_limits=ScreeningLimits(max_requests=6))
    assert reasoner.called == ["u0", "u1", "u2"]
    item = report.items[-1]
    assert "LEGAL_REASONING_BUDGET_EXCEEDED" in item.review_flags
    assert item.screening_incomplete_reasons == ["budget_exhausted"]
    assert [r.issue_code for r in item.potential_risks] == ["price_change"]
