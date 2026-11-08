"""Coverage Ledger DTOs (schema v1.1 design, spec section 4): model-level invariants. Pure; no I/O."""

from typing import get_args

import pytest
from pydantic import ValidationError

from app.schemas.coverage import (
    COVERAGE_REASON_ORDER,
    MAX_COVERAGE_ENTRIES,
    CoverageDraft,
    CoverageDraftEntry,
    CoverageEntry,
    CoverageExtraction,
    CoverageLedger,
    CoveragePreamble,
    CoverageQuote,
    CoverageSpan,
    CoverageSummary,
    summarize,
)
from app.schemas.mvp_contract_review import ScreeningIncompleteReason
from app.schemas.reviews import QuoteStatusEnum

CLAUSE = "a" * 64


def span(page=1, start=0, end=10, block=0):
    return CoverageSpan(page=page, page_start=start, page_end=end, block_index=block, block_start=start, block_end=end)


def draft_entry(**overrides):
    values = dict(clause_id=CLAUSE, article_number=1, segments=[span()], outcome="no_risk_selected", completion="complete",
                  incomplete_reasons=[], source="clear", finding_ordinal=None, quote=None, quote_scope="none")
    values.update(overrides)
    return CoverageDraftEntry(**values)


def ledger_entry(**overrides):
    values = dict(clause_id=CLAUSE, article_number=1, segments=[span()], outcome="no_risk_selected", completion="complete",
                  incomplete_reasons=[], source="clear", finding_id=None, quote=None, quote_scope="none")
    values.update(overrides)
    return CoverageEntry(**values)


def extraction(clauses=1, **overrides):
    values = dict(pages=1, clauses_extracted=clauses, structure="article_headings", uncertain_spans=0, numbering_gap_count=0,
                  numbering_gaps=[], preamble=CoveragePreamble(classification="none", pages=0, end_page_offset=0))
    values.update(overrides)
    return CoverageExtraction(**values)


def test_reason_vocabulary_is_the_ai_core_enum_plus_presentation_excluded():
    assert COVERAGE_REASON_ORDER == (*get_args(ScreeningIncompleteReason), "presentation_excluded")
    assert len(COVERAGE_REASON_ORDER) == 9 and MAX_COVERAGE_ENTRIES == 20


@pytest.mark.parametrize("reasons", [["items_rejected", "items_rejected"], ["items_rejected", "budget_exhausted"]])
def test_reasons_must_be_unique_and_in_canonical_order(reasons):
    with pytest.raises(ValidationError):
        draft_entry(outcome="risk_rejected", completion="incomplete", incomplete_reasons=reasons)


def test_j3_no_risk_selected_requires_complete_without_reasons():
    with pytest.raises(ValidationError):
        draft_entry(completion="incomplete", incomplete_reasons=["budget_exhausted"])


@pytest.mark.parametrize(("completion", "reasons"), [("complete", ["budget_exhausted"]), ("incomplete", [])])
def test_j7_incomplete_iff_reasons(completion, reasons):
    with pytest.raises(ValidationError):
        draft_entry(outcome="risk_accepted", completion=completion, incomplete_reasons=reasons, finding_ordinal=0)


def test_j4_risk_rejected_requires_items_rejected_and_no_finding():
    with pytest.raises(ValidationError):
        draft_entry(outcome="risk_rejected", completion="incomplete", incomplete_reasons=["budget_exhausted"])
    with pytest.raises(ValidationError):
        draft_entry(outcome="risk_rejected", completion="incomplete", incomplete_reasons=["items_rejected"], finding_ordinal=0)
    draft_entry(outcome="risk_rejected", completion="incomplete", incomplete_reasons=["items_rejected"])


def test_j5_not_screened_requires_reason_without_items_rejected_and_no_finding():
    with pytest.raises(ValidationError):
        draft_entry(outcome="not_screened", completion="complete", incomplete_reasons=[])
    with pytest.raises(ValidationError):
        draft_entry(outcome="not_screened", completion="incomplete", incomplete_reasons=["items_rejected"])
    with pytest.raises(ValidationError):
        draft_entry(outcome="not_screened", completion="incomplete", incomplete_reasons=["no_reasoner"], finding_ordinal=0)
    draft_entry(outcome="not_screened", completion="incomplete", incomplete_reasons=["no_reasoner"])


def test_j6_risk_accepted_may_be_incomplete_and_keeps_all_reasons():
    entry = draft_entry(outcome="risk_accepted", completion="incomplete",
                        incomplete_reasons=["budget_exhausted", "items_rejected", "presentation_excluded"], finding_ordinal=2)
    assert entry.incomplete_reasons == ["budget_exhausted", "items_rejected", "presentation_excluded"]


def test_finding_link_required_iff_risk_accepted():
    with pytest.raises(ValidationError):
        draft_entry(outcome="risk_accepted", finding_ordinal=None)
    with pytest.raises(ValidationError):
        draft_entry(finding_ordinal=0)
    with pytest.raises(ValidationError):
        ledger_entry(outcome="risk_accepted", finding_id=None)
    with pytest.raises(ValidationError):
        ledger_entry(finding_id="finding-0")
    assert ledger_entry(outcome="risk_accepted", finding_id="finding-0").finding_id == "finding-0"


def test_quote_scope_consistency():
    quote = CoverageQuote(text="Điều 1.", page=1, quote_status="verified")
    with pytest.raises(ValidationError):
        draft_entry(quote=quote, quote_scope="none")
    with pytest.raises(ValidationError):
        draft_entry(quote=None, quote_scope="clause")
    with pytest.raises(ValidationError):
        draft_entry(quote=quote, quote_scope="clause", segments=[span(), span(page=2)])
    draft_entry(quote=quote, quote_scope="first_segment", segments=[span(), span(page=2)])
    with pytest.raises(ValidationError):
        draft_entry(segments=[])
    with pytest.raises(ValidationError):
        draft_entry(segments=[span(page=n) for n in range(1, 52)])


def test_segments_must_increase_and_spans_must_be_non_empty():
    with pytest.raises(ValidationError):
        draft_entry(segments=[span(page=2), span(page=1)])
    with pytest.raises(ValidationError):
        span(start=5, end=5)


def test_j12_summary_must_equal_item_counts():
    items = [ledger_entry()]
    good = summarize(items)
    assert good == CoverageSummary(risk_accepted=0, risk_rejected=0, no_risk_selected=1, not_screened=0,
                                   incomplete_clauses=0, ocr_uncertain_clauses=0)
    CoverageLedger(extraction=extraction(), summary=good, items=items)
    with pytest.raises(ValidationError):
        CoverageLedger(extraction=extraction(), summary=good.model_copy(update={"no_risk_selected": 2}), items=items)


def test_item_count_must_equal_extracted_clauses_and_ids_unique():
    with pytest.raises(ValidationError):
        CoverageDraft(extraction=extraction(clauses=2), entries=[draft_entry()])
    with pytest.raises(ValidationError):
        CoverageDraft(extraction=extraction(clauses=2), entries=[draft_entry(), draft_entry()])


def test_more_than_20_items_rejected():
    entries = [draft_entry(clause_id=f"{n:064x}", segments=[span(start=n * 20, end=n * 20 + 10)]) for n in range(21)]
    with pytest.raises(ValidationError):
        CoverageDraft(extraction=extraction(clauses=21), entries=entries)


def test_unknown_key_rejected():
    with pytest.raises(ValidationError):
        CoverageDraftEntry(**{**draft_entry().model_dump(), "note": "free text"})


def test_constants_cannot_be_overridden():
    items = [ledger_entry()]
    with pytest.raises(ValidationError):
        CoverageLedger(extraction=extraction(), summary=summarize(items), items=items, legal_verification="verified")
    ledger = CoverageLedger(extraction=extraction(), summary=summarize(items), items=items)
    assert (ledger.ledger_version, ledger.scope, ledger.legal_verification) == ("1", "extracted_clauses", "not_performed")


def test_preamble_analysed_is_always_false_and_has_no_text_field():
    assert "text" not in CoveragePreamble.model_fields and "quote" not in CoveragePreamble.model_fields
    with pytest.raises(ValidationError):
        CoveragePreamble(classification="title_only", pages=1, end_page_offset=10, analysed=True)
    with pytest.raises(ValidationError):
        CoveragePreamble(classification="none", pages=1, end_page_offset=10)
    with pytest.raises(ValidationError):
        CoveragePreamble(classification="title_only", pages=0, end_page_offset=0)


def test_numbering_gaps_are_bounded_and_counted():
    extraction(numbering_gap_count=2, numbering_gaps=[3, 7])
    extraction(numbering_gap_count=25, numbering_gaps=list(range(1, 21)))
    for count, gaps in ((1, [3, 7]), (2, [7, 3]), (25, list(range(1, 20)))):
        with pytest.raises(ValidationError):
            extraction(numbering_gap_count=count, numbering_gaps=gaps)


def test_no_free_text_fields():
    schema = CoverageLedger.model_json_schema()
    loose = []

    def walk(node, path):
        if isinstance(node, dict):
            if node.get("type") == "string" and not ({"enum", "const", "pattern"} & set(node)) and path[-1] != "text":
                loose.append(".".join(path))
            for key, value in node.items():
                walk(value, [*path, key])
        elif isinstance(node, list):
            for value in node:
                walk(value, path)

    walk(schema, ["$"])
    assert loose == []


def test_quote_status_values_match_report_enum():
    assert set(get_args(CoverageQuote.model_fields["quote_status"].annotation)) == {e.value for e in QuoteStatusEnum}
