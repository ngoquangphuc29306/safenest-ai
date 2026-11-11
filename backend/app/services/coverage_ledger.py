"""Builds the Coverage Ledger draft in the AI child, deterministically, from two trusted-by-construction inputs only:
the OCR extraction (pages, blocks, uncertainty spans) and the typed fields of the AI core's ``MvpContractRiskReport``
(``potential_risks``, ``screening_status``, ``screening_incomplete_reasons``). No free-form model text is read: quotes are
verbatim source segments, statuses are enums. The parent re-validates every checkable invariant (coverage_validation).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from app.schemas.contract_legal_queries import ContractClause
from app.schemas.coverage import (
    COVERAGE_REASON_ORDER,
    MAX_NUMBERING_GAPS,
    CoverageDraft,
    CoverageDraftEntry,
    CoverageExtraction,
    CoveragePreamble,
    CoverageQuote,
    CoverageSpan,
)
from app.schemas.extractions import ContractExtractionResult
from app.schemas.mvp_contract_review import MvpContractRiskItem, MvpContractRiskReport
from app.schemas.reviews import InputQualityEnum
from app.services.contract_legal_retrieval import _ARTICLE_HEADING
from app.services.coverage_preamble import classify_preamble, find_preamble, first_article_heading
from app.services.review_quotes import verify_quote

MAX_QUOTE_CHARS = 1000
MAX_PLAUSIBLE_ARTICLE = 200  # beyond this a "gap list" would be noise, not evidence of a lost clause
_HARMLESS_PREAMBLE = {"none", "title_only", "party_details"}


def block_page_offsets(extraction: ContractExtractionResult) -> dict[tuple[int, int], int]:
    """(page_number, block_index) -> offset of that block in the page string (blocks joined by one newline)."""
    offsets = {}
    for page in extraction.pages:
        position = 0
        for index, block in enumerate(page.blocks):
            offsets[(page.page_number, index)] = position
            position += len(block.text) + 1
    return offsets


def article_number_of(text: str) -> int | None:
    match = _ARTICLE_HEADING.match(text)
    return int(match.group("number")) if match else None


def numbering_gaps(numbers: Sequence[int]) -> list[int]:
    """Article numbers missing between 1 and the highest one seen (all of them, ascending)."""
    if not numbers or max(numbers) > MAX_PLAUSIBLE_ARTICLE:
        return []
    return sorted(set(range(1, max(numbers) + 1)) - set(numbers))


def _reasons(item: MvpContractRiskItem, excluded: bool) -> list[str]:
    found = set(item.screening_incomplete_reasons) | ({"presentation_excluded"} if excluded else set())
    return [reason for reason in COVERAGE_REASON_ORDER if reason in found]


def _outcome(item: MvpContractRiskItem, reasons: list[str]) -> str:
    if item.potential_risks:
        return "risk_accepted"
    if "items_rejected" in reasons:
        return "risk_rejected"
    if item.screening_status == "complete" and not reasons:
        return "no_risk_selected"
    return "not_screened"


def _quote(clause: ContractClause, pages: Mapping[int, str], uncertain_pages: Sequence[int]) -> tuple[CoverageQuote | None, str]:
    """The whole clause when it is one segment of at most 1000 characters, else the first segment alone; never cut or joined."""
    first = clause.source_segments[0]
    if len(clause.source_segments) == 1 and len(clause.source_text) <= MAX_QUOTE_CHARS:
        text, scope = clause.source_text, "clause"
    elif len(first.source_text) <= MAX_QUOTE_CHARS:
        text, scope = first.source_text, "first_segment"
    else:
        return None, "none"
    checked = verify_quote(text, first.page_number, dict(pages), tuple(uncertain_pages))
    return CoverageQuote(text=text, page=first.page_number, quote_status=checked.quote_status.value), scope


def build_coverage_draft(
    *, report: MvpContractRiskReport, clauses: Sequence[ContractClause], extraction: ContractExtractionResult,
    pages: Mapping[int, str], uncertain_pages: Sequence[int], finding_clause_ids: Sequence[str],
    presentation_excluded: Collection[str],
) -> CoverageDraft:
    items = {item.clause_id: item for item in report.items}
    if len(items) != len(report.items) or set(items) != {clause.clause_id for clause in clauses} or len(clauses) != len(items):
        raise ValueError("coverage requires exactly one AI-core item per extracted clause")
    order = [clause.clause_id for clause in clauses]
    accepted = [clause_id for clause_id in order if items[clause_id].potential_risks]
    if list(finding_clause_ids) != accepted:
        raise ValueError("findings must be the accepted clauses, in clause order")
    ordinal = {clause_id: index for index, clause_id in enumerate(finding_clause_ids)}
    offsets = block_page_offsets(extraction)
    entries, numbers = [], []
    # The whole document, not only the clauses: ``uncertain_pages`` (what the parent compares this with) is built from every block, so text the
    # clauses never cover (the preamble, the part of a block before the first heading) can make a page uncertain too. Counting only the
    # clauses made a preamble-only uncertainty look like "no uncertain span" and the parent rejected the ledger (uncertain_page_mismatch).
    uncertain_spans = sum(len(block.uncertainty_spans) for page in extraction.pages for block in page.blocks)
    for clause in clauses:
        item = items[clause.clause_id]
        reasons = _reasons(item, clause.clause_id in presentation_excluded)
        outcome = _outcome(item, reasons)
        completion = "incomplete" if reasons else "complete"
        # Page-level, the same rule verify_quote applies: a clause on a page with an illegible span is never "clear".
        uncertain = (any(segment.uncertainty_spans for segment in clause.source_segments) or bool(clause.uncertainty_spans)
                     or any(segment.page_number in uncertain_pages for segment in clause.source_segments))
        quote, scope = None, "none"
        if completion == "incomplete" or uncertain or outcome in ("risk_rejected", "not_screened"):
            quote, scope = _quote(clause, pages, uncertain_pages)
        segments = []
        for segment in clause.source_segments:
            start = offsets[(segment.page_number, segment.block_index)] + segment.start_offset
            segments.append(CoverageSpan(
                page=segment.page_number, page_start=start, page_end=start + segment.end_offset - segment.start_offset,
                block_index=segment.block_index, block_start=segment.start_offset, block_end=segment.end_offset))
        number = article_number_of(clause.source_text)
        if number is not None:
            numbers.append(number)
        entries.append(CoverageDraftEntry(
            clause_id=clause.clause_id, article_number=number, segments=segments, outcome=outcome, completion=completion,
            incomplete_reasons=reasons, source="ocr_uncertain" if uncertain else "clear",
            finding_ordinal=ordinal.get(clause.clause_id), quote=quote, quote_scope=scope))
    structured = first_article_heading(pages) is not None
    gaps = numbering_gaps(numbers) if structured else []
    preamble = find_preamble(pages) if structured else None
    return CoverageDraft(
        extraction=CoverageExtraction(
            pages=len(extraction.pages), clauses_extracted=len(clauses),
            structure="article_headings" if structured else "no_article_headings", uncertain_spans=uncertain_spans,
            numbering_gap_count=len(gaps), numbering_gaps=gaps[:MAX_NUMBERING_GAPS],
            preamble=CoveragePreamble(classification="none", pages=0, end_page_offset=0) if preamble is None else CoveragePreamble(
                classification=classify_preamble(preamble.text), pages=preamble.pages,
                end_page_offset=preamble.end_page_offset)),
        entries=entries)


def quality_floor(draft: CoverageDraft) -> InputQualityEnum:
    """The best input quality the coverage allows (J11). It can only lower a report, never raise it."""
    extraction = draft.extraction
    if (extraction.structure == "no_article_headings" or extraction.numbering_gap_count
            or extraction.preamble.classification not in _HARMLESS_PREAMBLE
            or any(entry.completion == "incomplete" or entry.outcome == "not_screened" for entry in draft.entries)):
        return InputQualityEnum.DEGRADED
    return InputQualityEnum.ACCEPTABLE
