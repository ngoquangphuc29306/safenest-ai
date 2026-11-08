"""Parent-side coverage validation: every invariant the parent can check from the page strings alone. Hostile drafts are
built with ``model_copy`` (which skips model validators) so the PARENT layer, not the DTO, is what rejects them."""

from types import SimpleNamespace

import pytest

from app.schemas.reviews import InputQualityEnum
from app.services.coverage_ledger import build_coverage_draft
from app.services.coverage_validation import CoverageInvalid, finalize_coverage, validate_coverage
from app.tests.coverage_fixtures import CANARY, case_b_blocks, run_case

ACCEPTABLE, DEGRADED = InputQualityEnum.ACCEPTABLE, InputQualityEnum.DEGRADED
# Điều 2 continues on page 2 and holds a verbatim Case B risk sentence on page 1, so the fake model accepts it.
CONTINUATION = [["Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.",
                 "Điều 2. Chấm dứt\nBên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê. Ngoài ra,"],
                ["lấy lại phòng bất cứ lúc nào.", "Điều 3. Giá\nBa triệu đồng."]]


def prepared(tmp_path, pages=None, **kw):
    run = run_case(tmp_path, pages, **kw)
    draft = build_coverage_draft(report=run.report, clauses=run.clauses, extraction=run.extraction, pages=run.pages,
                                 uncertain_pages=run.uncertain_pages, finding_clause_ids=run.bridged.finding_clause_ids,
                                 presentation_excluded=run.bridged.presentation_excluded_clause_ids)
    quotes = [SimpleNamespace(text=f["quote_candidate_text"], page=f["quote_candidate_page"]) for f in run.bridged.candidate["findings"]]
    return run, draft, quotes


def check(run, draft, quotes, quality=DEGRADED):
    validate_coverage(draft, pages=run.pages, uncertain_pages=run.uncertain_pages, finding_quotes=quotes, input_quality=quality)


def expect(code, run, draft, quotes, quality=DEGRADED):
    with pytest.raises(CoverageInvalid) as caught:
        check(run, draft, quotes, quality)
    assert caught.value.code == code and str(caught.value) == code


def with_entry(draft, index, **update):
    entries = list(draft.entries)
    entries[index] = entries[index].model_copy(update=update)
    return draft.model_copy(update={"entries": entries})


def with_extraction(draft, **update):
    return draft.model_copy(update={"extraction": draft.extraction.model_copy(update=update)})


def test_valid_draft_from_case_b_passes(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    check(run, draft, quotes, ACCEPTABLE)
    run, draft, quotes = prepared(tmp_path / "r", paraphrase=("deposit",))
    check(run, draft, quotes)


def test_finalize_maps_ordinals_to_backend_finding_ids(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    ids = [f"finding-{n}" for n in range(len(quotes))]
    ledger = finalize_coverage(draft, finding_ids=ids, pages=run.pages, uncertain_pages=run.uncertain_pages,
                               finding_quotes=quotes, input_quality=ACCEPTABLE)
    linked = {item.clause_id: item.finding_id for item in ledger.items if item.finding_id}
    assert list(linked.values()) == ids and list(linked) == list(run.bridged.finding_clause_ids)
    assert ledger.summary.risk_accepted == 4 and ledger.summary.no_risk_selected == 1
    assert (ledger.scope, ledger.legal_verification) == ("extracted_clauses", "not_performed")
    with pytest.raises(CoverageInvalid):
        finalize_coverage(draft, finding_ids=ids[:-1], pages=run.pages, uncertain_pages=run.uncertain_pages,
                          finding_quotes=quotes, input_quality=ACCEPTABLE)


def test_serialized_ledger_has_no_canary(tmp_path):
    run, draft, quotes = prepared(tmp_path, paraphrase=("deposit", "compensation"))
    ledger = finalize_coverage(draft, finding_ids=[f"finding-{n}" for n in range(len(quotes))], pages=run.pages,
                               uncertain_pages=run.uncertain_pages, finding_quotes=quotes, input_quality=DEGRADED)
    assert CANARY not in ledger.model_dump_json()


def test_duplicate_clause(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    expect("duplicate_clause", run, draft.model_copy(update={"entries": [draft.entries[0], *draft.entries[:-1]]}), quotes)


def test_entry_order(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    entries = list(draft.entries)
    entries[0], entries[1] = entries[1], entries[0]
    expect("entry_order", run, draft.model_copy(update={"entries": entries}), quotes)


def test_span_out_of_bounds(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    segment = draft.entries[4].segments[0]
    big = segment.model_copy(update={"page_end": 10**6, "block_end": 10**6})
    expect("span_out_of_bounds", run, with_entry(draft, 4, segments=[big]), quotes)


def test_spans_overlap(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    second = draft.entries[2].segments[0]
    moved = second.model_copy(update={"page_start": second.page_start - 5})
    expect("spans_overlap", run, with_entry(draft, 2, segments=[moved]), quotes)


def test_quote_text_and_status_must_match_the_page(tmp_path):
    run, draft, quotes = prepared(tmp_path, paraphrase=("deposit",))
    index = next(i for i, e in enumerate(draft.entries) if e.outcome == "risk_rejected")
    quote = draft.entries[index].quote
    expect("quote_mismatch", run, with_entry(draft, index, quote=quote.model_copy(update={"text": quote.text + " Thêm."})), quotes)
    expect("quote_mismatch", run, with_entry(draft, index, quote=quote.model_copy(update={"quote_status": "uncertain"})), quotes)
    expect("quote_mismatch", run, with_entry(draft, index, quote=quote.model_copy(update={"page": 2})), quotes)


@pytest.mark.parametrize("ordinal", [0, 9])
def test_finding_ordinals_must_be_a_permutation(tmp_path, ordinal):
    run, draft, quotes = prepared(tmp_path)
    index = next(i for i, e in enumerate(draft.entries) if e.finding_ordinal == 1)
    expect("finding_link", run, with_entry(draft, index, finding_ordinal=ordinal), quotes)


def test_finding_quote_must_lie_inside_its_clause(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    expect("finding_link", run, draft, list(reversed(quotes)))
    expect("finding_link", run, draft, quotes[:-1])


def test_multi_segment_clause_validates_finding_quote_on_its_second_page(tmp_path):
    run, draft, quotes = prepared(tmp_path, CONTINUATION)
    index = next(i for i, e in enumerate(draft.entries) if len(e.segments) == 2)
    assert draft.entries[index].outcome == "risk_accepted"
    ordinal = draft.entries[index].finding_ordinal
    on_second_page = [*quotes]
    on_second_page[ordinal] = SimpleNamespace(text="lấy lại phòng bất cứ lúc nào.", page=2)
    check(run, draft, on_second_page)


def test_finding_quote_outside_every_segment_is_rejected(tmp_path):
    run, draft, quotes = prepared(tmp_path, CONTINUATION)
    ordinal = next(e.finding_ordinal for e in draft.entries if len(e.segments) == 2)
    outside = [*quotes]
    outside[ordinal] = SimpleNamespace(text="Ba triệu đồng.", page=2)  # Điều 3, on the same page but another clause
    expect("finding_link", run, draft, outside)


def test_summary_counters_must_match_the_pages(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    expect("summary_mismatch", run, with_extraction(draft, pages=2), quotes)


def test_gaps_and_article_numbers_are_recomputed(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    expect("gap_mismatch", run, with_extraction(draft, numbering_gap_count=1, numbering_gaps=[9]), quotes)
    expect("gap_mismatch", run, with_entry(draft, 1, article_number=7), quotes)


def test_preamble_class_must_equal_the_recomputed_one(tmp_path):
    run, draft, quotes = prepared(tmp_path, case_b_blocks(title="Bên B phải trả phí dịch vụ 200.000 đồng"))
    lighter = draft.extraction.preamble.model_copy(update={"classification": "title_only"})
    expect("preamble_mismatch", run, with_extraction(draft, preamble=lighter), quotes)


def test_ocr_uncertain_entry_must_be_on_an_uncertain_page(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    expect("uncertain_page_mismatch", run, with_entry(draft, 0, source="ocr_uncertain"), quotes)


def test_a_clause_on_an_uncertain_page_cannot_be_presented_as_clear(tmp_path):
    run, draft, quotes = prepared(tmp_path, uncertain=(0, 3, 20, 30))
    index = next(i for i, e in enumerate(draft.entries) if e.article_number == 1)
    assert draft.entries[index].source == "ocr_uncertain"
    forged = with_entry(draft, index, source="clear", quote=None, quote_scope="none")
    expect("uncertain_page_mismatch", run, forged, quotes)


def test_the_uncertain_span_count_cannot_be_understated_or_invented(tmp_path):
    run, draft, quotes = prepared(tmp_path, uncertain=(0, 3, 20, 30))
    expect("uncertain_page_mismatch", run, with_extraction(draft, uncertain_spans=0), quotes)
    clean_run, clean_draft, clean_quotes = prepared(tmp_path / "clean")
    expect("uncertain_page_mismatch", clean_run, with_extraction(clean_draft, uncertain_spans=2), clean_quotes)


def test_structure_must_match_the_page_headings(tmp_path):
    run, draft, quotes = prepared(tmp_path, case_b_blocks(title=False))
    expect("structure_mismatch", run, with_extraction(draft, structure="no_article_headings"), quotes)


def test_acceptable_quality_is_refused_when_coverage_requires_degraded(tmp_path):
    run, draft, quotes = prepared(tmp_path, case_b_blocks(title="Căn cứ Bộ luật Dân sự năm 2015"))
    expect("quality_inconsistent", run, draft, quotes, ACCEPTABLE)
    check(run, draft, quotes, DEGRADED)


# --- review fixes (I3, I4) ------------------------------------------------------------------------------------------
def test_a_dropped_clause_whose_heading_is_on_the_page_is_rejected(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    last = draft.entries[-1]
    assert last.finding_ordinal == len(quotes) - 1
    hostile = draft.model_copy(update={"entries": draft.entries[:-1],
                                       "extraction": draft.extraction.model_copy(update={"clauses_extracted": 4})})
    expect("clause_missing", run, hostile, quotes[:-1], ACCEPTABLE)


def test_several_headings_in_one_block_still_validate(tmp_path):
    run, draft, quotes = prepared(tmp_path, [["Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.\nĐiều 2. Giá\nBa triệu đồng mỗi tháng."]],
                                  reasoner=False)
    assert len(draft.entries) == 2
    check(run, draft, quotes)


@pytest.mark.parametrize("blocks", [
    [["  Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "\tĐiều 2. Giá\nBa triệu đồng mỗi tháng."]],
    [["Điều 1. Đối tượng\nBên A cho Bên B thuê phòng.\n   Điều 2. Giá\nBa triệu đồng mỗi tháng."]],
])
def test_indented_article_headings_still_validate(tmp_path, blocks):
    # OCR often indents "Điều N."; the splitter anchors the clause after the indentation, so must the J1 check.
    run, draft, quotes = prepared(tmp_path, blocks, reasoner=False)
    assert len(draft.entries) == 2
    check(run, draft, quotes)


def test_article_zero_is_a_legitimate_heading(tmp_path):
    run, draft, quotes = prepared(tmp_path, [["Điều 0. Định nghĩa\nCác từ ngữ dưới đây được hiểu như sau.",
                                              "Điều 1. Đối tượng\nBên A cho Bên B thuê phòng."]], reasoner=False)
    assert [entry.article_number for entry in draft.entries] == [0, 1]
    check(run, draft, quotes)


# --- quote presence and quote_scope follow the source segments (owner requirement, batch 2) -------------------------
def test_an_entry_that_needs_a_quote_must_carry_it(tmp_path):
    run, draft, quotes = prepared(tmp_path, paraphrase=("deposit",))
    index = next(i for i, e in enumerate(draft.entries) if e.outcome == "risk_rejected")
    expect("quote_mismatch", run, with_entry(draft, index, quote=None, quote_scope="none"), quotes)


def test_a_single_segment_clause_must_be_quoted_whole(tmp_path):
    run, draft, quotes = prepared(tmp_path, paraphrase=("deposit",))
    index = next(i for i, e in enumerate(draft.entries) if e.outcome == "risk_rejected")
    expect("quote_mismatch", run, with_entry(draft, index, quote_scope="first_segment"), quotes)


def test_a_clean_entry_must_not_carry_a_quote(tmp_path):
    run, draft, quotes = prepared(tmp_path)
    index = next(i for i, e in enumerate(draft.entries) if e.outcome == "no_risk_selected")
    from app.schemas.coverage import CoverageQuote
    from app.services.review_quotes import verify_quote

    span = draft.entries[index].segments[0]
    text = run.pages[span.page][span.page_start:span.page_end]
    status = verify_quote(text, span.page, run.pages, run.uncertain_pages).quote_status.value
    own = CoverageQuote(text=text, page=span.page, quote_status=status)  # verbatim and correct, but not allowed here
    expect("quote_mismatch", run, with_entry(draft, index, quote=own, quote_scope="clause"), quotes)
