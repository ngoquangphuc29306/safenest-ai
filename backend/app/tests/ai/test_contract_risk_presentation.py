"""Risk catalog, fixed sentences and internal selection schema (Phase 1, Task 2)."""

import re
from typing import get_args

import pytest
from pydantic import ValidationError

from app.schemas.contract_risk_selection import (
    RiskSelectionCandidate,
    RiskSelectionItem,
    RiskSelectionNote,
    RiskTopic,
    RiskType,
)
from app.services.contract_risk_presentation import (
    LEGAL_OBSERVATION_TEXT,
    LONG_UNIT_CHARS,
    MAX_QUESTIONS,
    MAX_RISKS,
    NO_RISK_EXPLANATION,
    ORIGIN_SENTENCE,
    RISK_CATALOG,
    TOPIC_DEFAULT_RISK_TYPE,
    RiskPick,
    body_unit,
    display_unit,
    fill,
    reference_block,
    render_clause,
    resolve_references,
    segment_base,
    unit_spans,
)
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    assert_spans_match_source,
    make_clause,
    quote_in,
    rendered_view,
)

_PARTY_NAMES = (
    "bên thuê", "bên cho thuê", "người thuê", "người cho thuê",
    "chủ nhà", "chủ trọ", "bên a", "bên b",
)
_LEGALITY_WORDS = ("hợp pháp", "trái pháp luật", "vi phạm pháp luật", "vô hiệu")


def _assert_neutral(text: str) -> None:
    low = text.casefold()
    assert not any(p in low for p in _PARTY_NAMES), text
    assert not re.search(r"\bđã\b", low), text
    assert not any(p in low for p in _LEGALITY_WORDS), text
    assert set(re.findall(r"\{(\w+)\}", text)) <= {"focus"}, text


def test_catalog_covers_every_risk_type_exactly():
    assert set(RISK_CATALOG) == set(get_args(RiskType)) and len(RISK_CATALOG) == 13


def test_every_topic_has_default_risk_type():
    assert set(TOPIC_DEFAULT_RISK_TYPE) == set(get_args(RiskTopic))


def test_topic_defaults_follow_spec_table_and_exist_in_catalog():
    assert dict(TOPIC_DEFAULT_RISK_TYPE) == {
        "deposit": "deposit_terms",
        "termination": "termination_exit",
        "repair": "responsibility_scope",
        "tenant_obligation": "responsibility_scope",
        "landlord_obligation": "responsibility_scope",
        "compensation": "penalty_or_compensation",
        "privacy": "entry_privacy",
        "electricity": "amount_basis",
        "water": "amount_basis",
        "price_change": "price_change",
    }
    assert set(TOPIC_DEFAULT_RISK_TYPE.values()) <= set(RISK_CATALOG)


@pytest.mark.parametrize("risk_type", get_args(RiskType))
def test_template_lint(risk_type):
    t = RISK_CATALOG[risk_type]
    for text in (t.label, t.clarify, t.why, *t.questions):
        _assert_neutral(text)
    for text in (t.clarify, t.why):
        assert not any(p in text.casefold() for p in ("không có", "không nêu", "không ghi"))
    assert "{focus}" not in t.why        # why is a generic mechanism, not tied to the quote
    assert "{focus}" in t.clarify        # clarify is always anchored to the verbatim quote
    assert len(t.questions) == 2 and all(q.endswith("?") for q in t.questions)


def test_questions_never_open_by_presupposing_a_person():
    for risk_type, template in RISK_CATALOG.items():
        for question in template.questions:
            assert not question.casefold().startswith("ai "), (risk_type, question)


def test_questions_about_deposit_or_rent_are_conditional():
    for risk_type, template in RISK_CATALOG.items():
        for question in template.questions:
            low = question.casefold()
            if "tiền cọc" in low or "tiền thuê" in low:
                assert "nếu có" in low or re.search(r"\bcó\b.*\bkhông\b", low), (risk_type, question)


def test_referenced_provisions_are_never_assumed_to_exist():
    for risk_type, template in RISK_CATALOG.items():
        for text in (template.clarify, template.why, *template.questions):
            if "dẫn chiếu" in text.casefold():
                assert "nếu" in text.casefold(), (risk_type, text)


def test_fixed_sentences_are_neutral_and_distinct():
    sentences = [*ORIGIN_SENTENCE.values(), LEGAL_OBSERVATION_TEXT, NO_RISK_EXPLANATION]
    for text in sentences:
        _assert_neutral(text)
        assert "{" not in text
    assert set(ORIGIN_SENTENCE) == {"ai", "keyword"}
    assert len(set(sentences)) == len(sentences)


def test_fill_inserts_verbatim_focus():
    assert (
        fill(RISK_CATALOG["vague_term"].clarify, "khi cần thiết")
        == "Cần làm rõ ý nghĩa cụ thể của «khi cần thiết»."
    )


def test_fill_leaves_text_without_slot_unchanged():
    assert fill(RISK_CATALOG["vague_term"].why, "bất kỳ") == RISK_CATALOG["vague_term"].why


def test_selection_candidate_forbids_free_text_fields():
    with pytest.raises(ValidationError):
        RiskSelectionCandidate.model_validate({"items": [], "explanation": "x"})
    assert RiskSelectionCandidate.model_validate({"items": []}).items == []


def test_selection_item_forbids_free_text_and_bounds_quotes():
    ok = {"issue_code": "deposit", "risk_type": "deposit_terms", "focus_quote": "tiền cọc"}
    assert RiskSelectionItem.model_validate(ok).related_quotes == []
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "reason": "tiền cọc bị giữ"})
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "focus_quote": "abc"})          # < 4
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "focus_quote": "x" * 201})      # > 200
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "related_quotes": ["abcd"] * 3})  # > 2
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "related_quotes": ["abc"]})     # element < 4
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "risk_type": "free_text_type"})
    with pytest.raises(ValidationError):
        RiskSelectionItem.model_validate({**ok, "issue_code": "other"})


def test_candidate_and_note_limits():
    item = {"issue_code": "water", "risk_type": "amount_basis", "focus_quote": "tiền nước"}
    assert len(RiskSelectionCandidate.model_validate({"items": [item] * 4}).items) == 4
    with pytest.raises(ValidationError):
        RiskSelectionCandidate.model_validate({"items": [item] * 5})
    note = {"reference_index": 1, "exact_quote": "x" * 8}
    assert RiskSelectionNote.model_validate(note).reference_index == 1
    with pytest.raises(ValidationError):
        RiskSelectionNote.model_validate({**note, "reference_index": 2})
    with pytest.raises(ValidationError):
        RiskSelectionNote.model_validate({**note, "observation": "free text"})
    with pytest.raises(ValidationError):
        RiskSelectionCandidate.model_validate({"items": [], "legal_notes": [note] * 3})


# ---------------------------------------------------------------------------------------
# Task 4: display unit (conservative sentence splitter) and per-segment spans
# ---------------------------------------------------------------------------------------

def _unit(text: str, focus: str) -> str:
    start = text.index(focus)
    left, right = display_unit(text, start, start + len(focus))
    return text[left:right]


def test_unit_does_not_split_thousand_separator():
    text = "Tiền cọc là 3.000.000 đồng, hoàn khi trả phòng."
    assert _unit(text, "hoàn khi trả phòng") == text
    assert _unit(text, "3.000.000") == text


def test_unit_does_not_split_on_semicolon():
    text = "Người thuê giữ phòng sạch sẽ; trừ trường hợp tại Điều 8."
    assert _unit(text, "giữ phòng sạch sẽ") == text


def test_unit_ignores_single_ocr_newline():
    text = "Người thuê không\nđược nuôi thú cưng trong phòng."
    assert _unit(text, "nuôi thú cưng") == text


def test_unit_does_not_split_numbers_at_line_start():
    text = "Giá thuê:\n3.000.000 đồng mỗi tháng."
    assert _unit(text, "đồng mỗi tháng") == text


def test_unit_splits_at_numbered_line():
    text = "1. Bên A thu tiền cọc khi ký.\n2. Bên B trả tiền thuê đúng hạn."
    assert _unit(text, "trả tiền thuê") == "2. Bên B trả tiền thuê đúng hạn."
    assert _unit(text, "thu tiền cọc") == "1. Bên A thu tiền cọc khi ký."


def test_unit_splits_at_sentence_end_followed_by_capital():
    text = "Người thuê trả tiền đúng hạn. Chủ nhà giữ cọc khi trả phòng muộn."
    assert _unit(text, "trả tiền đúng hạn") == "Người thuê trả tiền đúng hạn."
    assert _unit(text, "giữ cọc") == "Chủ nhà giữ cọc khi trả phòng muộn."


def test_unit_does_not_split_when_next_word_is_lowercase():
    text = "Thời hạn báo trước là 15 ngày. nếu vi phạm thì bị phạt."
    assert _unit(text, "bị phạt") == text


def test_unit_splits_at_blank_line_even_without_capital():
    text = "Giữ yên tĩnh sau 22 giờ\n\nkhông gây ồn cho phòng bên"
    assert _unit(text, "không gây ồn") == "không gây ồn cho phòng bên"


def test_unit_does_not_split_after_abbreviation():
    text = "Bên A là Công ty ABC, địa chỉ Q. Hải Châu, TP. Đà Nẵng. Bên A cho thuê phòng."
    assert _unit(text, "Đà Nẵng") == "Bên A là Công ty ABC, địa chỉ Q. Hải Châu, TP. Đà Nẵng."
    assert _unit(text, "cho thuê phòng") == "Bên A cho thuê phòng."


def test_unit_without_punctuation_is_whole_clause():
    text = "người thuê tự chịu mọi chi phí phát sinh " * 30
    text = text.strip()
    assert len(text) > LONG_UNIT_CHARS == 1000
    assert display_unit(text, 100, 120) == (0, len(text))


def test_unit_always_contains_focus_and_is_stable():
    texts = [
        "Tiền cọc là 3.000.000 đồng, hoàn khi trả phòng.",
        "1. Bên A thu tiền cọc khi ký.\n2. Bên B trả tiền thuê đúng hạn.\n a) Điều kiện kèm theo.",
        "Giữ yên tĩnh sau 22 giờ\n\nkhông gây ồn. Hai bên thống nhất; trừ khi khác.",
        "Bên A là Công ty ABC, TP. Đà Nẵng. Bên A cho thuê phòng.\nĐiều 3. Tiền thuê trả đầu tháng.",
    ]
    for text in texts:
        for start in range(0, len(text) - 1):
            for end in range(start + 1, min(len(text), start + 12) + 1):
                left, right = display_unit(text, start, end)
                assert 0 <= left <= start < end <= right <= len(text)
                unit = text[left:right]
                focus = text[start:end]
                if focus and focus == focus.strip():
                    assert unit == unit.strip(), (text, start, end)
                assert display_unit(text, left, right) == (left, right)


def test_display_unit_rejects_invalid_ranges():
    for start, end in ((5, 5), (6, 3), (-1, 2), (0, 99)):
        with pytest.raises(ValueError):
            display_unit("Một câu ngắn.", start, end)


def test_segment_base_counts_one_joining_newline_per_segment():
    clause = make_clause("abcde", "fghijkl", "mno")
    assert [segment_base(clause, i) for i in range(3)] == [0, 6, 14]


PAGE_ONE = "Điều 6. Vật nuôi. Người thuê không được nuôi chó hoặc mèo trong phòng, kể cả tạm thời,"
PAGE_TWO = "nếu chưa có văn bản đồng ý của chủ nhà, trừ cá cảnh nuôi trong bể kín."


def _global(clause, segment_index: int, local: str) -> tuple[int, int]:
    start = segment_base(clause, segment_index) + clause.source_segments[segment_index].source_text.index(local)
    return start, start + len(local)


def _assert_spans_are_exact(clause, spans):
    for span in spans:
        segment = clause.source_segments[span.segment_index]
        assert segment.source_text[span.start_offset:span.end_offset] == span.source_text
        assert span.source_sha256 == segment.source_sha256
        assert span.page_number == segment.page_number


def test_unit_continues_across_segments_when_focus_is_on_the_second_page():
    clause = make_clause(PAGE_ONE, PAGE_TWO, first_page=5)
    start, end = _global(clause, 1, "nếu chưa có văn bản")
    left, right = display_unit(clause.source_text, start, end)
    spans = unit_spans(clause, left, right)
    assert [(s.page_number, s.segment_index) for s in spans] == [(5, 0), (6, 1)]
    assert spans[0].source_text == "Người thuê không được nuôi chó hoặc mèo trong phòng, kể cả tạm thời,"
    assert spans[1].source_text == PAGE_TWO
    _assert_spans_are_exact(clause, spans)                    # negation on page 5 is kept


def test_unit_reaches_exception_on_the_next_page_when_focus_is_on_the_first_page():
    clause = make_clause(PAGE_ONE, PAGE_TWO, first_page=5)
    start, end = _global(clause, 0, "nuôi chó hoặc mèo")
    spans = unit_spans(clause, *display_unit(clause.source_text, start, end))
    assert [s.page_number for s in spans] == [5, 6]
    assert "trừ cá cảnh nuôi trong bể kín" in spans[1].source_text
    _assert_spans_are_exact(clause, spans)


def test_unit_stops_at_a_sentence_that_ends_exactly_on_the_page_break():
    clause = make_clause(
        "Người thuê không được nuôi chó trong phòng.",
        "Người thuê được nuôi cá cảnh trong bể kín.", first_page=3,
    )
    start, end = _global(clause, 1, "nuôi cá cảnh")
    spans = unit_spans(clause, *display_unit(clause.source_text, start, end))
    assert [(s.page_number, s.segment_index) for s in spans] == [(4, 1)]
    assert "không được" not in spans[0].source_text
    _assert_spans_are_exact(clause, spans)


def test_unit_spans_maps_a_range_that_includes_the_joining_newline():
    clause = make_clause("Người thuê không", "được nuôi chó trong phòng.", first_page=8)
    start, end = _global(clause, 0, "không")[0], _global(clause, 1, "được")[1]
    assert clause.source_text[start:end] == "không\nđược"
    spans = unit_spans(clause, start, end)
    assert [(s.page_number, s.source_text) for s in spans] == [(8, "không"), (9, "được")]
    _assert_spans_are_exact(clause, spans)


# ---------------------------------------------------------------------------------------
# Task 5: provenance-preserving lookup of referenced provisions
# ---------------------------------------------------------------------------------------

C4_TEXT = ("Điều 4. Chấm dứt. Bên A không được đơn phương chấm dứt hợp đồng, "
           "trừ trường hợp quy định tại Điều 8.")
C8_TEXT = "Điều 8. Trường hợp đặc biệt. Bên A được chấm dứt hợp đồng khi Bên B chậm thanh toán quá 15 ngày."


def _refs(clause, clauses, focus=None):
    text = clause.source_text
    start = text.index(focus) if focus else 0
    end = start + len(focus) if focus else len(text)
    left, right = display_unit(text, start, end)
    return resolve_references(clause, left, right, clauses)


def test_article_reference_included_verbatim_with_traceable_clause_id():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    c8 = make_clause(C8_TEXT, clause_id="c8", first_page=5)
    (result,) = _refs(c4, [c4, c8], "trừ trường hợp")
    assert (result.label, result.status, result.clause_id, result.page_number) == ("Điều 8", "included", "c8", 5)
    assert result.text == c8.source_text and result.spans == ()
    assert reference_block(result) == f"Phần được dẫn chiếu — Điều 8 (trang 5; mục c8): “{c8.source_text}”"


def test_article_reference_spanning_pages_is_included_whole_with_first_page():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    c8 = make_clause("Điều 8. Trường hợp đặc biệt. Bên A được chấm dứt hợp đồng khi", "Bên B chậm thanh toán.",
                     clause_id="c8", first_page=5)
    (result,) = _refs(c4, [c4, c8])
    assert (result.status, result.page_number, result.text) == ("included", 5, c8.source_text)
    assert "\n" in result.text and result.text == "\n".join(s.source_text for s in c8.source_segments)


def test_long_article_reference_is_pointer_only():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    c8 = make_clause("Điều 8. Dài. " + "Nội dung rất dài. " * 80, clause_id="c8", first_page=5)
    assert len(c8.source_text) > 1000
    (result,) = _refs(c4, [c4, c8])
    assert (result.status, result.text, result.page_number) == ("pointer_only", None, 5)
    assert reference_block(result) == "Xem Điều 8, trang 5."


def test_missing_article_reference_is_not_found():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    (result,) = _refs(c4, [c4])
    assert (result.status, result.clause_id, result.text) == ("not_found", None, None)
    assert reference_block(result) == "Không tìm thấy Điều 8 trong văn bản đã trích xuất."


def test_duplicate_article_headings_are_ambiguous():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    first = make_clause(C8_TEXT, clause_id="c8", first_page=5)
    second = make_clause("Điều 8. Một điều khác trùng số.", clause_id="c8b", first_page=7)
    (result,) = _refs(c4, [c4, first, second])
    assert (result.status, result.text, result.clause_id) == ("ambiguous", None, None)
    assert reference_block(result) == "Điều 8 xuất hiện nhiều lần; cần đối chiếu trực tiếp."


def test_self_reference_produces_no_block():
    clause = make_clause("Điều 4. Chấm dứt. Bên A giữ phòng, trừ trường hợp tại Điều 4.", clause_id="c4")
    (result,) = _refs(clause, [clause])
    assert result.status == "same_clause" and reference_block(result) is None


def test_reference_syntax_requires_tai_or_theo():
    c4 = make_clause("Điều 4. Chấm dứt. Điều 8 quy định về trường hợp đặc biệt, như Điều 9.", clause_id="c4")
    assert _refs(c4, [c4]) == []


def test_references_to_external_law_or_qualified_articles_are_not_resolved():
    c4 = make_clause(
        "Điều 4. Chấm dứt. Bên A chấm dứt theo Điều 8 Bộ luật Dân sự hoặc tại Điều 9 của Luật Nhà ở "
        "hoặc theo khoản 2 Điều 8.", clause_id="c4",
    )
    c8 = make_clause(C8_TEXT, clause_id="c8", first_page=5)
    assert _refs(c4, [c4, c8]) == []      # never show contract text as if it were the cited law


def test_repeated_reference_is_resolved_once():
    c8 = make_clause(C8_TEXT, clause_id="c8", first_page=2)
    c4 = make_clause("Điều 4. Chấm dứt. Bên A giữ phòng, tại Điều 8 hoặc theo Điều 8.", clause_id="c4")
    assert [r.label for r in _refs(c4, [c4, c8], "giữ phòng")] == ["Điều 8"]


KHOAN_TEXT = (
    "Điều 5. Phí dịch vụ.\n1. Bên A thu phí hằng tháng.\n"
    "2. Bên B nộp phí đúng hạn, trừ trường hợp tại khoản 1.\n3. Hai bên ghi nhận bằng biên bản."
)


def test_same_clause_khoan_reference_has_spans_and_hash():
    clause = make_clause(KHOAN_TEXT, clause_id="c5", first_page=2)
    (result,) = _refs(clause, [clause], "nộp phí đúng hạn")
    assert (result.label, result.status, result.clause_id) == ("khoản 1", "included", "c5")
    assert result.text == "1. Bên A thu phí hằng tháng."
    assert result.spans and all(
        s.source_sha256 == clause.source_segments[s.segment_index].source_sha256 for s in result.spans
    )
    assert "".join(s.source_text for s in result.spans) == result.text
    assert reference_block(result) == "Phần được dẫn chiếu — khoản 1 (cùng điều khoản): “1. Bên A thu phí hằng tháng.”"


def test_diem_reference_stops_at_next_point_and_khoan_includes_its_points():
    text = "Điều 6. Điều kiện.\n1. Cần:\na) Báo trước.\nb) Có mặt, trừ trường hợp tại điểm a.\n2. Khác."
    clause = make_clause(text, clause_id="c6")
    (point,) = _refs(clause, [clause], "Có mặt")
    assert (point.label, point.text) == ("điểm a", "a) Báo trước.")
    text = "Điều 6. Điều kiện.\n1. Cần:\na) Báo trước.\nb) Có mặt.\n2. Giữ phòng, trừ trường hợp theo khoản 1."
    clause = make_clause(text, clause_id="c6")
    (item,) = _refs(clause, [clause], "Giữ phòng")
    assert item.text == "1. Cần:\na) Báo trước.\nb) Có mặt."


def test_khoan_reference_missing_or_duplicated():
    missing = make_clause("Điều 5. Phí.\n1. Bên A thu phí, trừ trường hợp tại khoản 4.", clause_id="c5")
    (result,) = _refs(missing, [missing], "thu phí")
    assert result.status == "not_found"
    duplicated = make_clause("Điều 5. Phí.\n1. Bên A thu phí.\n1. Bên B nộp phí, trừ theo khoản 1.", clause_id="c5")
    (result,) = _refs(duplicated, [duplicated], "nộp phí")
    assert (result.status, result.text) == ("ambiguous", None)


def test_khoan_reference_across_pages_has_one_exact_span_per_page():
    clause = make_clause(
        "Điều 5. Phí dịch vụ.\n1. Bên A thu phí hằng tháng,",
        "kể cả phí vệ sinh.\n2. Bên B nộp phí đúng hạn, trừ trường hợp tại khoản 1.",
        clause_id="c5", first_page=7,
    )
    (result,) = _refs(clause, [clause], "nộp phí đúng hạn")
    assert result.text == "1. Bên A thu phí hằng tháng,\nkể cả phí vệ sinh."
    assert [(s.page_number, s.segment_index) for s in result.spans] == [(7, 0), (8, 1)]
    assert "\n".join(s.source_text for s in result.spans) == result.text
    _assert_spans_are_exact(clause, result.spans)


# ---------------------------------------------------------------------------------------
# Task 6: renderer
# ---------------------------------------------------------------------------------------

def _pick(clause, focus, risk_type="responsibility_scope", topic="repair", related=(),
          origin="keyword"):
    return RiskPick(topic, risk_type, quote_in(clause, focus),
                    tuple(quote_in(clause, text) for text in related), origin)


def _global_of(clause, quote):
    start = segment_base(clause, quote.segment_index) + quote.start_offset
    return start, start + (quote.end_offset - quote.start_offset)


def _covered(clause, spans) -> set[int]:
    """Clause offsets shown by ``spans``; a joining newline counts when both sides are shown."""
    shown: set[int] = set()
    for span in spans:
        base = segment_base(clause, span.segment_index)
        shown.update(range(base + span.start_offset, base + span.end_offset))
    for index in range(len(clause.source_segments) - 1):
        join = segment_base(clause, index) + len(clause.source_segments[index].source_text)
        if join - 1 in shown and join + 1 in shown:
            shown.add(join)
    return shown


def _assert_nothing_lost(clause, rendered):
    """Each risk shows its whole display unit, whatever the number of segments or spans."""
    assert len(rendered.potential_risks) == len(rendered.traces)
    for risk, trace in zip(rendered.potential_risks, rendered.traces, strict=True):
        assert 1 <= len(risk.source_spans) <= 8
        assert_spans_match_source(clause, risk.source_spans)
        left, right = body_unit(clause.source_text, trace.focus_start, trace.focus_end)
        assert set(range(left, right)) <= _covered(clause, risk.source_spans)


def test_render_uses_only_catalog_and_verbatim_text():
    clause = make_clause(
        "Điều 3. Phí. Tiền điện được tính theo chỉ số công tơ. Bên B nộp phí khi nhận hóa đơn.",
        clause_id="c3",
    )
    rendered = render_clause(clause, [
        _pick(clause, "theo chỉ số công tơ", "amount_basis", "electricity"),
        _pick(clause, "nộp phí khi nhận hóa đơn", "time_or_notice", "repair"),
    ], [clause], screening_complete=True)
    assert len(rendered.potential_risks) == 2 and rendered.dropped == []
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])
    _assert_nothing_lost(clause, rendered)


def test_negation_and_exception_in_the_same_unit_are_displayed_even_if_focus_omits_them():
    clause = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    rendered = render_clause(clause, [_pick(clause, "đơn phương chấm dứt hợp đồng",
                                            "exception_reference", "termination")], [clause], screening_complete=True)
    (risk,) = rendered.potential_risks
    assert "không được" in risk.source_spans[0].source_text
    assert "trừ trường hợp quy định tại Điều 8" in risk.source_spans[0].source_text
    assert risk.description == "Ngoại lệ: Cần làm rõ nội dung ngoại lệ «đơn phương chấm dứt hợp đồng»."


def test_related_quote_adds_its_own_unit_span():
    clause = make_clause("Tiền điện được tính theo chỉ số công tơ. Đơn giá do Bên A thông báo hằng tháng.")
    (risk,) = render_clause(clause, [_pick(
        clause, "theo chỉ số công tơ", "amount_basis", "electricity",
        related=("Đơn giá do Bên A thông báo hằng tháng.",),
    )], [clause], screening_complete=True).potential_risks
    assert [s.source_text for s in risk.source_spans] == [
        "Tiền điện được tính theo chỉ số công tơ.", "Đơn giá do Bên A thông báo hằng tháng.",
    ]


def test_reference_block_and_origin_order_in_reason():
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    c8 = make_clause(C8_TEXT, clause_id="c8", first_page=5)
    rendered = render_clause(c4, [_pick(c4, "trừ trường hợp", "exception_reference", "termination",
                                        origin="ai")], [c4, c8], screening_complete=True)
    (risk,) = rendered.potential_risks
    block = f"Phần được dẫn chiếu — Điều 8 (trang 5; mục c8): “{c8.source_text}”"
    assert risk.reason == f"{RISK_CATALOG['exception_reference'].why} {block} {ORIGIN_SENTENCE['ai']}"
    assert "REFERENCED_PROVISION_INCLUDED" in rendered.flags


@pytest.mark.parametrize(("others", "flag", "tail"), [
    ([], "REFERENCED_PROVISION_NOT_FOUND", "Không tìm thấy Điều 8 trong văn bản đã trích xuất."),
    ([("c8", "Điều 8. Dài. " + "Nội dung rất dài. " * 80)], "REFERENCED_PROVISION_POINTER_ONLY",
     "Xem Điều 8, trang 5."),
    ([("c8", C8_TEXT), ("c8b", "Điều 8. Trùng số.")], "REFERENCED_PROVISION_AMBIGUOUS",
     "Điều 8 xuất hiện nhiều lần; cần đối chiếu trực tiếp."),
])
def test_unusable_references_are_stated_plainly_and_flagged(others, flag, tail):
    c4 = make_clause(C4_TEXT, clause_id="c4", first_page=3)
    clauses = [c4, *(make_clause(text, clause_id=cid, first_page=5 + i)
                     for i, (cid, text) in enumerate(others))]
    rendered = render_clause(c4, [_pick(c4, "trừ trường hợp", "exception_reference", "termination")], clauses, screening_complete=True)
    assert flag in rendered.flags
    assert rendered.potential_risks[0].reason.endswith(f"{tail} {ORIGIN_SENTENCE['keyword']}")
    assert_closed_vocabulary(rendered_view(c4, rendered), clauses)


def test_self_reference_adds_no_block_and_no_flag():
    clause = make_clause("Điều 4. Chấm dứt. Bên A giữ phòng, trừ trường hợp tại Điều 4.", clause_id="c4")
    rendered = render_clause(clause, [_pick(clause, "giữ phòng")], [clause], screening_complete=True)
    assert not any(flag.startswith("REFERENCED_") for flag in rendered.flags)
    assert "Phần được dẫn chiếu" not in rendered.potential_risks[0].reason


def test_unit_longer_than_limit_is_flagged_but_never_cut():
    text = "Người thuê " + "phải giữ gìn " * 100 + "phòng sạch."
    clause = make_clause(text)
    rendered = render_clause(clause, [_pick(clause, "phòng sạch")], [clause], screening_complete=True)
    assert "LONG_SOURCE_SENTENCE" in rendered.flags
    assert rendered.potential_risks[0].source_spans[0].source_text == text


def test_duplicate_pick_for_same_unit_and_type_is_rendered_once():
    clause = make_clause("Bên A giữ cọc khi trả phòng muộn và khi làm hỏng đồ.")
    rendered = render_clause(clause, [
        _pick(clause, "giữ cọc", "deposit_terms", "deposit"),
        _pick(clause, "làm hỏng đồ", "deposit_terms", "deposit"),
        _pick(clause, "giữ cọc", "penalty_or_compensation", "deposit"),
    ], [clause], screening_complete=True)
    assert [t.risk_type for t in rendered.traces] == ["deposit_terms", "penalty_or_compensation"]


CAP_NAMES = ["một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín", "mười"]


def test_cap_truncates_risks_to_eight_and_flags():
    clause = make_clause(" ".join(f"Bên A xử lý khoản phí {name}." for name in CAP_NAMES))
    picks = [_pick(clause, f"khoản phí {name}", "amount_basis", "electricity") for name in CAP_NAMES]
    rendered = render_clause(clause, picks, [clause], screening_complete=True)
    assert MAX_RISKS == 8 and len(rendered.potential_risks) == 8 and len(rendered.traces) == 8
    assert [(d.reason, d.trace.risk_type) for d in rendered.dropped] == [("risk_cap", "amount_basis")] * 2
    assert "RISK_CAP_TRUNCATED" in rendered.flags
    assert [d.trace.focus_start for d in rendered.dropped] == [
        _global_of(clause, picks[8].focus)[0], _global_of(clause, picks[9].focus)[0],
    ]


SEVEN_PAGES = [
    "Bên A thu phí theo hóa đơn,",
    "gồm điện và nước,",
    "kể cả phí khác. Bên B nộp phí khi nhận hóa đơn,",
    "trong vòng năm ngày,",
    "trừ trường hợp có thỏa thuận khác. Bên A giữ cọc nếu chậm,",
    "và không hoàn lại khoản đã nộp trước,",
    "nếu không có lý do chính đáng.",
]


def test_spans_over_eight_widen_to_whole_clause_and_keep_qualifiers():
    clause = make_clause(*SEVEN_PAGES, first_page=2)
    pick = _pick(clause, "thu phí", "amount_basis", "electricity",
                 related=("nộp phí khi nhận hóa đơn", "giữ cọc nếu chậm"))
    # three display units of three segments each: nine spans would not fit in one risk
    assert sum(len(unit_spans(clause, *display_unit(clause.source_text, *_global_of(clause, q))))
               for q in (pick.focus, *pick.related)) == 9
    rendered = render_clause(clause, [pick], [clause], screening_complete=True)
    (risk,) = rendered.potential_risks
    assert risk.source_spans == unit_spans(clause, 0, len(clause.source_text))
    assert len(risk.source_spans) == 7 and "RISK_SPANS_WIDENED_TO_CLAUSE" in rendered.flags
    shown = "\n".join(span.source_text for span in risk.source_spans)
    assert all(word in shown for word in ("trừ trường hợp", "không hoàn lại", "nếu không có lý do"))
    (trace,) = rendered.traces
    assert trace.display_mode == "clause_widened"
    assert (trace.focus_start, trace.focus_end) == _global_of(clause, pick.focus)
    assert (trace.focus_start, trace.focus_end) != (0, len(clause.source_text))
    _assert_nothing_lost(clause, rendered)


def test_spans_that_cannot_fit_drop_the_risk_instead_of_cutting_spans():
    clause = make_clause(*[f"đoạn {i} của một câu rất dài," for i in range(9)])
    rendered = render_clause(clause, [_pick(clause, "đoạn 4 của")], [clause], screening_complete=True)
    assert rendered.potential_risks == [] and rendered.traces == []
    assert [(d.reason, d.trace.display_mode) for d in rendered.dropped] == [("spans_exceeded", "unit")]
    assert "RISK_SPANS_EXCEEDED" in rendered.flags
    assert rendered.issue_explanation == NO_RISK_EXPLANATION


def test_trace_records_focus_location_and_aligns_with_risks():
    clause = make_clause("Bên A giữ cọc khi trả phòng muộn. Bên B nộp phí khi nhận hóa đơn.")
    rendered = render_clause(clause, [
        _pick(clause, "giữ cọc", "deposit_terms", "deposit"),
        _pick(clause, "nộp phí", "amount_basis", "electricity", origin="ai"),
    ], [clause], screening_complete=True)
    for risk, trace in zip(rendered.potential_risks, rendered.traces, strict=True):
        assert risk.description.startswith(RISK_CATALOG[trace.risk_type].label + ": ")
        assert risk.issue_code == trace.issue_code
        assert clause.source_text[trace.focus_start:trace.focus_end] in risk.description
    assert [t.origin for t in rendered.traces] == ["keyword", "ai"]
    assert all(t.display_mode == "unit" for t in rendered.traces)


def test_identical_questions_are_listed_once():
    clause = make_clause("Phí điện tính theo công tơ. Phí nước tính theo công tơ.")
    rendered = render_clause(clause, [
        RiskPick("electricity", "amount_basis", quote_in(clause, "theo công tơ", 0), (), "keyword"),
        RiskPick("water", "amount_basis", quote_in(clause, "theo công tơ", 1), (), "keyword"),
    ], [clause], screening_complete=True)
    template = RISK_CATALOG["amount_basis"]
    assert len(rendered.potential_risks) == 2
    assert rendered.student_questions == [fill(template.questions[0], "theo công tơ"),
                                          fill(template.questions[1], "theo công tơ")]


def test_every_first_question_precedes_any_second_and_the_list_stops_at_eight():
    names = CAP_NAMES[:5]
    types = ["deposit_terms", "amount_basis", "time_or_notice", "entry_privacy", "price_change"]
    clause = make_clause(" ".join(f"Bên A xử lý khoản phí {name}." for name in names))
    rendered = render_clause(
        clause, [_pick(clause, f"khoản phí {n}", t) for n, t in zip(names, types, strict=True)], [clause],
    screening_complete=True)
    focuses = [f"khoản phí {n}" for n in names]
    firsts = [fill(RISK_CATALOG[t].questions[0], f) for t, f in zip(types, focuses, strict=True)]
    seconds = [fill(RISK_CATALOG[t].questions[1], f) for t, f in zip(types, focuses, strict=True)]
    assert MAX_QUESTIONS == 8
    assert rendered.student_questions == (firsts + seconds)[:MAX_QUESTIONS]
    assert rendered.unclear_points == [
        fill(RISK_CATALOG[t].clarify, f) for t, f in zip(types[:4], focuses[:4], strict=True)
    ]


def test_no_picks_yields_no_risk_explanation():
    clause = make_clause("Bên A cho Bên B thuê phòng số 5.")
    rendered = render_clause(clause, [], [clause], screening_complete=True)
    assert rendered.issue_explanation == NO_RISK_EXPLANATION
    assert (rendered.potential_risks, rendered.unclear_points, rendered.student_questions) == ([], [], [])
    assert rendered.flags == frozenset() and rendered.traces == [] and rendered.dropped == []


def test_issue_explanation_counts_risks_and_lists_each_label_once_in_order():
    clause = make_clause(
        "Bên A giữ cọc khi trả phòng muộn. Bên B nộp phí khi nhận hóa đơn. Bên A giữ cọc khi hỏng đồ."
    )
    rendered = render_clause(clause, [
        _pick(clause, "giữ cọc khi trả", "deposit_terms", "deposit"),
        _pick(clause, "nộp phí", "amount_basis", "electricity"),
        _pick(clause, "giữ cọc khi hỏng", "deposit_terms", "deposit"),
    ], [clause], screening_complete=True)
    assert rendered.issue_explanation == (
        "Điều khoản có 3 điểm nên kiểm tra trước khi ký: Tiền cọc; Cách tính tiền."
    )


def test_quote_that_does_not_match_the_clause_text_is_rejected():
    clause = make_clause("Bên A giữ cọc khi trả phòng muộn.")
    forged = quote_in(clause, "giữ cọc").model_copy(update={"exact_quote": "giữ phòng"})
    with pytest.raises(ValueError, match="quote"):
        render_clause(clause, [RiskPick("deposit", "deposit_terms", forged, (), "keyword")], [clause], screening_complete=True)


def test_invariant_helper_rejects_injected_free_text():
    clause = make_clause("Tiền điện được tính theo chỉ số công tơ.")
    rendered = render_clause(
        clause, [_pick(clause, "theo chỉ số công tơ", "amount_basis", "electricity")], [clause],
    screening_complete=True)
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])
    risk = rendered.potential_risks[0]
    for update in ({"description": "Cách tính tiền: Tiền điện đã bị tính cao hơn."},
                   {"reason": risk.reason + " Chủ nhà chắc chắn tính sai."},
                   {"reason": "Tiền điện đã bị tính cao hơn. " + risk.reason}):
        forged = rendered_view(clause, rendered)
        forged.potential_risks = [risk.model_copy(update=update)]
        with pytest.raises(AssertionError):
            assert_closed_vocabulary(forged, [clause])
    forged = rendered_view(clause, rendered)
    forged.student_questions = ["Tiền điện đã bị tính cao hơn mức quy định đúng không?"]
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(forged, [clause])


# --- multi-page contracts: the qualifier lives in another segment than the quote -------------

def test_negation_on_the_previous_page_is_displayed_with_a_quote_on_the_next_page():
    clause = make_clause(PAGE_ONE, PAGE_TWO, first_page=5)
    rendered = render_clause(clause, [_pick(clause, "nếu chưa có văn bản đồng ý của chủ nhà",
                                            "condition_trigger", "tenant_obligation")], [clause], screening_complete=True)
    (risk,) = rendered.potential_risks
    assert [s.page_number for s in risk.source_spans] == [5, 6]
    assert "không được" in risk.source_spans[0].source_text
    assert "trừ cá cảnh nuôi trong bể kín" in risk.source_spans[1].source_text
    assert rendered.traces[0].focus_start >= segment_base(clause, 1)       # detection stays on page 6
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])
    _assert_nothing_lost(clause, rendered)


def test_exception_on_the_next_page_is_displayed_with_a_quote_on_the_first_page():
    clause = make_clause(PAGE_ONE, PAGE_TWO, first_page=5)
    rendered = render_clause(clause, [_pick(clause, "nuôi chó hoặc mèo", "responsibility_scope",
                                            "tenant_obligation")], [clause], screening_complete=True)
    (risk,) = rendered.potential_risks
    assert [s.page_number for s in risk.source_spans] == [5, 6]
    assert "trừ cá cảnh nuôi trong bể kín" in risk.source_spans[1].source_text
    assert rendered.traces[0].focus_end <= len(PAGE_ONE)                   # detection stays on page 5
    _assert_nothing_lost(clause, rendered)


def test_related_quote_on_another_page_adds_a_span_on_that_page():
    clause = make_clause("Người thuê trả tiền thuê đầu tháng.", "Bên A giữ cọc nếu chậm thanh toán.",
                         first_page=2)
    (risk,) = render_clause(clause, [_pick(
        clause, "trả tiền thuê", "time_or_notice", "repair", related=("giữ cọc nếu chậm thanh toán",),
    )], [clause], screening_complete=True).potential_risks
    assert [(s.page_number, s.segment_index) for s in risk.source_spans] == [(2, 0), (3, 1)]


def test_a_sentence_ending_on_the_page_break_does_not_drag_in_the_next_page():
    clause = make_clause("Người thuê không được nuôi chó trong phòng.", "Người thuê được nuôi cá cảnh.",
                         first_page=2)
    rendered = render_clause(clause, [_pick(clause, "nuôi cá cảnh")], [clause], screening_complete=True)
    assert [s.page_number for s in rendered.potential_risks[0].source_spans] == [3]


def test_khoan_reference_across_pages_adds_both_pages_and_a_traceable_block():
    clause = make_clause(
        "Điều 5. Phí dịch vụ.\n1. Bên A thu phí hằng tháng,",
        "kể cả phí vệ sinh.\n2. Bên B nộp phí đúng hạn, trừ trường hợp tại khoản 1.",
        clause_id="c5", first_page=7,
    )
    rendered = render_clause(clause, [_pick(clause, "nộp phí đúng hạn", "time_or_notice")], [clause], screening_complete=True)
    (risk,) = rendered.potential_risks
    assert sorted({s.page_number for s in risk.source_spans}) == [7, 8]
    assert ("Phần được dẫn chiếu — khoản 1 (cùng điều khoản): "
            "“1. Bên A thu phí hằng tháng,\nkể cả phí vệ sinh.”") in risk.reason
    assert "REFERENCED_PROVISION_INCLUDED" in rendered.flags
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])
    _assert_nothing_lost(clause, rendered)


# ---------------------------------------------------------------------------------------
# body_unit: a quote in the article body never drags the title into its display unit
# ---------------------------------------------------------------------------------------

def _body(text: str, focus: str) -> str:
    start = text.index(focus)
    left, right = body_unit(text, start, start + len(focus))
    return text[left:right]


def test_body_unit_leaves_out_a_title_line_that_has_no_sentence_end():
    text = "Điều 6. Sửa chữa và bảo trì\nBên thuê không được tự ý sửa chữa kết cấu phòng."
    assert display_unit(text, text.rindex("sửa chữa"), text.rindex("sửa chữa") + 8)[0] < text.index("Bên")
    assert _body(text, "sửa chữa kết cấu") == "Bên thuê không được tự ý sửa chữa kết cấu phòng."


def test_body_unit_equals_display_unit_when_the_quote_is_in_the_title_or_there_is_no_title():
    titled = "Điều 6. Sửa chữa và bảo trì\nBên thuê giữ phòng sạch sẽ."
    start = titled.index("bảo trì")
    assert body_unit(titled, start, start + 7) == display_unit(titled, start, start + 7)
    plain = "Bên thuê giữ phòng sạch sẽ, không được tự ý sửa chữa."
    start = plain.index("sửa chữa")
    assert body_unit(plain, start, start + 8) == display_unit(plain, start, start + 8)


def test_body_unit_across_pages_starts_on_the_body_page():
    clause = make_clause("Điều 6. Sửa chữa", "Bên thuê không được tự ý sửa chữa kết cấu phòng,",
                         "nếu chưa có văn bản đồng ý.", first_page=4)
    start = clause.source_text.index("sửa chữa kết cấu")
    spans = unit_spans(clause, *body_unit(clause.source_text, start, start + 8))
    assert [(s.page_number, s.segment_index) for s in spans] == [(5, 1), (6, 2)]


# ---------------------------------------------------------------------------------------
# The invariant helper ties unclear points and questions to the risks actually rendered
# ---------------------------------------------------------------------------------------

def _single_report():
    clause = make_clause("Tiền điện được tính theo chỉ số công tơ. Bên A giữ cọc khi trả phòng muộn.")
    rendered = render_clause(
        clause, [_pick(clause, "theo chỉ số công tơ", "amount_basis", "electricity")], [clause],
    screening_complete=True)
    return clause, rendered


def _forge(clause, rendered, **fields):
    view = rendered_view(clause, rendered)
    for name, value in fields.items():
        setattr(view, name, value)
    return view


def test_catalog_sentences_are_unique_across_risk_types():
    """The helper tells risk types apart by their sentences, so no two may be identical."""
    seen: dict[str, str] = {}
    for risk_type, template in RISK_CATALOG.items():
        for field, text in (("clarify", template.clarify), ("q1", template.questions[0]),
                            ("q2", template.questions[1])):
            assert text not in seen, f"{risk_type}.{field} repeats {seen[text]}"
            seen[text] = f"{risk_type}.{field}"


def test_helper_accepts_what_the_renderer_built_for_each_risk():
    clause, rendered = _single_report()
    assert_closed_vocabulary(rendered_view(clause, rendered), [clause])
    two = make_clause("Tiền điện được tính theo chỉ số công tơ. Bên A giữ cọc khi trả phòng muộn.")
    both = render_clause(two, [
        _pick(two, "theo chỉ số công tơ", "amount_basis", "electricity"),
        _pick(two, "giữ cọc", "deposit_terms", "deposit"),
    ], [two], screening_complete=True)
    assert_closed_vocabulary(rendered_view(two, both), [two])        # questions of both types are fine


@pytest.mark.parametrize("absent_type", [t for t in RISK_CATALOG if t != "amount_basis"])
def test_helper_rejects_questions_and_unclear_points_of_a_type_not_in_the_report(absent_type):
    clause, rendered = _single_report()
    template = RISK_CATALOG[absent_type]
    for foreign in (*(fill(q, "theo chỉ số công tơ") for q in template.questions),):
        with pytest.raises(AssertionError):                               # slot-less or filled alike
            assert_closed_vocabulary(
                _forge(clause, rendered, student_questions=[*rendered.student_questions, foreign]), [clause],
            )
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(
            _forge(clause, rendered,
                   unclear_points=[*rendered.unclear_points, fill(template.clarify, "theo chỉ số công tơ")]),
            [clause],
        )


def test_helper_rejects_a_slot_less_question_that_belongs_to_another_type():
    clause, rendered = _single_report()
    slot_less = RISK_CATALOG["discretion"].questions[1]
    assert "{focus}" not in slot_less and "«" not in slot_less
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(_forge(clause, rendered, student_questions=[slot_less]), [clause])


def test_helper_rejects_the_right_type_with_a_focus_that_no_rendered_risk_has():
    clause, rendered = _single_report()
    template = RISK_CATALOG["amount_basis"]
    other_focus = "giữ cọc"                          # real text of the clause, but not this risk's focus
    for forged in (
        _forge(clause, rendered, student_questions=[fill(template.questions[0], other_focus)]),
        _forge(clause, rendered, unclear_points=[fill(template.clarify, other_focus)]),
    ):
        with pytest.raises(AssertionError):
            assert_closed_vocabulary(forged, [clause])


def test_helper_rejects_repeated_and_excess_entries():
    clause, rendered = _single_report()
    first = rendered.student_questions[0]
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(_forge(clause, rendered, student_questions=[first, first]), [clause])
    with pytest.raises(AssertionError):
        assert_closed_vocabulary(
            _forge(clause, rendered, unclear_points=[rendered.unclear_points[0]] * 2), [clause],
        )
    names = CAP_NAMES[:5]
    types = ["deposit_terms", "amount_basis", "time_or_notice", "entry_privacy", "price_change"]
    many = make_clause(" ".join(f"Bên A xử lý khoản phí {name}." for name in names))
    five = render_clause(many, [_pick(many, f"khoản phí {n}", t) for n, t in zip(names, types, strict=True)], [many], screening_complete=True)
    assert_closed_vocabulary(rendered_view(many, five), [many])
    fifth = fill(RISK_CATALOG[types[4]].clarify, f"khoản phí {names[4]}")
    with pytest.raises(AssertionError):                               # more than MAX_UNCLEAR entries
        assert_closed_vocabulary(
            _forge(many, five, unclear_points=[*five.unclear_points, fifth]), [many],
        )
