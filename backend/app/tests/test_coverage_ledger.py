"""Deterministic Coverage Ledger construction (child side) over the REAL AI core, Report Bridge and clause splitter."""

import pytest

from app.schemas.reviews import InputQualityEnum
from app.services.coverage_ledger import (
    article_number_of,
    block_page_offsets,
    build_coverage_draft,
    numbering_gaps,
    quality_floor,
)
from app.tests.coverage_fixtures import CANARY, TITLE, case_b_blocks, run_case


def draft_of(run, *, presentation_excluded=None):
    return build_coverage_draft(
        report=run.report, clauses=run.clauses, extraction=run.extraction, pages=run.pages,
        uncertain_pages=run.uncertain_pages, finding_clause_ids=run.bridged.finding_clause_ids,
        presentation_excluded=run.bridged.presentation_excluded_clause_ids if presentation_excluded is None
        else presentation_excluded)


def by_article(draft):
    return {entry.article_number: entry for entry in draft.entries}


def test_every_clause_has_exactly_one_entry(tmp_path):
    run = run_case(tmp_path)
    draft = draft_of(run)
    assert [entry.clause_id for entry in draft.entries] == [clause.clause_id for clause in run.clauses]
    keys = [(e.segments[0].page, e.segments[0].page_start) for e in draft.entries]
    assert keys == sorted(keys)
    ends = [(e.segments[-1].page, e.segments[-1].page_end) for e in draft.entries]
    assert all(end <= start for end, start in zip(ends, keys[1:], strict=False))
    assert draft.extraction.clauses_extracted == len(run.clauses) == 5


def test_case_b_perfect_model_states(tmp_path):
    draft = draft_of(run_case(tmp_path))
    entries = by_article(draft)
    assert (entries[1].outcome, entries[1].completion, entries[1].incomplete_reasons) == ("no_risk_selected", "complete", [])
    assert [entries[n].outcome for n in (2, 3, 4, 5)] == ["risk_accepted"] * 4
    assert [entries[n].finding_ordinal for n in (2, 3, 4, 5)] == [0, 1, 2, 3]
    assert entries[1].finding_ordinal is None and entries[1].quote is None
    assert draft.extraction.numbering_gaps == [] and draft.extraction.structure == "article_headings"


def test_rejected_deposit_is_visible_in_coverage(tmp_path):
    entry = by_article(draft_of(run_case(tmp_path, paraphrase=("deposit",))))[2]
    assert (entry.outcome, entry.completion, entry.incomplete_reasons) == ("risk_rejected", "incomplete", ["items_rejected"])
    assert entry.finding_ordinal is None and entry.quote_scope == "clause"
    assert "không hoàn lại tiền cọc" in entry.quote.text and entry.quote.quote_status == "verified"


def test_mixed_accepted_and_rejected_stays_incomplete(tmp_path):
    entry = by_article(draft_of(run_case(tmp_path, paraphrase=("compensation",))))[4]
    assert (entry.outcome, entry.completion) == ("risk_accepted", "incomplete")
    assert "items_rejected" in entry.incomplete_reasons and entry.finding_ordinal is not None


def test_all_not_screened_without_reasoner(tmp_path):
    # Without the model the AI core still picks deterministic keyword risks: those clauses are risk_accepted but INCOMPLETE.
    draft = draft_of(run_case(tmp_path, reasoner=False))
    assert {entry.outcome for entry in draft.entries} <= {"not_screened", "risk_accepted"}
    assert any(entry.outcome == "not_screened" for entry in draft.entries)
    assert all(entry.completion == "incomplete" and "no_reasoner" in entry.incomplete_reasons for entry in draft.entries)
    assert quality_floor(draft) == InputQualityEnum.DEGRADED


def test_missing_ocr_clause_creates_no_entry_and_records_gap(tmp_path):
    draft = draft_of(run_case(tmp_path, case_b_blocks(drop=(3,))))
    assert len(draft.entries) == 4 and 3 not in by_article(draft)
    assert (draft.extraction.numbering_gap_count, draft.extraction.numbering_gaps) == (1, [3])
    assert quality_floor(draft) == InputQualityEnum.DEGRADED


def test_uncertain_span_marks_source_ocr_uncertain(tmp_path):
    run = run_case(tmp_path, uncertain=(0, 3, 20, 30))  # block 3 = Điều 3
    draft = draft_of(run)
    entry = by_article(draft)[3]
    assert entry.source == "ocr_uncertain" and draft.extraction.uncertain_spans == 1
    assert entry.quote is not None and entry.quote.quote_status == "uncertain"
    # Page-level, like verify_quote: the neighbours on the same page cannot be presented as confidently clear either.
    assert {e.source for e in draft.entries} == {"ocr_uncertain"}


def test_only_clauses_on_the_uncertain_page_are_ocr_uncertain(tmp_path):
    pages = [["Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "Điều 2. Giá\nBa triệu đồng mỗi tháng."],
             ["Điều 3. Thời hạn\nMười hai tháng kể từ ngày ký."]]
    draft = draft_of(run_case(tmp_path, pages, reasoner=False, uncertain=(0, 0, 20, 30)))
    assert {n: e.source for n, e in by_article(draft).items()} == {1: "ocr_uncertain", 2: "ocr_uncertain", 3: "clear"}
    assert draft.extraction.uncertain_spans == 1


def test_page_continuation_clause_records_every_segment(tmp_path):
    pages = [["Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "Điều 2. Chấm dứt\nBên A được đơn phương chấm dứt hợp đồng,"],
             ["lấy lại phòng bất cứ lúc nào.", "Điều 3. Giá\nBa triệu đồng."]]
    run = run_case(tmp_path, pages, reasoner=False)
    draft = draft_of(run)
    entry = by_article(draft)[2]
    assert len(draft.entries) == 3 and [s.page for s in entry.segments] == [1, 2]
    clause = next(c for c in run.clauses if c.clause_id == entry.clause_id)
    for span, segment in zip(entry.segments, clause.source_segments, strict=True):
        assert run.pages[span.page][span.page_start:span.page_end] == segment.source_text
    assert entry.quote_scope == "first_segment" and entry.quote.text == clause.source_segments[0].source_text


def test_page_coordinates_slice_equals_segment_text(tmp_path):
    run = run_case(tmp_path)
    offsets = block_page_offsets(run.extraction)
    for entry, clause in zip(draft_of(run).entries, run.clauses, strict=True):
        for span, segment in zip(entry.segments, clause.source_segments, strict=True):
            assert span.page_start == offsets[(span.page, span.block_index)] + segment.start_offset
            assert run.pages[span.page][span.page_start:span.page_end] == segment.source_text


def test_unstructured_document_is_covered_once_per_clause(tmp_path):
    run = run_case(tmp_path, [["Bên A cho Bên B thuê phòng.", "Tiền thuê trả hằng tháng."]], reasoner=False)
    draft = draft_of(run)
    assert len(draft.entries) == len(run.clauses) == 2 and draft.extraction.structure == "no_article_headings"
    assert draft.extraction.preamble.classification == "none" and quality_floor(draft) == InputQualityEnum.DEGRADED


def test_presentation_excluded_adds_reason(tmp_path):
    run = run_case(tmp_path)
    target = by_article(draft_of(run))[3].clause_id
    entry = by_article(draft_of(run, presentation_excluded={target}))[3]
    assert entry.outcome == "risk_accepted" and entry.completion == "incomplete"
    assert entry.incomplete_reasons == ["presentation_excluded"] and entry.quote is not None


@pytest.mark.parametrize(("blocks", "expected"), [
    (case_b_blocks(), InputQualityEnum.ACCEPTABLE),                                                  # pure title
    (case_b_blocks(title="Bên A: Nguyễn Văn A\nBên B: Trần Thị B"), InputQualityEnum.ACCEPTABLE),   # party details
    (case_b_blocks(title="Bên B phải trả phí dịch vụ 200.000 đồng"), InputQualityEnum.DEGRADED),     # substantive
    (case_b_blocks(title="Căn cứ Bộ luật Dân sự năm 2015"), InputQualityEnum.DEGRADED),               # unclassified (U4)
    (case_b_blocks(title=False), InputQualityEnum.ACCEPTABLE),
])
def test_quality_floor_matrix(tmp_path, blocks, expected):
    assert quality_floor(draft_of(run_case(tmp_path, blocks))) == expected


def test_preamble_text_is_never_copied(tmp_path):
    preamble = "Bên A: Nguyễn Văn Riêng Tư\nBên B: Trần Thị Bảo Mật"
    draft = draft_of(run_case(tmp_path, case_b_blocks(title=preamble)))
    assert draft.extraction.preamble.classification == "party_details" and draft.extraction.preamble.pages == 1
    dumped = draft.model_dump_json()
    assert "Riêng Tư" not in dumped and "Bảo Mật" not in dumped and TITLE not in dumped


def test_draft_contains_no_model_text(tmp_path):
    run = run_case(tmp_path, paraphrase=("deposit", "compensation", "privacy"))
    assert CANARY not in draft_of(run).model_dump_json()


def test_report_and_clauses_must_match(tmp_path):
    run = run_case(tmp_path)
    with pytest.raises(ValueError):
        build_coverage_draft(report=run.report, clauses=run.clauses[:-1], extraction=run.extraction, pages=run.pages,
                             uncertain_pages=run.uncertain_pages, finding_clause_ids=run.bridged.finding_clause_ids,
                             presentation_excluded=())
    with pytest.raises(ValueError):
        build_coverage_draft(report=run.report, clauses=run.clauses, extraction=run.extraction, pages=run.pages,
                             uncertain_pages=run.uncertain_pages, finding_clause_ids=tuple(reversed(run.bridged.finding_clause_ids)),
                             presentation_excluded=())


def test_helpers():
    assert article_number_of("Điều 12. Giá thuê\n…") == 12 and article_number_of("Bên A cho thuê") is None
    assert numbering_gaps([1, 2, 4, 6]) == [3, 5] and numbering_gaps([2, 3]) == [1] and numbering_gaps([]) == []
    assert numbering_gaps([1, 500]) == []  # implausible numbering is not turned into hundreds of gaps
