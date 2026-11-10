"""Held-out v2 for contract risk identification: case schema, loader, freeze check and metrics.

The cases are written and labelled by the project owner or team, never by the AI Engine. This
module defines the format, verifies that a delivered file is the frozen one, and measures the
pipeline against it. The pipeline never reads ``gold``; only the metrics do.

Technical screening completeness (``complete`` / ``incomplete``) and detection correctness
(must-flag recall, wrong type, over-flagging) are measured separately and never derived from
each other: a clause can be completely screened and still miss a risk.

The CLI runs the deterministic baseline only (no Gemini). A model run needs an explicit,
authorised reasoner and is available through ``run_case`` / ``compare_proposal_fractions``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, get_args
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.integrations.ai.gemini_legal_queries import QueryGenerationError
from app.schemas.contract_legal_queries import (
    ClauseSourceSegment,
    ContractClause,
    LegalQueryGeneration,
)
from app.schemas.contract_risk_selection import RiskTopic, RiskType
from app.services import clause_screening
from app.services.contract_risk_presentation import title_end
from app.services.mvp_contract_review import (
    ClauseTrace,
    MvpContractReviewService,
    ScreeningUsage,
)
from app.services.screening_budget import ScreeningLimits

MAX_CLAUSE_CHARS = 20_000      # same bound as ContractClause.source_text
FIXTURE_DIR = (Path(__file__).resolve().parents[1]
               / "app" / "tests" / "ai" / "fixtures" / "risk_heldout_v2")
CASES_PATH = FIXTURE_DIR / "cases.jsonl"
SCHEMA_PATH = FIXTURE_DIR / "schema.json"
FROZEN_HASH_PATH = FIXTURE_DIR / "FROZEN_SHA256"

Phenomenon = Literal[
    "normal", "negation", "exception_inline", "exception_reference_present",
    "exception_reference_absent", "condition_adjacent", "condition_cross_page", "condition_cross_window",
    "symmetric_right", "party_labels_custom", "multiple_periods", "vague_term",
    "conflict", "paraphrase",
]
PHENOMENA: tuple[str, ...] = get_args(Phenomenon)
HARNESS_VERSION = "task11-1"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Span(_Strict):
    start: int = Field(ge=0)
    end: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self):
        if self.start >= self.end:
            raise ValueError("span start must be before end")
        return self


class QualifierSpan(_Span):
    kind: Literal["negation", "condition", "exception", "time", "amount"]


class ReferenceExpectation(_Strict):
    label: str = Field(min_length=1)
    expected: Literal["found", "not_found"]


class RiskyUnit(_Span):
    severity: Literal["must_flag", "nice_to_flag"]
    acceptable_risk_types: list[RiskType] = Field(min_length=1)
    acceptable_topics: list[RiskTopic] = Field(default_factory=list)
    qualifier_spans: list[QualifierSpan] = Field(default_factory=list)
    references: list[ReferenceExpectation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _qualifiers_inside_unit(self):
        if any(q.start < self.start or q.end > self.end for q in self.qualifier_spans):
            raise ValueError("qualifier span must lie inside its risky unit")
        return self


def _nfc(value: str | None) -> str | None:
    # Offsets are defined on NFC text so labels survive different input encodings.
    return None if value is None else unicodedata.normalize("NFC", value)


class HeldoutSegment(_Strict):
    """Text of one clause on one page, as an OCR block would provide it."""

    page_number: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=MAX_CLAUSE_CHARS)

    _normalize = field_validator("text")(_nfc)


class HeldoutClause(_Strict):
    """A clause written either as one page (``page_number`` + ``text``) or as ``segments``.

    All offsets in a case refer to ``full_text``: the segment texts joined by one ``"\\n"``,
    exactly as ``ContractClause.source_text`` is assembled.
    """

    clause_id: str = Field(min_length=1)
    page_number: int | None = Field(default=None, ge=1)
    text: str | None = Field(default=None, min_length=1, max_length=MAX_CLAUSE_CHARS)
    segments: list[HeldoutSegment] | None = Field(default=None, min_length=1)

    _normalize = field_validator("text")(_nfc)

    @model_validator(mode="after")
    def _exactly_one_form(self):
        single = self.text is not None or self.page_number is not None
        if single == (self.segments is not None):
            raise ValueError("give either page_number + text, or segments, not both or neither")
        if self.segments is None and (self.text is None or self.page_number is None):
            raise ValueError("a single-page clause needs both page_number and text")
        pages = [segment.page_number for segment in self.source_segments]
        if any(right != left + 1 for left, right in zip(pages, pages[1:], strict=False)):
            raise ValueError("segment pages must be consecutive (each next page = previous + 1)")
        if len(self.full_text) > MAX_CLAUSE_CHARS:
            raise ValueError("assembled clause text is too long")
        return self

    @property
    def source_segments(self) -> list[HeldoutSegment]:
        if self.segments is not None:
            return self.segments
        return [HeldoutSegment(page_number=self.page_number, text=self.text)]

    @property
    def full_text(self) -> str:
        return "\n".join(segment.text for segment in self.source_segments)


def to_contract_clause(clause: HeldoutClause, contract_id: UUID, *,
                       block_index: int = 0) -> ContractClause:
    """Build the pipeline's own clause DTO so provenance is exercised by the real validators.

    Every segment is its own block starting at offset 0; ``source_sha256`` is the SHA-256 of
    the segment text. Clause offsets are therefore the same as ``HeldoutClause.full_text``.
    """
    segments = [
        ClauseSourceSegment(
            page_number=segment.page_number, block_index=block_index, start_offset=0,
            end_offset=len(segment.text), source_text=segment.text,
            source_sha256=hashlib.sha256(segment.text.encode("utf-8")).hexdigest(),
        )
        for segment in clause.source_segments
    ]
    first = segments[0]
    return ContractClause(
        clause_id=clause.clause_id, contract_id=contract_id, source_text=clause.full_text,
        page_number=first.page_number, block_index=block_index, start_offset=first.start_offset,
        end_offset=first.end_offset, clause_type="article", legal_issues=[], review_flags=[],
        source_segments=segments,
    )


class HeldoutGold(_Strict):
    no_risk: bool
    risky_units: list[RiskyUnit] = Field(default_factory=list)
    reviewer_notes: str = ""

    @model_validator(mode="after")
    def _units_match_flag(self):
        if self.no_risk and self.risky_units:
            raise ValueError("no_risk cases must not list risky units")
        if not self.no_risk and not self.risky_units:
            raise ValueError("a case that is not no_risk needs at least one risky unit")
        return self


class HeldoutCase(_Strict):
    case_id: str = Field(min_length=1)
    author: str = Field(min_length=1)
    phenomena: list[Phenomenon] = Field(min_length=1)
    topics: list[RiskTopic]
    clauses: list[HeldoutClause] = Field(min_length=1)
    target_clause_id: str
    gold: HeldoutGold

    @model_validator(mode="after")
    def _consistent(self):
        ids = [clause.clause_id for clause in self.clauses]
        if len(set(ids)) != len(ids):
            raise ValueError("clause_id values must be unique within a case")
        target = next((c for c in self.clauses if c.clause_id == self.target_clause_id), None)
        if target is None:
            raise ValueError("target_clause_id is not one of the clauses")
        if any(unit.end > len(target.full_text) for unit in self.gold.risky_units):
            raise ValueError("risky unit extends beyond the target clause text")
        return self


def parse_cases(text: str, name: str = "cases.jsonl") -> list[HeldoutCase]:
    """Parse one JSON case per line; every failure names the offending line."""
    cases: list[HeldoutCase] = []
    seen: set[str] = set()
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            case = HeldoutCase.model_validate(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{name} line {number}: invalid JSON ({exc.msg})") from exc
        except ValueError as exc:
            raise ValueError(f"{name} line {number}: {exc}") from exc
        if case.case_id in seen:
            raise ValueError(f"{name} line {number}: duplicate case_id {case.case_id!r}")
        seen.add(case.case_id)
        cases.append(case)
    if not cases:
        raise ValueError(f"no cases in {name}")
    return cases


def load_cases(path: Path) -> list[HeldoutCase]:
    """Read and parse a cases file. This does NOT check the freeze: use ``load_frozen_cases``
    for anything that is reported as an evaluation."""
    return parse_cases(path.read_text("utf-8-sig"), path.name)


class FrozenDatasetError(ValueError):
    """The held-out dataset is not delivered, not frozen, or no longer the frozen one."""

    def __init__(self, code: Literal["not_delivered", "not_frozen", "hash_mismatch"], message: str):
        super().__init__(message)
        self.code = code


def load_frozen_cases(path: Path) -> tuple[list[HeldoutCase], str]:
    """Verified cases and the SHA-256 they were verified under.

    The file is read once: the hash that is checked, the hash that is returned and the text that
    is parsed all come from the same bytes, so the file cannot change in between.
    """
    if not path.exists():
        raise FrozenDatasetError(
            "not_delivered",
            f"Bộ held-out chưa được giao: không có {path.name}. "
            "Không có số liệu nào được tạo; G5b chưa đạt.")
    frozen = path.with_name("FROZEN_SHA256")
    if not frozen.exists():
        raise FrozenDatasetError(
            "not_frozen",
            "Thiếu FROZEN_SHA256: bộ case phải được đóng băng (SHA-256) trước lần đo đầu tiên.")
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != frozen.read_text("utf-8").strip():
        raise FrozenDatasetError(
            "hash_mismatch", "Hash của cases.jsonl không khớp FROZEN_SHA256: bộ case đã bị thay đổi.")
    return parse_cases(raw.decode("utf-8-sig"), path.name), actual


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schema_json() -> str:
    """Canonical text of ``schema.json``; regenerate the file from this when the model changes."""
    return json.dumps(HeldoutCase.model_json_schema(), ensure_ascii=False, indent=2) + "\n"


# ---------------------------------------------------------------------------------------
# Task 11: the runner, the metrics and the CLI
# ---------------------------------------------------------------------------------------

V1_UNAVAILABLE = "v1_unavailable"
V1_REPLAY = "v1_replay"
_SCREENING_NOTE = (
    "Technical screening completeness only: it says every part of a clause was sent to the model "
    "and answered, not that the answer was right. Detection is measured by the must-flag "
    "recall and the other detection rates, which never use this field."
)


def case_ids(case: HeldoutCase) -> tuple[UUID, UUID]:
    """Stable contract and OCR-run ids per case, so two runs build byte-identical reports."""
    return (uuid5(NAMESPACE_URL, f"safenest-heldout-v2/{case.case_id}/contract"),
            uuid5(NAMESPACE_URL, f"safenest-heldout-v2/{case.case_id}/ocr"))


def build_clauses(case: HeldoutCase, contract_id: UUID) -> list[ContractClause]:
    return [to_contract_clause(clause, contract_id, block_index=index)
            for index, clause in enumerate(case.clauses)]


class _V1Unavailable:
    """What production runs when Query Generator v1 gives nothing: no topic from the generator."""

    def generate(self, clause: ContractClause):
        raise QueryGenerationError("provider_unavailable")


class _V1Replay:
    def __init__(self, outputs: Mapping[str, LegalQueryGeneration]):
        self.outputs = outputs

    def generate(self, clause: ContractClause) -> LegalQueryGeneration:
        return self.outputs[clause.clause_id]


class _EmptyRetrieval:
    """No legal corpus: the contract-only path, with nothing to retrieve or expand."""

    def retrieve(self, _query: str) -> list:
        return []

    def expand(self, _candidates) -> list:
        return []


@dataclass(frozen=True)
class CaseRun:
    case: HeldoutCase
    report: object
    trace: ClauseTrace            # the target clause's internal trace
    usage: ScreeningUsage | None  # observed (uncapped) usage; None when not available
    target_index: int = 0


def run_case(case: HeldoutCase, *, v1_outputs: Mapping[str, LegalQueryGeneration] | None = None,
             reasoner=None, limits: ScreeningLimits | None = None,
             input_limit: int | None = None) -> CaseRun:
    """Run the real service on one case. ``gold`` is never read here.

    ``reasoner=None`` is the deterministic baseline (keyword scan, no Gemini). Anything else is
    the caller's explicit choice and must never be a live client without authorisation.
    """
    contract_id, ocr_run_id = case_ids(case)
    clauses = build_clauses(case, contract_id)
    if v1_outputs is None:
        generator = _V1Unavailable()
    else:
        missing = [clause.clause_id for clause in clauses if clause.clause_id not in v1_outputs]
        if missing:
            raise ValueError(f"v1 output missing for clause_id {missing[0]!r}")
        generator = _V1Replay(v1_outputs)
    options = {"reasoning_input_token_limit": input_limit} if input_limit else {}
    service = MvpContractReviewService(
        generator, _EmptyRetrieval(), reasoner=reasoner,
        screening_limits=limits or ScreeningLimits(), **options)
    report, traces, usage = service.review_clauses_diagnosed(
        clauses, contract_id=contract_id, ocr_run_id=ocr_run_id)
    target = next(i for i, clause in enumerate(clauses) if clause.clause_id == case.target_clause_id)
    return CaseRun(case, report, traces[target], usage, target)


def run_deterministic(case: HeldoutCase, *,
                      v1_outputs: Mapping[str, LegalQueryGeneration] | None = None
                      ) -> tuple[object, ClauseTrace]:
    run = run_case(case, v1_outputs=v1_outputs)
    return run.report, run.trace


@dataclass
class Metrics:
    cases: int = 0
    # --- detection, from the internal trace only (never from technical completeness) ---
    units_must_flag: int = 0
    missed_must_flag: int = 0
    units_nice_to_flag: int = 0
    nice_to_flag_found: int = 0
    risks_total: int = 0
    risks_on_units: int = 0
    wrong_type: int = 0
    risks_off_unit: int = 0          # over-flagging: no unit, or any risk in a no_risk case
    no_risk_cases: int = 0
    no_risk_cases_flagged: int = 0
    dropped_risk_cap: int = 0
    dropped_spans_exceeded: int = 0
    widened_to_clause: int = 0
    # --- qualifiers and provenance (display spans) ---
    units_with_qualifiers: int = 0              # units with an assigned risk and >=1 qualifier
    context_preserved: int = 0
    units_with_qualifiers_unassigned: int = 0   # qualifier units no risk was assigned to
    spans_total: int = 0
    spans_exact: int = 0
    # --- title / heading ---
    must_flag_units_in_heading: int = 0
    must_flag_units_in_heading_missed: int = 0
    anchor_only_in_title_flags: int = 0
    # --- technical screening (all clauses of every report) ---
    clauses_total: int = 0
    screening_complete: int = 0
    screening_incomplete_by_reason: dict[str, int] = field(default_factory=dict)
    clauses_windowed: int = 0
    windows_total: int = 0
    windows_completed: int = 0
    target_complete: int = 0
    complete_but_missed: int = 0     # target clause complete while a must-flag unit was missed
    # --- usage, observed, per report ---
    requests_used: int = 0
    input_tokens_used: int = 0
    output_tokens_used: int = 0
    requests_max_per_report: int = 0
    reports_with_budget_violation: int = 0


def _merge(ranges: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def assigned_units(case: HeldoutCase, run_trace: Sequence[tuple[int, int]]) -> list[int | None]:
    """Unit index per detected focus range: the unit with the longest overlap, the earlier one on
    a tie, None when the focus touches no unit. Display spans are never consulted."""
    units = case.gold.risky_units
    result: list[int | None] = []
    for focus_start, focus_end in run_trace:
        best, best_key = None, (0, 0)
        for index, unit in enumerate(units):
            overlap = min(unit.end, focus_end) - max(unit.start, focus_start)
            if overlap > 0 and (overlap, -unit.start) > best_key:
                best, best_key = index, (overlap, -unit.start)
        result.append(best)
    return result


def _span_range(clause: HeldoutClause, span) -> tuple[int, int]:
    """A displayed span in full-text coordinates (segment-local offsets plus the segment start;
    the joining newline belongs to no segment)."""
    base = sum(len(segment.text) + 1 for segment in clause.source_segments[:span.segment_index])
    return base + span.start_offset, base + span.end_offset


def _span_is_exact(clause: HeldoutClause, span) -> bool:
    segments = clause.source_segments
    if not 0 <= span.segment_index < len(segments):
        return False
    segment = segments[span.segment_index]
    return (segment.text[span.start_offset:span.end_offset] == span.source_text
            and span.page_number == segment.page_number
            and span.source_sha256 == hashlib.sha256(segment.text.encode("utf-8")).hexdigest())


def compute_metrics(runs: Sequence[CaseRun]) -> Metrics:
    m = Metrics()
    for run in runs:
        case, report = run.case, run.report
        m.cases += 1
        target_clause = next(c for c in case.clauses if c.clause_id == case.target_clause_id)
        target_item = next(item for item in report.items if item.clause_id == case.target_clause_id)
        units = case.gold.risky_units
        focus = [(r.focus_start, r.focus_end) for r in run.trace.risks]
        owner = assigned_units(case, focus)

        m.risks_total += len(run.trace.risks)
        for trace_risk, unit_index in zip(run.trace.risks, owner, strict=True):
            if trace_risk.display_mode == "clause_widened":
                m.widened_to_clause += 1
            if unit_index is None:
                m.risks_off_unit += 1
            else:
                m.risks_on_units += 1
                if trace_risk.risk_type not in units[unit_index].acceptable_risk_types:
                    m.wrong_type += 1
        for dropped in run.trace.dropped:
            if dropped.reason == "risk_cap":
                m.dropped_risk_cap += 1
            elif dropped.reason == "spans_exceeded":
                m.dropped_spans_exceeded += 1
        if case.gold.no_risk:
            m.no_risk_cases += 1
            m.no_risk_cases_flagged += bool(run.trace.risks)

        heading_end = title_end(target_clause.full_text)
        missed_here = 0
        for index, unit in enumerate(units):
            found = index in owner
            if unit.severity == "must_flag":
                m.units_must_flag += 1
                m.missed_must_flag += not found
                missed_here += not found
                if unit.start < heading_end:
                    m.must_flag_units_in_heading += 1
                    m.must_flag_units_in_heading_missed += not found
            else:
                m.units_nice_to_flag += 1
                m.nice_to_flag_found += found
            if unit.qualifier_spans:
                if not found:
                    m.units_with_qualifiers_unassigned += 1
                    continue
                m.units_with_qualifiers += 1
                covers = [
                    _merge([_span_range(target_clause, span)
                            for span in target_item.potential_risks[k].source_spans])
                    for k, who in enumerate(owner) if who == index
                ]
                if any(all(any(lo <= q.start and q.end <= hi for lo, hi in merged)
                           for q in unit.qualifier_spans) for merged in covers):
                    m.context_preserved += 1
        m.anchor_only_in_title_flags += "ISSUE_ANCHOR_ONLY_IN_TITLE" in target_item.review_flags

        by_id = {clause.clause_id: clause for clause in case.clauses}
        for item in report.items:
            for risk in item.potential_risks:
                for span in risk.source_spans:
                    m.spans_total += 1
                    m.spans_exact += _span_is_exact(by_id[item.clause_id], span)

        for item in report.items:
            m.clauses_total += 1
            m.screening_complete += item.screening_status == "complete"
            for reason in item.screening_incomplete_reasons:
                m.screening_incomplete_by_reason[reason] = (
                    m.screening_incomplete_by_reason.get(reason, 0) + 1)
            m.clauses_windowed += item.screening_windows_total > 1
            m.windows_total += item.screening_windows_total
            m.windows_completed += item.screening_windows_completed
        target_complete = target_item.screening_status == "complete"
        m.target_complete += target_complete
        m.complete_but_missed += target_complete and missed_here > 0

        coverage = report.screening_coverage
        requests = run.usage.requests if run.usage else (coverage.requests_used if coverage else 0)
        m.requests_used += requests
        m.requests_max_per_report = max(m.requests_max_per_report, requests)
        m.input_tokens_used += run.usage.input_tokens if run.usage else (
            coverage.input_tokens_used if coverage else 0)
        m.output_tokens_used += run.usage.output_tokens if run.usage else (
            coverage.output_tokens_used if coverage else 0)
        m.reports_with_budget_violation += bool(run.usage and run.usage.violations)
    return m


def metrics_by_phenomenon(runs: Sequence[CaseRun]) -> dict[str, Metrics]:
    """One Metrics per phenomenon, all of them listed; a phenomenon with no case shows cases=0.
    A case with several phenomena is counted under each (the overall total counts it once)."""
    return {name: compute_metrics([run for run in runs if name in run.case.phenomena])
            for name in PHENOMENA}


def _rate(n: int, of: int) -> dict:
    return {"n": n, "of": of, "value": (n / of) if of else None}


def rates(m: Metrics) -> dict:
    """Counts with their denominators; no value is given for an empty denominator."""
    found = m.units_must_flag - m.missed_must_flag
    return {
        "must_flag_recall": _rate(found, m.units_must_flag),
        "must_flag_missed_rate": _rate(m.missed_must_flag, m.units_must_flag),
        "wrong_type_rate": _rate(m.wrong_type, m.risks_on_units),
        "over_flag_rate": _rate(m.risks_off_unit, m.risks_total),
        "no_risk_case_flag_rate": _rate(m.no_risk_cases_flagged, m.no_risk_cases),
        "qualifier_preservation": _rate(m.context_preserved, m.units_with_qualifiers),
        "provenance_exact_rate": _rate(m.spans_exact, m.spans_total),
        "heading_unit_miss_rate": _rate(m.must_flag_units_in_heading_missed,
                                        m.must_flag_units_in_heading),
        "screening_complete_rate": _rate(m.screening_complete, m.clauses_total),
        "complete_but_missed_rate": _rate(m.complete_but_missed, m.target_complete),
        "incomplete_rate_by_reason": {
            reason: _rate(count, m.clauses_total)
            for reason, count in sorted(m.screening_incomplete_by_reason.items())},
    }


# Everything whose content can change a prediction or a screening outcome on the evaluated path:
# clause extraction and query planning (kept because the service imports them and v1 outputs are
# bound to the clause by them), the service and its helpers, the reasoner's prompt/validation, the
# budget, and the DTOs/quote types they share. Paths are relative to ``app/``.
_FINGERPRINT_FILES = (
    "services/clause_screening.py",
    "services/contract_legal_retrieval.py",
    "services/contract_risk_presentation.py",
    "services/legal_query_planning.py",
    "services/legal_reasoning_mvp.py",
    "services/mvp_contract_review.py",
    "services/screening_budget.py",
    "services/semantic_legal_query_planning.py",
    "services/semantic_legal_query_planning_lite.py",
    "integrations/ai/gemini_legal_queries.py",
    "integrations/ai/gemini_legal_reasoning.py",
    "integrations/ai/gemini_semantic_query_planner.py",
    "integrations/ai/gemini_semantic_query_planner_lite.py",
    "schemas/contract_legal_queries.py",
    "schemas/contract_risk_selection.py",
    "schemas/mvp_contract_review.py",
)

_INFRASTRUCTURE = "infrastructure/config/rate limiting; not exercised offline and never changes a prediction"
_CORPUS = ("legal corpus, retrieval and extraction models/services; the harness uses an empty "
           "retrieval, so they are imported but not executed")
# Modules the evaluated path imports but that cannot change its result, each with the reason. A new
# import must be added to one of the two lists; the completeness test fails until it is.
_FINGERPRINT_EXCLUDED = {
    "app.core.config": _INFRASTRUCTURE,
    "app.integrations.ai.runtime": _INFRASTRUCTURE,
    "app.integrations.ai.telemetry": "payload-free local telemetry; off unless enabled and never changes a prediction",
    "app.integrations.ai": "package marker",
    "app.integrations.supabase.client": _INFRASTRUCTURE,
    "app.repositories.legal_vectors": _INFRASTRUCTURE,
    "app.integrations.ai.gemini_embedding": "embedding provider; retrieval is empty in the harness",
    "app.services": "package marker",
    **{f"app.schemas.{name}": _CORPUS for name in (
        "extractions", "gemini_embedding", "legal_acceptance", "legal_activation",
        "legal_chunker", "legal_ingestion", "legal_markdown_parser", "legal_parser",
        "legal_retrieval")},
    **{f"app.services.{name}": _CORPUS for name in (
        "legal_amendment_resolution", "legal_chunker", "legal_corpus_activation", "legal_lexical_query",
        "legal_embedding_input", "legal_markdown_acceptance", "legal_markdown_chunker",
        "legal_markdown_context", "legal_parser_readiness", "legal_retrieval")},
}


def pipeline_fingerprint(*, app_dir: Path | None = None, harness_file: Path | None = None) -> str:
    """Hash of the pipeline sources listed above plus this harness.

    It ties a recorded baseline to the code that produced it: any change to a covered file gives
    a different fingerprint. It is not a hash of the repository and not a version system; the
    excluded modules (``_FINGERPRINT_EXCLUDED``) are deliberately outside it.
    """
    app = app_dir or Path(__file__).resolve().parents[1] / "app"
    digest = hashlib.sha256()
    for relative in _FINGERPRINT_FILES:
        digest.update(f"{relative}:{file_sha256(app / relative)}\n".encode())
    digest.update(f"scripts/risk_heldout_v2.py:{file_sha256(harness_file or Path(__file__))}\n".encode())
    return digest.hexdigest()


@contextmanager
def proposal_fraction(value: float) -> Iterator[None]:
    """Temporarily set WINDOW_PROPOSAL_FRACTION; always restored, even when the run fails."""
    original = clause_screening.WINDOW_PROPOSAL_FRACTION
    clause_screening.WINDOW_PROPOSAL_FRACTION = value
    try:
        yield
    finally:
        clause_screening.WINDOW_PROPOSAL_FRACTION = original


def summarise(runs: Sequence[CaseRun]) -> dict:
    overall = compute_metrics(runs)
    return {"cases": overall.cases, "metrics": asdict(overall), "rates": rates(overall),
            "by_phenomenon": {name: {"metrics": asdict(m), "rates": rates(m)}
                              for name, m in metrics_by_phenomenon(runs).items()}}


def _compare(cases: Sequence[HeldoutCase], make_reasoner: Callable | None, *,
             evaluation: Literal["synthetic", "frozen"], cases_sha256: str | None,
             limits: ScreeningLimits | None, input_limit: int, fractions: Sequence[float]) -> dict:
    if make_reasoner is None:
        raise ValueError("a reasoner factory is required: the deterministic branch has no windows")
    limits = limits or ScreeningLimits()
    results = {}
    for fraction in fractions:
        with proposal_fraction(fraction):
            runs = [run_case(case, reasoner=make_reasoner(), limits=limits, input_limit=input_limit)
                    for case in cases]
        results[str(float(fraction))] = summarise(runs)
    result = {"evaluation": evaluation, "harness_version": HARNESS_VERSION,
              "cases_sha256": cases_sha256, "pipeline_fingerprint": pipeline_fingerprint(),
              "conditions": {"input_limit": input_limit, "limits": {
                  "max_requests": limits.max_requests, "max_input_tokens": limits.max_input_tokens,
                  "max_output_tokens": limits.max_output_tokens}},
              "runs": results}
    if evaluation == "synthetic":
        result["warning"] = ("not a frozen evaluation: the cases did not come from a verified, "
                             "frozen dataset, so this says nothing about system quality")
    return result


def compare_proposal_fractions(cases: Sequence[HeldoutCase], make_reasoner: Callable | None, *,
                               limits: ScreeningLimits | None = None, input_limit: int = 2048,
                               fractions: Sequence[float] = (1.0, 0.6)) -> dict:
    """SYNTHETIC comparison on cases the caller built (tests, plumbing). It carries no dataset hash
    and cannot be given one; use ``compare_frozen_proposal_fractions`` for a reportable result."""
    return _compare(cases, make_reasoner, evaluation="synthetic", cases_sha256=None,
                    limits=limits, input_limit=input_limit, fractions=fractions)


def compare_frozen_proposal_fractions(cases_path: Path, make_reasoner: Callable | None, *,
                                      limits: ScreeningLimits | None = None,
                                      input_limit: int = 2048,
                                      fractions: Sequence[float] = (1.0, 0.6)) -> dict:
    """The official comparison: cases come only from a verified frozen file, and the hash in the
    result is the hash of exactly the bytes that were loaded. Same cases, same limits, same input
    limit and a fresh reasoner per case; only the proposal fraction differs. It needs an explicit
    reasoner factory (no live client here) and refuses an unverified dataset before building one."""
    cases, digest = load_frozen_cases(cases_path)
    return _compare(cases, make_reasoner, evaluation="frozen", cases_sha256=digest,
                    limits=limits, input_limit=input_limit, fractions=fractions)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="risk_heldout_v2",
        description="Deterministic baseline on the frozen held-out v2 cases (no Gemini).")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--mode", choices=(V1_UNAVAILABLE, V1_REPLAY))
    parser.add_argument("--v1-outputs", type=Path)
    parser.add_argument("--out", type=Path, help="write the result once; refuse to overwrite")
    args = parser.parse_args(argv)

    try:
        cases, actual = load_frozen_cases(args.cases)
    except FrozenDatasetError as exc:
        return _fail(str(exc))
    except ValueError as exc:
        return _fail(str(exc))
    mode = args.mode or (V1_REPLAY if args.v1_outputs else V1_UNAVAILABLE)
    v1_outputs = None
    if mode == V1_REPLAY:
        if not args.v1_outputs or not args.v1_outputs.exists():
            return _fail("chưa có dữ liệu v1 đã ghi: chế độ v1_replay cần --v1-outputs; "
                         "không tự tạo dữ liệu thay thế.")
        raw = json.loads(args.v1_outputs.read_text("utf-8"))
        v1_outputs = {key: LegalQueryGeneration.model_validate(value) for key, value in raw.items()}
    try:
        runs = [run_case(case, v1_outputs=v1_outputs) for case in cases]
    except ValueError as exc:
        return _fail(str(exc))
    result = {
        "mode": mode, "cases_sha256": actual, "harness_version": HARNESS_VERSION,
        "pipeline_fingerprint": pipeline_fingerprint(), "reasoner": None,
        **summarise(runs),
        "screening": {"note": _SCREENING_NOTE},
    }
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        try:
            with args.out.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            return _fail(f"{args.out.name} đã tồn tại: không ghi đè kết quả baseline đã ghi.")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
