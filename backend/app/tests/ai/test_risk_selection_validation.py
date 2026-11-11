"""Hard validation of a model risk selection, item by item (Phase 1, Task 9).

Only objective checks: the quote is exactly one place in exactly one hashed segment, display
units do not collide, and reference quotes are verbatim. Nothing here judges meaning.
"""

import unicodedata
from uuid import uuid4

import pytest

from app.schemas.contract_legal_queries import ClauseSourceSegment, ContractClause
from app.schemas.contract_risk_selection import RiskSelectionCandidate
from app.schemas.legal_chunker import SourceSpan
from app.schemas.mvp_contract_review import MvpReferenceContext
from app.services.contract_risk_presentation import LEGAL_OBSERVATION_TEXT, body_unit, segment_base
from app.services.legal_reasoning_mvp import (
    SelectionValidation,
    _bind_exact,
    validate_risk_selection,
)
from app.tests.ai.risk_report_invariants import make_clause

TEXT = "Bên A giữ cọc khi trả phòng muộn. Tiền điện tính theo công tơ, trừ khi hai bên thỏa thuận khác."


def item(focus, risk_type="deposit_terms", topic="deposit", related=()):
    return {"issue_code": topic, "risk_type": risk_type, "focus_quote": focus,
            "related_quotes": list(related)}


def candidate(*items, notes=()):
    return RiskSelectionCandidate.model_validate({"items": list(items), "legal_notes": list(notes)})


def reference(text, **overrides):
    values = dict(namespace_id="ns", chunk_id="ch", document_id="doc-1", source_sha256="b" * 64,
                  scope_id="scope-1", source_span=SourceSpan(block_index=0, start=0, end=len(text)),
                  excerpt=text)
    values.update(overrides)
    return MvpReferenceContext(**values)


def run(clause, *items, notes=(), references=()):
    return validate_risk_selection(clause, candidate(*items, notes=notes), list(references))


def test_valid_items_become_ai_picks_with_exact_local_offsets():
    clause = make_clause(TEXT)
    result = run(clause, item("giữ cọc"), item("tính theo công tơ", "amount_basis", "electricity"))
    assert isinstance(result, SelectionValidation) and result.rejected_items == 0
    assert [(p.issue_code, p.risk_type, p.origin, p.related) for p in result.picks] == [
        ("deposit", "deposit_terms", "ai", ()), ("electricity", "amount_basis", "ai", ()),
    ]
    for pick in result.picks:
        segment = clause.source_segments[pick.focus.segment_index]
        assert segment.source_text[pick.focus.start_offset:pick.focus.end_offset] == pick.focus.exact_quote


def test_related_quotes_are_bound_and_kept_in_order():
    clause = make_clause(TEXT)
    (pick,) = run(clause, item("tính theo công tơ", "amount_basis", "electricity",
                               related=("giữ cọc",))).picks
    assert [q.exact_quote for q in pick.related] == ["giữ cọc"]


def test_duplicate_focus_occurrence_is_rejected():
    clause = make_clause("Phí điện tính theo công tơ. Phí nước tính theo công tơ.")
    result = run(clause, item("theo công tơ", "amount_basis", "electricity"))
    assert (result.picks, result.rejected_items) == ([], 1)


def test_focus_crossing_a_segment_boundary_is_rejected():
    clause = make_clause("Người thuê được nuôi mèo nếu chưa", "có văn bản đồng ý của chủ nhà.")
    joined = clause.source_text
    assert "chưa\ncó" in joined
    result = run(clause, item("nếu chưa\ncó văn bản", "condition_trigger", "tenant_obligation"))
    assert (result.picks, result.rejected_items) == ([], 1)


def test_unicode_form_mismatch_fails_closed():
    nfd = unicodedata.normalize("NFD", "Bên A giữ cọc khi trả phòng muộn.")
    clause = make_clause(nfd)
    assert unicodedata.normalize("NFC", "giữ cọc") not in clause.source_text
    assert run(clause, item(unicodedata.normalize("NFC", "giữ cọc"))).rejected_items == 1
    assert run(clause, item(unicodedata.normalize("NFD", "giữ cọc"))).rejected_items == 0


def test_quote_in_a_segment_without_a_hash_is_rejected():
    segment = ClauseSourceSegment(page_number=1, block_index=0, start_offset=0, end_offset=len(TEXT),
                                  source_text=TEXT, source_sha256=None)
    clause = ContractClause(
        clause_id="c1", contract_id=uuid4(), source_text=TEXT, page_number=1, block_index=0,
        start_offset=0, end_offset=len(TEXT), clause_type="article", legal_issues=[],
        review_flags=[], source_segments=[segment],
    )
    with pytest.raises(ValueError, match="quote_source_hash_missing"):
        _bind_exact(clause, "giữ cọc")
    assert run(clause, item("giữ cọc")).rejected_items == 1


def test_bind_exact_reports_why_a_quote_is_refused():
    clause = make_clause("Phí điện tính theo công tơ. Phí nước tính theo công tơ.")
    with pytest.raises(ValueError, match="quote_unmatched_or_ambiguous"):
        _bind_exact(clause, "theo công tơ")
    with pytest.raises(ValueError, match="quote_unmatched_or_ambiguous"):
        _bind_exact(clause, "không có trong hợp đồng")


@pytest.mark.parametrize("focus", [" giữ cọc", "giữ cọc ", "giữ cọc\n"])
def test_quote_with_edge_whitespace_is_rejected(focus):
    clause = make_clause("Bên A giữ cọc \nkhi trả phòng muộn. Tiền điện tính theo công tơ.")
    assert run(clause, item(focus)).rejected_items == 1


def test_quote_in_a_segment_beyond_the_supported_index_is_rejected_not_raised():
    # The supported index is MAX_SEGMENTS - 1 = 49 (it was 7 before W1-T3): the 51st segment is still refused cleanly.
    clause = make_clause(*[f"đoạn {i} của một câu rất dài," for i in range(50)], "giữ cọc khi trả phòng muộn.")
    result = run(clause, item("giữ cọc khi trả"))
    assert (result.picks, result.rejected_items) == ([], 1)


def test_possible_conflict_needs_a_related_quote():
    clause = make_clause(TEXT)
    assert run(clause, item("giữ cọc", "possible_conflict")).rejected_items == 1
    ok = run(clause, item("giữ cọc", "possible_conflict", related=("tính theo công tơ",)))
    assert (len(ok.picks), ok.rejected_items) == (1, 0)


def test_related_quote_in_the_focus_unit_or_repeated_is_rejected():
    clause = make_clause(TEXT)
    same_unit = item("giữ cọc", related=("trả phòng muộn",))
    assert run(clause, same_unit).rejected_items == 1
    twice = item("giữ cọc", related=("tính theo công tơ", "trừ khi hai bên"))
    assert run(clause, twice).rejected_items == 1                    # both live in one unit
    assert run(clause, item("giữ cọc", related=("tính theo công tơ",))).rejected_items == 0


def test_related_quote_that_is_not_in_the_clause_rejects_the_item():
    clause = make_clause(TEXT)
    assert run(clause, item("giữ cọc", related=("một câu không có trong hợp đồng",))).rejected_items == 1


def test_same_unit_and_type_is_a_duplicate_but_another_type_is_not():
    clause = make_clause(TEXT)
    result = run(clause, item("giữ cọc"), item("trả phòng muộn"),
                 item("giữ cọc", "penalty_or_compensation", "compensation"))
    assert [p.risk_type for p in result.picks] == ["deposit_terms", "penalty_or_compensation"]
    assert result.rejected_items == 1


def test_one_bad_item_does_not_reject_a_good_item():
    clause = make_clause(TEXT)
    result = run(clause, item("không có trong hợp đồng"), item("tính theo công tơ", "amount_basis", "electricity"))
    assert (len(result.picks), result.rejected_items) == (1, 1)
    assert result.picks[0].focus.exact_quote == "tính theo công tơ"


def test_topic_without_keyword_evidence_and_price_change_are_accepted():
    clause = make_clause("Giá thuê sẽ được cập nhật theo thị trường mỗi quý.")
    result = run(clause, item("cập nhật theo thị trường", "price_change", "price_change"),
                 item("mỗi quý", "time_or_notice", "deposit"))
    assert (len(result.picks), result.rejected_items) == (2, 0)


def test_empty_selection_is_valid_and_not_a_rejection():
    result = run(make_clause(TEXT))
    assert (result.picks, result.observations, result.rejected_items, result.rejected_notes) == ([], [], 0, 0)


# --- legal notes -------------------------------------------------------------------------

EXCERPT = "Bên cho thuê không được chấm dứt hợp đồng, trừ trường hợp tại khoản 2."


def note(quote, index=0):
    return {"reference_index": index, "exact_quote": quote}


def test_note_observation_is_fixed_text_bound_to_the_reference():
    clause, ref = make_clause(TEXT), reference(EXCERPT)
    result = run(clause, notes=[note(EXCERPT)], references=[ref])
    (observation,) = result.observations
    assert observation.observation == LEGAL_OBSERVATION_TEXT and observation.exact_quote == EXCERPT
    assert (observation.reference_index, observation.document_id, observation.source_sha256,
            observation.scope_id, observation.basis, observation.legal_status) == (
        0, "doc-1", "b" * 64, "scope-1", "source_checked_reference", ref.legal_status,
    )


def test_note_with_a_bad_index_is_dropped_and_others_are_kept():
    clause, ref = make_clause(TEXT), reference(EXCERPT)
    result = run(clause, notes=[note(EXCERPT, 1), note(EXCERPT, 0)], references=[ref])
    assert (len(result.observations), result.rejected_notes) == (1, 1)
    assert run(clause, notes=[note(EXCERPT, 0)], references=[]).rejected_notes == 1


def test_note_quote_must_be_verbatim_and_keep_the_exception_of_its_sentence():
    clause, ref = make_clause(TEXT), reference(EXCERPT)
    invented = run(clause, notes=[note("Bên cho thuê được chấm dứt hợp đồng bất cứ lúc nào")], references=[ref])
    assert (invented.observations, invented.rejected_notes) == ([], 1)
    cut = run(clause, notes=[note("Bên cho thuê không được chấm dứt hợp đồng")], references=[ref])
    assert (cut.observations, cut.rejected_notes) == ([], 1)         # drops "trừ trường hợp ..."


def test_good_items_survive_when_notes_are_rejected():
    clause = make_clause(TEXT)
    result = run(clause, item("giữ cọc"), notes=[note("không có trong tài liệu")], references=[reference(EXCERPT)])
    assert (len(result.picks), result.rejected_items, result.rejected_notes) == (1, 0, 1)


def test_focus_offsets_are_global_safe_for_picks_on_later_segments():
    clause = make_clause("Điều 5. Phí.", "Bên A thu phí hằng tháng.", first_page=3)
    (pick,) = run(clause, item("thu phí", "amount_basis", "electricity")).picks
    assert pick.focus.segment_index == 1
    start = segment_base(clause, 1) + pick.focus.start_offset
    assert clause.source_text[start:start + len("thu phí")] == "thu phí"
    assert body_unit(clause.source_text, start, start + 7)[0] >= segment_base(clause, 1)
