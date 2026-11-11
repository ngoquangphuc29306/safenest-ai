"""Cloud-5.5C: the ledger's uncertain-span count and the page-level uncertainty must be measured over the same scope.

``uncertain_pages`` is built from EVERY block of the extraction. ``coverage.extraction.uncertain_spans`` was summed over the spans inside the
extracted CLAUSES only. When the only uncertain OCR text sat outside every clause (the preamble, or the part of a block before the first
heading: typical for a photographed contract with handwritten party details) the ledger said 0 spans while a page was uncertain, and the
parent correctly refused it as ``uncertain_page_mismatch`` (review_reports: "Invalid trusted pipeline metadata"). The parent check is
unchanged; the ledger now counts the document, which is also what the UI sentence says ("N vùng chữ mà OCR không chắc chắn").
All text below is synthetic.
"""

from __future__ import annotations

import json

import pytest

from app.tests.ai.test_clause_assembly_blocks import GRANULARITIES, pages_of
from app.tests.coverage_fixtures import CANARY
from app.tests.test_coverage_validation import (
    CONTINUATION,
    DEGRADED,
    CoverageInvalid,
    check,
    expect,
    finalize_coverage,
    prepared,
    with_extraction,
)
from app.workers.failure_diagnostics import clean, describe

PREAMBLE_ONLY = (0, 0, 3, 8)               # case_b_blocks(): block 0 is the title/preamble, before Điều 1
INSIDE_A_CLAUSE = (0, 3, 20, 30)           # block 3 = Điều 3


def ledger_of(tmp_path, pages=None, **kwargs):
    run, draft, quotes = prepared(tmp_path, pages, **kwargs)
    return run, draft, quotes, draft.extraction.uncertain_spans


def test_uncertainty_only_in_the_preamble_is_counted_and_the_ledger_validates(tmp_path):
    run, draft, quotes, spans = ledger_of(tmp_path, uncertain=PREAMBLE_ONLY)
    assert run.uncertain_pages == (1,) and spans == 1
    check(run, draft, quotes)                                                   # was: CoverageInvalid("uncertain_page_mismatch")
    ids = [f"finding-{n}" for n in range(len(quotes))]
    ledger = finalize_coverage(draft, finding_ids=ids, pages=run.pages, uncertain_pages=run.uncertain_pages, finding_quotes=quotes,
                               input_quality=DEGRADED)
    assert ledger.extraction.uncertain_spans == 1
    # Nothing is made to look clearer: every clause on the uncertain page is still ocr_uncertain, and the finding quotes stay verified/uncertain.
    assert {item.source for item in ledger.items} == {"ocr_uncertain"}
    assert ledger.summary.ocr_uncertain_clauses == len(ledger.items)


def test_uncertainty_before_the_first_heading_inside_the_same_block_is_counted(tmp_path):
    pages = [["Chủ nhà: ..............\nĐiều 1. Đối tượng\nBên A cho Bên B thuê phòng.", "Điều 2. Giá\nBa triệu đồng mỗi tháng."]]
    run, draft, quotes, spans = ledger_of(tmp_path, pages, reasoner=False, uncertain=(0, 0, 3, 8))
    assert run.uncertain_pages == (1,) and spans == 1
    check(run, draft, quotes)


def test_uncertainty_inside_a_clause_is_still_one_span(tmp_path):
    run, draft, quotes, spans = ledger_of(tmp_path, uncertain=INSIDE_A_CLAUSE)
    assert run.uncertain_pages == (1,) and spans == 1
    check(run, draft, quotes)


def test_without_any_uncertainty_there_is_nothing_to_report(tmp_path):
    run, draft, quotes, spans = ledger_of(tmp_path)
    assert run.uncertain_pages == () and spans == 0
    assert not any(entry.source == "ocr_uncertain" for entry in draft.entries)
    check(run, draft, quotes)


def test_a_clause_on_two_pages_with_uncertainty_on_page_one_only(tmp_path):
    run, draft, quotes, spans = ledger_of(tmp_path, CONTINUATION, reasoner=False, uncertain=(0, 1, 5, 12))
    assert run.uncertain_pages == (1,) and spans == 1
    by_article = {entry.article_number: entry for entry in draft.entries}
    assert by_article[2].source == "ocr_uncertain" and len(by_article[2].segments) == 2      # the clause spans both pages
    assert by_article[3].source == "clear"                                                    # page 2 alone is not uncertain
    check(run, draft, quotes)


@pytest.mark.parametrize("name", GRANULARITIES)
def test_every_ocr_block_granularity_gives_the_same_answer_for_a_preamble_only_uncertainty(tmp_path, name):
    shape = GRANULARITIES[name]
    pages = pages_of(shape)
    block = 2 if name == "one block per printed line" else 0              # the block that holds the preamble line "CỘNG HÒA XÃ HỘI…" or the line
    run, draft, quotes, spans = ledger_of(tmp_path, pages, reasoner=False, uncertain=(0, block, 0, 4))
    assert run.uncertain_pages == (1,) and spans == 1 and len(draft.entries) == 4
    assert not any("CỘNG HÒA" in clause.source_text or "HỢP ĐỒNG THUÊ" in clause.source_text for clause in run.clauses)   # outside every clause
    check(run, draft, quotes)


# ---- the parent's guardrails are unchanged ---------------------------------------------------------------------------------------
def test_the_count_still_cannot_be_understated_or_invented(tmp_path):
    run, draft, quotes, _ = ledger_of(tmp_path, uncertain=PREAMBLE_ONLY)
    expect("uncertain_page_mismatch", run, with_extraction(draft, uncertain_spans=0), quotes)
    clean_run, clean_draft, clean_quotes, _ = ledger_of(tmp_path / "clean")
    expect("uncertain_page_mismatch", clean_run, with_extraction(clean_draft, uncertain_spans=1), clean_quotes)


# ---- a failed invariant now says WHY, with counts only ---------------------------------------------------------------------------
def test_a_failed_uncertainty_invariant_carries_page_and_clause_level_counts_only(tmp_path):
    run, draft, quotes, _ = ledger_of(tmp_path, uncertain=PREAMBLE_ONLY)
    with pytest.raises(CoverageInvalid) as caught:
        check(run, with_extraction(draft, uncertain_spans=0), quotes)
    facts = caught.value.facts
    assert facts == {"entry_check": False, "pages": 1, "uncertain_pages": 1, "ledger_uncertain_spans": 0, "entries": 5,
                     "entries_ocr_uncertain": 5, "entries_on_uncertain_pages": 5}
    chain = describe(caught.value)
    assert chain[0]["category"] == "uncertain_page_mismatch" and chain[0]["facts"] == facts
    assert CANARY not in json.dumps(chain) and "Điều" not in json.dumps(chain, ensure_ascii=False)


def test_the_per_clause_check_reports_its_own_facts(tmp_path):
    run, draft, quotes, _ = ledger_of(tmp_path)
    from app.tests.test_coverage_validation import with_entry

    with pytest.raises(CoverageInvalid) as caught:
        check(run, with_entry(draft, 0, source="ocr_uncertain"), quotes)
    assert caught.value.facts["entry_check"] is True and caught.value.facts["entries_ocr_uncertain"] == 1


def test_untrusted_facts_are_reduced_to_named_counts():
    cleaned = clean([{"class": "x.Y", "facts": {"pages": 2, "entry_check": True, "text": "Hợp đồng thuê phòng", "Bad Name": 3,
                                                 "neg": -1, "huge": 10**9}}])
    assert cleaned == [{"class": "x.Y", "facts": {"pages": 2, "entry_check": True}}]
