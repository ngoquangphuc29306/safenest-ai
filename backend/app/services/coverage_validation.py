"""Parent-side validation of the child's Coverage Ledger draft, using only what the parent independently has: the page
strings of the trusted extraction evidence, its uncertain pages and the findings' quotes.

What this proves: identities, order and bounds of every source span; verbatim quotes and their status; the link from each
risk_accepted clause to exactly one finding whose quote lies inside that clause; article numbers, numbering gaps,
structure and preamble class recomputed from the pages; counters; the input-quality floor (J11).
What it cannot prove: that the clause splitter matched the real contract, that OCR read the whole document, or that a
clause with no selected risk has none. Nothing here says otherwise. Errors carry a fixed code only, never any text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from app.schemas.coverage import (
    MAX_NUMBERING_GAPS,
    CoverageDraft,
    CoverageDraftEntry,
    CoverageEntry,
    CoverageLedger,
    summarize,
)
from app.schemas.reviews import InputQualityEnum
from app.services.contract_legal_retrieval import _ARTICLE_HEADING
from app.services.coverage_ledger import (
    MAX_QUOTE_CHARS,
    article_number_of,
    numbering_gaps,
    quality_floor,
)
from app.services.coverage_preamble import classify_preamble, find_preamble, first_article_heading
from app.services.review_quotes import normalized, verify_quote


class QuoteLike(Protocol):
    text: str | None
    page: int | None


class CoverageInvalid(Exception):
    CODES = ("duplicate_clause", "entry_order", "span_out_of_bounds", "spans_overlap", "quote_mismatch", "finding_link",
             "summary_mismatch", "gap_mismatch", "preamble_mismatch", "uncertain_page_mismatch", "quality_inconsistent",
             "structure_mismatch", "clause_missing")

    def __init__(self, code: str, **facts: int | bool):
        if code not in self.CODES:
            raise ValueError("unknown coverage invariant code")
        self.code = code
        self.category = code   # lets the safe failure description (workers/failure_diagnostics) name the invariant
        # Counts and booleans only (page/clause level), never text: shown by the same description.
        self.facts = {name: value for name, value in facts.items() if type(value) in (int, bool)}
        super().__init__(code)


def _slice(pages: Mapping[int, str], span) -> str:
    return pages[span.page][span.page_start:span.page_end]


def _check_spans(entries: Sequence[CoverageDraftEntry], pages: Mapping[int, str]) -> None:
    previous = None
    for entry in entries:
        for span in entry.segments:
            if span.page not in pages or span.page_end > len(pages[span.page]) or span.page_end <= span.page_start:
                raise CoverageInvalid("span_out_of_bounds")
            if previous is not None:
                if (span.page, span.page_start) < (previous.page, previous.page_start):
                    raise CoverageInvalid("entry_order")
                if span.page == previous.page and span.page_start < previous.page_end:
                    raise CoverageInvalid("spans_overlap")
            previous = span


def _expected_scope(entry: CoverageDraftEntry, pages: Mapping[int, str]) -> str:
    """The builder's deterministic rule (coverage_ledger._quote), recomputed from the page strings."""
    needs = (entry.completion == "incomplete" or entry.source == "ocr_uncertain"
             or entry.outcome in ("risk_rejected", "not_screened"))
    if not needs:
        return "none"
    first_length = entry.segments[0].page_end - entry.segments[0].page_start
    if len(entry.segments) == 1 and first_length <= MAX_QUOTE_CHARS:
        return "clause"
    return "first_segment" if first_length <= MAX_QUOTE_CHARS else "none"


def _check_quote(entry: CoverageDraftEntry, pages: Mapping[int, str], uncertain_pages: Sequence[int]) -> None:
    if entry.quote_scope != _expected_scope(entry, pages):
        raise CoverageInvalid("quote_mismatch")
    if entry.quote is None:
        return
    first = entry.segments[0]
    if entry.quote_scope == "clause" and len(entry.segments) != 1:
        raise CoverageInvalid("quote_mismatch")
    if entry.quote.page != first.page or entry.quote.text != _slice(pages, first):
        raise CoverageInvalid("quote_mismatch")
    status = verify_quote(entry.quote.text, first.page, dict(pages), tuple(uncertain_pages)).quote_status.value
    if status != entry.quote.quote_status:
        raise CoverageInvalid("quote_mismatch")


def _check_links(entries: Sequence[CoverageDraftEntry], pages: Mapping[int, str],
                 finding_quotes: Sequence[QuoteLike | None]) -> None:
    ordinals = [entry.finding_ordinal for entry in entries if entry.finding_ordinal is not None]
    if sorted(ordinals) != list(range(len(finding_quotes))):
        raise CoverageInvalid("finding_link")
    for entry in entries:
        if entry.finding_ordinal is None:
            continue
        quote = finding_quotes[entry.finding_ordinal]
        if quote is None or not quote.text:
            continue  # a finding without a quote has nothing to locate; its clause link stays ordinal-based
        needle = normalized(quote.text)
        if not any((quote.page is None or quote.page == span.page) and needle in normalized(_slice(pages, span))
                   for span in entry.segments):
            raise CoverageInvalid("finding_link")


def _uncertainty_facts(draft: CoverageDraft, pages: Mapping[int, str], uncertain_pages: Sequence[int], *, check_entry: bool) -> dict:
    """Page- and clause-level counts for a failed uncertainty check. No text, no offsets: safe to log."""
    entries = draft.entries
    return {
        "entry_check": check_entry,
        "pages": len(pages),
        "uncertain_pages": len(uncertain_pages),
        "ledger_uncertain_spans": draft.extraction.uncertain_spans,
        "entries": len(entries),
        "entries_ocr_uncertain": sum(entry.source == "ocr_uncertain" for entry in entries),
        "entries_on_uncertain_pages": sum(any(span.page in uncertain_pages for span in entry.segments) for entry in entries),
    }


def validate_coverage(draft: CoverageDraft, *, pages: Mapping[int, str], uncertain_pages: Sequence[int],
                      finding_quotes: Sequence[QuoteLike | None], input_quality: InputQualityEnum) -> None:
    entries = draft.entries
    extraction = draft.extraction
    if len({entry.clause_id for entry in entries}) != len(entries):
        raise CoverageInvalid("duplicate_clause")
    if extraction.pages != len(pages) or extraction.clauses_extracted != len(entries):
        raise CoverageInvalid("summary_mismatch")
    _check_spans(entries, pages)
    for entry in entries:
        # Exactly the clauses on an uncertain page are ocr_uncertain: a child cannot present them as confidently clear.
        if (entry.source == "ocr_uncertain") != any(span.page in uncertain_pages for span in entry.segments):
            raise CoverageInvalid("uncertain_page_mismatch", **_uncertainty_facts(draft, pages, uncertain_pages, check_entry=True))
        _check_quote(entry, pages, uncertain_pages)
    if (extraction.uncertain_spans > 0) != bool(uncertain_pages):
        raise CoverageInvalid("uncertain_page_mismatch", **_uncertainty_facts(draft, pages, uncertain_pages, check_entry=False))
    _check_links(entries, pages, finding_quotes)
    structured = first_article_heading(pages) is not None
    if (extraction.structure == "article_headings") != structured:
        raise CoverageInvalid("structure_mismatch")
    # The splitter starts a clause at every article heading and never joins a heading onto the previous page, so every
    # heading visible in the pages must anchor an entry: a clause dropped by the child is caught here (J1).
    anchors = {(entry.segments[0].page, entry.segments[0].page_start) for entry in entries}
    if any((number, match.start("marker")) not in anchors  # the splitter anchors after the heading's indentation
           for number in sorted(pages) for match in _ARTICLE_HEADING.finditer(pages[number])):
        raise CoverageInvalid("clause_missing")
    numbers = []
    for entry in entries:
        number = article_number_of(_slice(pages, entry.segments[0]))
        if number != entry.article_number:
            raise CoverageInvalid("gap_mismatch")
        if number is not None:
            numbers.append(number)
    gaps = numbering_gaps(numbers) if structured else []
    if extraction.numbering_gap_count != len(gaps) or extraction.numbering_gaps != gaps[:MAX_NUMBERING_GAPS]:
        raise CoverageInvalid("gap_mismatch")
    preamble = find_preamble(pages) if structured else None
    expected = ("none", 0, 0) if preamble is None else (classify_preamble(preamble.text), preamble.pages,
                                                         preamble.end_page_offset)
    if (extraction.preamble.classification, extraction.preamble.pages, extraction.preamble.end_page_offset) != expected:
        raise CoverageInvalid("preamble_mismatch")
    if input_quality == InputQualityEnum.ACCEPTABLE and quality_floor(draft) != InputQualityEnum.ACCEPTABLE:
        raise CoverageInvalid("quality_inconsistent")


def finalize_coverage(draft: CoverageDraft, *, finding_ids: Sequence[str], pages: Mapping[int, str],
                      uncertain_pages: Sequence[int], finding_quotes: Sequence[QuoteLike | None],
                      input_quality: InputQualityEnum) -> CoverageLedger:
    """Validate, then replace each ordinal with the finding id the backend assigned to that position."""
    if len(finding_ids) != len(finding_quotes):
        raise CoverageInvalid("finding_link")
    validate_coverage(draft, pages=pages, uncertain_pages=uncertain_pages, finding_quotes=finding_quotes,
                      input_quality=input_quality)
    items = [CoverageEntry(**entry.model_dump(exclude={"finding_ordinal"}),
                           finding_id=None if entry.finding_ordinal is None else finding_ids[entry.finding_ordinal])
             for entry in draft.entries]
    return CoverageLedger(extraction=draft.extraction, summary=summarize(items), items=items)
