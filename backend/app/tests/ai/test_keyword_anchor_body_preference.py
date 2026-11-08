"""Keyword anchors prefer the article body; a topic that appears only in the title is no evidence.

Positive and negative cases, exact offsets and hashes, and the same rule across page breaks.
The title is found by structure (the heading marker plus the short text that follows it), not
by matching words of any particular contract.
"""

import pytest

from app.services.contract_risk_presentation import render_clause, segment_base
from app.services.legal_reasoning_mvp import (
    keyword_picks,
    reason_from_contract,
    title_end,
    title_only_topics,
)
from app.services.mvp_contract_review import _ANCHORS, _ISSUE_COPY
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    assert_spans_match_source,
    make_clause,
    rendered_view,
)


def grounded(clause, issues):
    return reason_from_contract(clause, issues, _ANCHORS, _ISSUE_COPY)[0]


# --- title_end: where the article title stops -----------------------------------------------

@pytest.mark.parametrize(("texts", "title"), [
    (("Điều 6. Sửa chữa. Bên thuê không được tự ý sửa chữa kết cấu phòng.",), "Điều 6. Sửa chữa."),
    (("Điều 6. Sửa chữa và bảo trì\nBên thuê không được tự ý sửa chữa.",), "Điều 6. Sửa chữa và bảo trì"),
    (("Điều 6: Sửa chữa\nBên thuê giữ phòng sạch sẽ.",), "Điều 6: Sửa chữa"),
    (("Điều 6\nSửa chữa\nBên thuê giữ phòng sạch sẽ.",), "Điều 6\nSửa chữa"),
    (("Điều 6. Sửa chữa", "Bên thuê giữ phòng sạch sẽ."), "Điều 6. Sửa chữa"),
])
def test_title_end_marks_the_end_of_the_article_title(texts, title):
    clause = make_clause(*texts)
    assert clause.source_text[:title_end(clause.source_text)] == title


@pytest.mark.parametrize("texts", [
    ("Bên thuê không được tự ý sửa chữa kết cấu phòng.",),                  # no article heading
    ("Điều 6. Sửa chữa.",),                                                  # nothing follows the title
    ("Điều 6.",),
    ("Điều 6. Bên thuê chịu trách nhiệm sửa chữa mọi hư hỏng phát sinh trong phòng do lỗi của mình "
     "gây ra. Chủ nhà kiểm tra.",),                                          # first sentence is too long to be a title
])
def test_title_end_is_zero_when_there_is_no_separable_title(texts):
    clause = make_clause(*texts)
    assert title_end(clause.source_text) == 0


# --- reason_from_contract: positive and negative ----------------------------------------------

def test_body_anchor_is_preferred_over_the_title_anchor_with_exact_offsets_and_hash():
    clause = make_clause("Điều 6. Sửa chữa. Bên thuê không được tự ý sửa chữa kết cấu phòng.", first_page=2)
    (risk,) = grounded(clause, ["repair"])
    span = risk.source_spans[0]
    body_start = clause.source_text.index("Bên thuê")
    assert span.start_offset >= body_start == title_end(clause.source_text) + 1
    assert span.source_text == "sửa chữa" and span.page_number == 2
    assert_spans_match_source(clause, [span])


def test_topic_only_in_the_title_is_not_evidence():
    clause = make_clause("Điều 6. Sửa chữa. Bên thuê giữ gìn phòng sạch sẽ.")
    assert grounded(clause, ["repair"]) == []
    assert title_only_topics(clause, ["repair"], _ANCHORS) == ["repair"]


def test_price_change_only_in_the_title_is_not_evidence():
    clause = make_clause("Điều 7. Điều chỉnh giá thuê. Hai bên thống nhất theo hợp đồng này.")
    assert grounded(clause, ["price_change"]) == []
    assert title_only_topics(clause, ["price_change"], _ANCHORS) == ["price_change"]


def test_title_only_topics_ignores_topics_found_in_the_body_or_nowhere():
    clause = make_clause("Điều 6. Sửa chữa. Bên thuê không được tự ý sửa chữa kết cấu phòng.")
    assert title_only_topics(clause, ["repair", "water", "deposit"], _ANCHORS) == []


def test_clause_without_heading_keeps_the_legacy_first_occurrence():
    clause = make_clause("Sửa chữa là việc của hai bên. Bên thuê không được tự ý sửa chữa kết cấu phòng.")
    (risk,) = grounded(clause, ["repair"])
    assert risk.source_spans[0].start_offset == 0
    assert title_only_topics(clause, ["repair"], _ANCHORS) == []


def test_long_first_sentence_after_the_marker_is_body_not_title():
    clause = make_clause("Điều 6. Bên thuê chịu trách nhiệm sửa chữa mọi hư hỏng phát sinh trong phòng "
                         "do lỗi của mình gây ra. Chủ nhà kiểm tra.")
    (risk,) = grounded(clause, ["repair"])
    assert risk.source_spans[0].source_text == "sửa chữa"


def test_phrase_order_among_body_matches_is_unchanged():
    clause = make_clause("Điều 6. Phòng ở. Bên thuê báo hư hỏng và tự bảo trì, sửa chữa nhỏ.")
    (risk,) = grounded(clause, ["repair"])
    assert risk.source_spans[0].source_text == "sửa chữa"         # first phrase in the anchor list


# --- through the renderer: RiskTrace, offsets, display ----------------------------------------

def test_trace_and_display_follow_the_body_anchor():
    clause = make_clause("Điều 6. Sửa chữa. Bên thuê không được tự ý sửa chữa kết cấu phòng.", clause_id="c6")
    rendered = render_clause(clause, keyword_picks(clause, grounded(clause, ["repair"])), [clause], screening_complete=True)
    (risk,), (trace,) = rendered.potential_risks, rendered.traces
    assert clause.source_text[trace.focus_start:trace.focus_end] == "sửa chữa"
    assert trace.focus_start > title_end(clause.source_text)
    assert [s.source_text for s in risk.source_spans] == ["Bên thuê không được tự ý sửa chữa kết cấu phòng."]
    assert (trace.risk_type, trace.origin, trace.display_mode) == ("responsibility_scope", "keyword", "unit")
    assert_spans_match_source(clause, risk.source_spans)
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])


def test_cross_page_body_anchor_is_traced_on_its_page_and_the_title_page_is_not_shown():
    clause = make_clause(
        "Điều 6. Sửa chữa",
        "Bên thuê không được tự ý sửa chữa kết cấu phòng,",
        "nếu chưa có văn bản đồng ý của chủ nhà.",
        clause_id="c6", first_page=4,
    )
    rendered = render_clause(clause, keyword_picks(clause, grounded(clause, ["repair"])), [clause], screening_complete=True)
    (risk,), (trace,) = rendered.potential_risks, rendered.traces
    assert trace.focus_start >= segment_base(clause, 1)
    assert clause.source_text[trace.focus_start:trace.focus_end] == "sửa chữa"
    assert [(s.page_number, s.segment_index) for s in risk.source_spans] == [(5, 1), (6, 2)]
    assert "nếu chưa có văn bản" in risk.source_spans[1].source_text
    assert_spans_match_source(clause, risk.source_spans)


def test_cross_page_topic_only_in_the_title_gives_no_risk():
    clause = make_clause("Điều 6. Sửa chữa", "Bên thuê giữ gìn phòng sạch sẽ.", clause_id="c6", first_page=4)
    assert grounded(clause, ["repair"]) == []
    rendered = render_clause(clause, keyword_picks(clause, grounded(clause, ["repair"])), [clause], screening_complete=True)
    assert rendered.potential_risks == [] and rendered.traces == []
