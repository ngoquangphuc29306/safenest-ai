"""Coverage Ledger (report schema v1.1): the processing state of every clause the system extracted from the OCR text.

It describes screening coverage only. It is not a legal assessment and it never claims that OCR read the whole contract:
``scope`` is always ``extracted_clauses`` and ``legal_verification`` is always ``not_performed``. Every field is a closed
enum, a count, a deterministic identifier or a verbatim source span; nothing here is free text produced by a model.
Design: docs/superpowers/specs/2026-11-06-coverage-ledger-schema-v1-1-design.md (section 4, invariants J1-J12).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.mvp_contract_review import ScreeningIncompleteReason

CoverageOutcome = Literal["risk_accepted", "risk_rejected", "no_risk_selected", "not_screened"]
CoverageCompletion = Literal["complete", "incomplete"]
CoverageReason = Literal[
    "no_reasoner", "source_blocked", "budget_exhausted", "provider_error", "unit_too_long", "items_rejected",
    "no_selectable_text", "not_recorded",
    "presentation_excluded",  # the bridge had to leave out this clause's risk statement (length/policy)
]
CoverageSource = Literal["clear", "ocr_uncertain"]
CoverageQuoteScope = Literal["clause", "first_segment", "none"]
PreambleClass = Literal["none", "title_only", "party_details", "substantive", "unclassified"]
CoverageStructure = Literal["article_headings", "no_article_headings"]

COVERAGE_REASON_ORDER: tuple[CoverageReason, ...] = (*get_args(ScreeningIncompleteReason), "presentation_excluded")
if COVERAGE_REASON_ORDER != get_args(CoverageReason):  # the two vocabularies must never drift apart
    raise RuntimeError("CoverageReason must equal the AI-core ScreeningIncompleteReason plus presentation_excluded")
MAX_COVERAGE_ENTRIES = 20  # equals contract_legal_retrieval.MAX_CLAUSES: a longer contract never gets a report
MAX_SEGMENTS = 50
MAX_NUMBERING_GAPS = 20
_RANK = {reason: index for index, reason in enumerate(COVERAGE_REASON_ORDER)}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CoverageQuote(_Model):
    """Verbatim contract text bound to one page; never cut and never joined across pages."""

    text: str = Field(min_length=1, max_length=1000)
    page: int | None = Field(default=None, ge=1, strict=True)
    quote_status: Literal["verified", "uncertain", "unavailable"]


class CoverageSpan(_Model):
    """One source segment, in block coordinates (traceability) and page-string coordinates (``evidence.pages``)."""

    page: int = Field(ge=1, strict=True)
    page_start: int = Field(ge=0, strict=True)
    page_end: int = Field(gt=0, strict=True)
    block_index: int = Field(ge=0, strict=True)
    block_start: int = Field(ge=0, strict=True)
    block_end: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def non_empty(self) -> CoverageSpan:
        if self.page_end <= self.page_start or self.block_end <= self.block_start:
            raise ValueError("a span must be non-empty")
        if self.page_end - self.page_start != self.block_end - self.block_start:
            raise ValueError("page and block coordinates must describe the same text length")
        return self


class CoveragePreamble(_Model):
    """Text before the first article heading. Only its shape class and location are kept, never the text (privacy)."""

    classification: PreambleClass
    pages: int = Field(ge=0, strict=True)  # number of pages that hold preamble text
    end_page_offset: int = Field(ge=0, strict=True)  # where the first article heading starts on the last of those pages
    analysed: Literal[False] = False  # the preamble is never screened

    @model_validator(mode="after")
    def coherent(self) -> CoveragePreamble:
        if (self.classification == "none") != (self.pages == 0):
            raise ValueError("only a missing preamble has zero pages")
        if self.pages == 0 and self.end_page_offset:
            raise ValueError("a missing preamble has no offset")
        return self


class CoverageExtraction(_Model):
    pages: int = Field(ge=1, strict=True)
    clauses_extracted: int = Field(ge=0, le=MAX_COVERAGE_ENTRIES, strict=True)
    structure: CoverageStructure
    uncertain_spans: int = Field(ge=0, strict=True)
    numbering_gap_count: int = Field(ge=0, strict=True)
    numbering_gaps: list[int] = Field(default_factory=list, max_length=MAX_NUMBERING_GAPS)
    preamble: CoveragePreamble

    @model_validator(mode="after")
    def coherent(self) -> CoverageExtraction:
        gaps = self.numbering_gaps
        if any(type(n) is not int or n < 1 for n in gaps) or gaps != sorted(set(gaps)):
            raise ValueError("numbering gaps must be distinct positive integers in ascending order")
        if len(gaps) != min(self.numbering_gap_count, MAX_NUMBERING_GAPS):
            raise ValueError("numbering gaps must list the first gaps of numbering_gap_count")
        if self.structure == "no_article_headings" and (self.numbering_gap_count or self.preamble.classification != "none"):
            raise ValueError("a document without article headings has no numbering gaps and no preamble")
        return self


class _EntryCore(_Model):
    clause_id: str = Field(pattern=r"^[a-f0-9]{64}$")  # contract_legal_retrieval._clause_identity
    article_number: int | None = Field(default=None, ge=0, le=999, strict=True)  # "Điều 0" is a valid heading
    segments: list[CoverageSpan] = Field(min_length=1, max_length=MAX_SEGMENTS)  # segments[0] is the anchor
    outcome: CoverageOutcome
    completion: CoverageCompletion
    incomplete_reasons: list[CoverageReason] = Field(default_factory=list, max_length=len(COVERAGE_REASON_ORDER))
    source: CoverageSource
    quote: CoverageQuote | None = None
    quote_scope: CoverageQuoteScope = "none"

    def _check(self, linked: bool) -> None:
        reasons = self.incomplete_reasons
        if [_RANK[r] for r in reasons] != sorted({_RANK[r] for r in reasons}):
            raise ValueError("incomplete reasons must be unique and in canonical order")
        if (self.completion == "incomplete") != bool(reasons):
            raise ValueError("a clause is incomplete exactly when it has incomplete reasons")
        rejected = "items_rejected" in reasons
        if self.outcome == "no_risk_selected" and self.completion != "complete":
            raise ValueError("no_risk_selected requires a complete screening")
        if self.outcome == "risk_rejected" and not rejected:
            raise ValueError("risk_rejected requires items_rejected")
        if self.outcome == "not_screened" and (self.completion != "incomplete" or rejected):
            raise ValueError("not_screened requires an incomplete screening without rejected items")
        if linked != (self.outcome == "risk_accepted"):
            raise ValueError("exactly the risk_accepted clauses link to a finding")
        if (self.quote is None) != (self.quote_scope == "none"):
            raise ValueError("quote_scope none means no quote, and a quote needs a scope")
        if self.quote_scope == "clause" and len(self.segments) != 1:
            raise ValueError("a whole-clause quote is only possible for a single-segment clause")
        keys = [(s.page, s.page_start) for s in self.segments]
        if keys != sorted(set(keys)) or any(a.page == b.page and a.page_end > b.page_start
                                            for a, b in zip(self.segments, self.segments[1:], strict=False)):
            raise ValueError("segments must be in source order and must not overlap")


class CoverageDraftEntry(_EntryCore):
    """Child-side entry: links to a finding by its position in the candidate's findings (the backend assigns ids)."""

    finding_ordinal: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def invariants(self) -> CoverageDraftEntry:
        self._check(self.finding_ordinal is not None)
        return self


class CoverageEntry(_EntryCore):
    finding_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,64}$")

    @model_validator(mode="after")
    def invariants(self) -> CoverageEntry:
        self._check(self.finding_id is not None)
        return self


def _unique_ids(entries: Sequence[_EntryCore], extraction: CoverageExtraction) -> None:
    if len({entry.clause_id for entry in entries}) != len(entries):
        raise ValueError("every extracted clause has exactly one entry")
    if len(entries) != extraction.clauses_extracted:
        raise ValueError("the number of entries must equal the number of extracted clauses")


class CoverageDraft(_Model):
    """Built deterministically in the AI child; untrusted until the parent validates and finalizes it."""

    extraction: CoverageExtraction
    entries: list[CoverageDraftEntry] = Field(max_length=MAX_COVERAGE_ENTRIES)

    @model_validator(mode="after")
    def invariants(self) -> CoverageDraft:
        _unique_ids(self.entries, self.extraction)
        return self


class CoverageSummary(_Model):
    risk_accepted: int = Field(ge=0, strict=True)
    risk_rejected: int = Field(ge=0, strict=True)
    no_risk_selected: int = Field(ge=0, strict=True)
    not_screened: int = Field(ge=0, strict=True)
    incomplete_clauses: int = Field(ge=0, strict=True)
    ocr_uncertain_clauses: int = Field(ge=0, strict=True)


def summarize(entries: Sequence[_EntryCore]) -> CoverageSummary:
    outcomes = [entry.outcome for entry in entries]
    return CoverageSummary(
        risk_accepted=outcomes.count("risk_accepted"), risk_rejected=outcomes.count("risk_rejected"),
        no_risk_selected=outcomes.count("no_risk_selected"), not_screened=outcomes.count("not_screened"),
        incomplete_clauses=sum(entry.completion == "incomplete" for entry in entries),
        ocr_uncertain_clauses=sum(entry.source == "ocr_uncertain" for entry in entries),
    )


class CoverageLedger(_Model):
    ledger_version: Literal["1"] = "1"
    scope: Literal["extracted_clauses"] = "extracted_clauses"
    legal_verification: Literal["not_performed"] = "not_performed"
    extraction: CoverageExtraction
    summary: CoverageSummary
    items: list[CoverageEntry] = Field(max_length=MAX_COVERAGE_ENTRIES)

    @model_validator(mode="after")
    def invariants(self) -> CoverageLedger:
        _unique_ids(self.items, self.extraction)
        if self.summary != summarize(self.items):
            raise ValueError("the summary must equal the item counts")
        links = [item.finding_id for item in self.items if item.finding_id is not None]
        if len(set(links)) != len(links):
            raise ValueError("a finding is linked by exactly one clause")
        return self
