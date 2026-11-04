"""Phase 3 bounded live runner: Tier 1 (Gemini, contract-only) and Tier 2 (Gemini + Supabase RAG).

Default execution is OFFLINE: it validates the synthetic cases, configuration presence (never values)
and the namespace manifest, prints the request/token/cost plan and exits. Live execution needs
``--execute-live-authorized`` plus ``--out-dir`` outside the repository.

A finished program is never a PASS. Each case gets one status from the evidence in its own report:
GEMINI_VERIFIED, FALLBACK_ONLY, RETRIEVAL_VERIFIED, BUDGET_EXHAUSTED, ABORTED (NOT_RUN if never
reached). Cost figures are estimates from UNVERIFIED prices. No raw provider output, key or exception
text is written; artifacts hold counts, categories, flags and the synthetic report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse
from uuid import uuid4

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider
from app.integrations.ai.gemini_legal_queries import (
    _REFERENCE,
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
    _Candidate,
)
from app.integrations.ai.gemini_legal_reasoning import GeminiLegalReasoner, GeminiReasoningSettings
from app.integrations.ai.runtime import GeminiRuntime, ModelPricing, RequestEvent
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    ExtractionMethod,
    InputQuality,
    PageSourceProvenance,
)
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_ingestion import VectorNamespace
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.legal_lexical_query import lexical_builder_from_env
from app.services.legal_reasoning_mvp import validate_risk_selection
from app.services.legal_retrieval import HybridRetrievalService
from app.services.mvp_contract_review import MvpContractReviewService, _context_key, _point_letter
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.risk_report_invariants import (
    assert_closed_vocabulary,
    assert_reference_provenance,
)
from scripts.phase3_retrieval_diagnostics import RetrievalObserver, resolve_targets

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = Path(__file__).resolve().parents[1] / "app/tests/ai/fixtures/phase3_synthetic/cases.json"

# Identity of the owner-approved DEVELOPMENT namespace (same values the earlier runs were bound to).
APPROVED_MANIFEST_SHA256 = "5010c311b1bb3d4dcdaf5f58f321d3f6fbfb4c983405270b2e07a9d6fe76f01b"
APPROVED_NAMESPACE_ID = "57c0396bfaa7d59abff73e84b605d262ba443232fe4d582cd3b1176e1cdcfe22"
EXPECTED_HOST = "fntbymywgrjrdghqmixp.supabase.co"

GEMINI_VERIFIED = "GEMINI_VERIFIED"
FALLBACK_ONLY = "FALLBACK_ONLY"
RETRIEVAL_VERIFIED = "RETRIEVAL_VERIFIED"
BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
ABORTED = "ABORTED"
NOT_RUN = "NOT_RUN"

# Ceilings are PER RUN. Nothing enforces a total across several runs (separate processes share no
# state): the operator keeps the running total, the runner only limits each invocation.
CEILINGS = {1: 40, 2: 40}
CEILING_COST_USD = 0.15           # per run, against the forecast below; it is not a billing cap
MAX_SLEEP_SECONDS = 5.0           # a longer quota wait aborts the run instead of sleeping
DB_TIMEOUT_SECONDS = 15           # PostgREST timeout of this runner's own Supabase client (library default 120)
PRICING_STATUS = ("OWNER_CONFIRMED_STANDARD_PAID_TIER_2026-11-03; forecast only, "
                  "the provider invoice is NOT capped by this runner")
# USD per million tokens, Standard Paid Tier text, as confirmed by the owner (3.1 on 2026-11-03). count_tokens is free at
# the provider; it is priced as input here on purpose (conservative).
PRICES = {"gemini-3.1-flash-lite": ModelPricing(0.25, 1.50),
          "gemini-3.5-flash-lite": ModelPricing(0.30, 2.50),
          "gemini-embedding-2": ModelPricing(0.20, None)}
DEFAULT_MODELS = {"query": "gemini-3.5-flash-lite", "reasoning": "gemini-3.5-flash-lite",
                  "embedding": "gemini-embedding-2"}
# Worst case per request: (input tokens, output tokens, model role). Query embeddings are short
# (a query is at most 500 characters), so 512 tokens is their ceiling; the counted value is observed.
# max_output_tokens bounds the visible output; whether hidden reasoning tokens would add to billed
# output for a given model is UNVERIFIED.
FORECAST = {
    "legal_query_count_tokens": (2048, 0, "query"),
    "legal_query_generation": (2048, 384, "query"),
    "risk_selection_count_tokens": (2048, 0, "reasoning"),
    "risk_selection_generation": (2048, 1024, "reasoning"),
    "count_tokens": (512, 0, "embedding"),
    "embedding": (512, 0, "embedding"),
}
# Requests per clause, worst case: query generator; selection (count + generate) one window;
# +1 when legal references force a recount; retrieval = queries x attempts x (count + embed).
QUERY_REQUESTS, SELECTION_REQUESTS, REFERENCE_RECOUNT = 2, 2, 1
RETRIEVAL_QUERIES, RETRIEVAL_ATTEMPTS, EMBED_REQUESTS = 1, 2, 2
PLAN_MARGIN = 2


class LiveStop(RuntimeError):
    """Raised before a request that must not be sent. Carries a stable reason, never content."""


@dataclass(frozen=True)
class Caps:
    max_requests: int
    max_input_tokens: int
    max_output_tokens: int
    max_cost_usd: float


def require_priced(models: dict[str, str]) -> None:
    """Refuse a model the forecast has no price for, rather than assuming another model's rates."""
    if set(models) != set(DEFAULT_MODELS) or any(model not in PRICES for model in models.values()):
        raise ValueError("model_not_priced")


def _cost(input_tokens: int, output_tokens: int, role: str, models: dict[str, str]) -> float:
    price = PRICES[models[role]]
    return (input_tokens * (price.input_usd_per_million_tokens or 0.0)
            + output_tokens * (price.output_usd_per_million_tokens or 0.0)) / 1_000_000


def _plan_requests(operations: list[str], models: dict[str, str]) -> dict:
    tokens_in = sum(FORECAST[op][0] for op in operations)
    tokens_out = sum(FORECAST[op][1] for op in operations)
    cost = sum(_cost(FORECAST[op][0], FORECAST[op][1], FORECAST[op][2], models) for op in operations)
    return {"requests": len(operations), "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_usd": round(cost, 6)}


def plan_case(case: dict, tier: int, mode: str, models: dict[str, str] = DEFAULT_MODELS) -> dict:
    """Worst-case request plan for one case, derived from the same table the ledger enforces."""
    operations: list[str] = []
    for _ in case["clauses"]:
        operations += ["legal_query_count_tokens", "legal_query_generation"]
        operations += ["risk_selection_count_tokens", "risk_selection_generation"]
        if tier == 2 and mode == "live":
            operations += ["risk_selection_count_tokens"]       # recount without references
            operations += ["count_tokens", "embedding"] * (RETRIEVAL_QUERIES * RETRIEVAL_ATTEMPTS)
    return _plan_requests(operations, models)


def plan_tier(cases: list[dict], tier: int, models: dict[str, str] = DEFAULT_MODELS) -> dict:
    total = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    for case in cases:
        mode = "empty" if tier == 1 else case["tier2"]["retrieval"]
        for key, value in plan_case(case, tier, mode, models).items():
            total[key] += value
    total["requests"] += PLAN_MARGIN
    total["cost_usd"] = round(total["cost_usd"], 6)
    return total


def caps_for(cases: list[dict], tier: int, requested: int | None = None,
             models: dict[str, str] = DEFAULT_MODELS) -> Caps:
    plan = plan_tier(cases, tier, models)
    requests = min(plan["requests"], CEILINGS[tier], requested or plan["requests"])
    return Caps(requests, plan["input_tokens"], plan["output_tokens"],
                min(round(plan["cost_usd"] * 1.25 + 0.005, 6), CEILING_COST_USD))


def database_plan(cases: list[dict]) -> dict:
    """Supabase reads a Tier 2 run can make. The method-call cap is enforced by ReadOnlyRepository."""
    live_clauses = sum(len(c["clauses"]) for c in cases if c["tier2"]["retrieval"] == "live")
    attempts = live_clauses * RETRIEVAL_QUERIES * RETRIEVAL_ATTEMPTS
    return {
        "per_retrieval_attempt": {"rpc_search": 1, "rpc_lexical_search": 1, "exact_lookup": 0,
                                  "table_reads_in_load_evidence": "1 to 3"},
        "retrieval_attempts_max": attempts, "method_call_cap": 1 + 3 * attempts,
        "http_calls_worst_case": 2 + 5 * attempts,    # + preflight RPC and the namespace-row SELECT
        "writes": 0, "rpc_retries": 0, "request_timeout_seconds": DB_TIMEOUT_SECONDS,
        "note": ("method_call_cap is enforced; HTTP calls per method are bounded by the repository code, "
                 "not counted live. Rows returned are bounded by POOL_SIZE=40 per branch."),
    }


class Ledger:
    """Counts every Gemini request (count_tokens included) BEFORE it is sent and enforces the caps.

    ``reserve`` is the ``on_request`` hook of every provider. Once ``halt`` has been called nothing
    more is reserved, so a cap or an abort condition cannot be talked past.
    """

    def __init__(self, caps: Caps, *, path: Path | None = None,
                 models: dict[str, str] | None = None) -> None:
        self.caps = caps
        self.models = dict(models or DEFAULT_MODELS)
        self.observed_cost = 0.0
        self.requests = 0
        self.reserved_input = 0
        self.reserved_output = 0
        self.reserved_cost = 0.0
        self.observed_input = 0
        self.observed_output = 0
        self.stop_kind: str | None = None        # "budget" or "abort"
        self.stop_reason: str | None = None
        self.operations: list[str] = []
        self.events: list[dict] = []
        self.context: dict = {"tier": None, "case": None}
        self._file = path.open("x", encoding="utf-8") if path else None

    def close(self) -> None:
        if self._file:
            self._file.close()

    def halt(self, kind: str, reason: str) -> None:
        if self.stop_reason is None:
            self.stop_kind, self.stop_reason = kind, reason

    def reserve(self, operation: str) -> None:
        if self.stop_reason is not None:
            raise LiveStop(self.stop_reason)
        forecast = FORECAST.get(operation)
        if forecast is None:
            self.halt("abort", "unknown_operation")        # fail closed: never send what is not priced
            raise LiveStop(self.stop_reason)
        tokens_in, tokens_out, role = forecast
        try:
            cost = _cost(tokens_in, tokens_out, role, self.models)
        except KeyError:
            self.halt("abort", "model_not_priced")
            raise LiveStop(self.stop_reason) from None
        if (self.requests + 1 > self.caps.max_requests
                or self.reserved_input + tokens_in > self.caps.max_input_tokens
                or self.reserved_output + tokens_out > self.caps.max_output_tokens
                or self.reserved_cost + cost > self.caps.max_cost_usd):
            self.halt("budget", "request_or_token_or_cost_cap")
            raise LiveStop(self.stop_reason)
        self.requests += 1
        self.reserved_input += tokens_in
        self.reserved_output += tokens_out
        self.reserved_cost += cost
        self.operations.append(operation)
        if self._file:                                        # written before the request is sent
            self._file.write(json.dumps({"n": self.requests, "operation": operation,
                                         **self.context}) + "\n")
            self._file.flush()

    def observe(self, event: RequestEvent) -> None:
        self.observed_input += event.input_token_count or 0
        self.observed_output += event.output_token_count or 0
        self.observed_cost += event.cost_estimate_usd or 0.0
        self.events.append({
            "operation": event.operation, "outcome": event.outcome, "http_status": event.http_status,
            "error_category": event.error_category, "latency_ms": event.latency_ms,
            "input_tokens": event.input_token_count, "output_tokens": event.output_token_count,
            "case": self.context.get("case"),
        })
        if event.outcome == "error" and (
                event.http_status in (401, 403, 429) or event.error_category == "provider_rate_limited"):
            self.halt("abort", f"provider_status_{event.http_status or event.error_category}")

    def summary(self) -> dict:
        return {
            "requests_reserved": self.requests, "requests_cap": self.caps.max_requests,
            "operations": dict(sorted(_count(self.operations).items())),
            "input_tokens_reserved": self.reserved_input, "output_tokens_reserved": self.reserved_output,
            "input_tokens_observed": self.observed_input, "output_tokens_observed": self.observed_output,
            "cost_usd_worst_case_reserved": round(self.reserved_cost, 6),
            "cost_usd_observed_estimate": round(self.observed_cost, 6),
            "models": dict(self.models),
            "cost_cap_usd": self.caps.max_cost_usd, "pricing_status": PRICING_STATUS,
            "stop_kind": self.stop_kind, "stop_reason": self.stop_reason,
        }


def _count(values: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return counts


def make_sleep_guard(ledger: Ledger, sleeper=time.sleep):
    def guard(delay: float) -> None:
        if delay > MAX_SLEEP_SECONDS:
            ledger.halt("abort", "quota_wait_exceeds_limit")
            raise LiveStop(ledger.stop_reason)
        sleeper(delay)
    return guard


def build_runtime(ledger: Ledger, *, base: GeminiRuntime | None = None, sleeper=time.sleep):
    base = base or GeminiRuntime.from_env()
    return GeminiRuntime(
        default_limit=base.default_limit, model_limits=base.model_limits,
        model_pricing={model: PRICES[model] for model in set(ledger.models.values())},
        event_sink=ledger.observe, max_concurrency=1, sleep=make_sleep_guard(ledger, sleeper),
    )


# ---- cases and inputs ------------------------------------------------------------------------

def load_cases(path: Path = CASES_PATH) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    ids = [case["id"] for case in cases]
    if data.get("authoring") != "AI_SYNTHETIC_UNREVIEWED" or len(set(ids)) != len(ids):
        raise ValueError("phase3_cases_invalid")
    for case in cases:
        if not case["clauses"] or not isinstance(case["expect"].get("min_ai_risks"), int):
            raise ValueError("phase3_case_invalid")
        tier2 = case.get("tier2")
        if tier2 is not None and tier2.get("retrieval") not in ("live", "empty", "error"):
            raise ValueError("phase3_case_invalid")
    return cases


def select_cases(cases: list[dict], tier: int, ids: list[str] | None = None) -> list[dict]:
    chosen = [case for case in cases if (case["tier1"] if tier == 1 else case["tier2"] is not None)]
    if ids:
        unknown = set(ids) - {case["id"] for case in chosen}
        if unknown:
            raise ValueError("phase3_unknown_case")
        chosen = [case for case in chosen if case["id"] in ids]
    return chosen


def build_extraction(case: dict) -> ContractExtractionResult:
    """A synthetic text contract as a digital-text page: hashed source, no OCR involved."""
    text = "\n\n".join(case["clauses"])
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return ContractExtractionResult(
        contract_id=uuid4(), method=ExtractionMethod.OCR, input_quality=InputQuality.ACCEPTABLE,
        pages=[ExtractedPage(
            page_number=1, blocks=[ExtractedBlock(text=text)],
            provenance=PageSourceProvenance(source_sha256=digest, provider="pymupdf"),
        )],
        metadata=ExtractionMetadata(provider="pymupdf", attempts=0, latency_ms=0),
    )


# ---- pipeline pieces -------------------------------------------------------------------------

class EmptyRetrieval:
    """Retrieval that finds nothing: the contract-only path, with no embedding or database call."""

    def retrieve(self, query: str, **_options) -> list:
        return []

    def expand(self, candidates: list) -> list:
        return []


class ErrorRetrieval(EmptyRetrieval):
    def retrieve(self, query: str, **_options) -> list:
        raise LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED")


class ReadOnlyRepository:
    """Only the read methods of the vector repository, with a cap on method calls.

    A write attempt or a call over the cap raises ``LiveStop`` before it reaches Supabase. The cap
    counts repository methods; one method may issue up to three HTTP reads (load_evidence).
    """

    READ = frozenset({"search", "lexical_search", "exact_lookup", "load_evidence", "preflight"})

    def __init__(self, inner, *, max_calls: int | None = None, on_exceeded=None, on_timing=None,
                 on_result=None) -> None:
        self._inner = inner
        self._max_calls, self._on_exceeded, self._on_timing = max_calls, on_exceeded, on_timing
        self._on_result = on_result
        self.calls: dict[str, int] = {}

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def __getattr__(self, name: str):
        if name.startswith("_") or name not in self.READ:
            raise LiveStop("repository_write_forbidden")
        if self._max_calls is not None and self.total_calls >= self._max_calls:
            if self._on_exceeded is not None:
                self._on_exceeded()
            raise LiveStop("database_call_cap")
        self.calls[name] = self.calls.get(name, 0) + 1
        method = getattr(self._inner, name)
        if self._on_timing is None and self._on_result is None:
            return method

        def timed(*args, **kwargs):          # observes only; the same result or the same exception goes on
            started, outcome = time.perf_counter(), "ok"
            try:
                result = method(*args, **kwargs)
            except Exception:
                outcome = "error"
                raise
            finally:
                if self._on_timing is not None:
                    _safely(self._on_timing, name, _elapsed_ms(started), outcome)
            if self._on_result is not None:
                _safely(self._on_result, name, result)       # read-only view of rows already returned
            return result
        return timed


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _safely(callback, *args) -> None:
    """Telemetry must never decide the outcome of a run."""
    try:
        callback(*args)
    except Exception:       # shortcut: a broken diagnostic is dropped silently, never reported as a failure
        pass


class TimedRetrieval:
    """Times the two retrieval stages (search+rank, then expand+load) and delegates unchanged."""

    def __init__(self, inner, diagnostics) -> None:
        self._inner, self._diagnostics = inner, diagnostics

    def _timed(self, stage: str, method, argument):
        started, outcome = time.perf_counter(), "ok"
        try:
            return method(argument)
        except Exception:
            outcome = "error"
            raise
        finally:
            _safely(self._diagnostics.record_stage, stage, _elapsed_ms(started), outcome)

    def _observer(self):
        return getattr(self._diagnostics, "retrieval", None)

    def retrieve(self, query, **options):
        observer = self._observer()
        if observer is not None:
            _safely(observer.begin, getattr(self._diagnostics, "case_id", None), query, options.get("lexical_query"))
        try:
            result = self._timed("retrieve", lambda q: self._inner.retrieve(q, **options), query)
        except Exception as exc:
            if observer is not None:
                _safely(observer.record_error, "retrieve", exc)
            raise
        if observer is not None:
            _safely(observer.record_fused, result)
        return result

    def expand(self, candidates):
        observer = self._observer()
        try:
            result = self._timed("expand", self._inner.expand, candidates)
        except Exception as exc:
            if observer is not None:
                _safely(observer.record_error, "expand", exc)
            raise
        if observer is not None:
            _safely(observer.record_expansion, candidates, result)
        return result

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


def describe_references(references) -> dict:
    """Which excerpts went to the model, by identity and block kind only (never their text).

    A list item (``d) ...``) counts as paired when the reference right before it is a lead-in of the
    same context: a block ending with a colon. Format checks only, nothing is read for meaning.
    """
    identity, pairs, orphans = [], 0, 0
    for index, ref in enumerate(references):
        text = ref.excerpt.strip()
        previous = references[index - 1] if index else None
        if _point_letter(text):
            kind = "list_item"
            if previous is not None and _context_key(previous) == _context_key(ref) and (
                    previous.excerpt.strip().endswith(":")):
                pairs += 1
            else:
                orphans += 1
        elif text.startswith("#"):
            kind = "heading"
        else:
            kind = "paragraph"
        identity.append({"document_id": ref.document_id, "chunk_id": ref.chunk_id,
                         "block_index": ref.source_span.block_index, "kind": kind})
    for index, entry in enumerate(identity[:-1]):       # a colon block directly before a list item
        if entry["kind"] == "paragraph" and identity[index + 1]["kind"] == "list_item" and (
                references[index].excerpt.strip().endswith(":")):
            entry["kind"] = "lead_in"
    return {"reference_identity": identity, "pairs_sent": pairs, "orphan_points_sent": orphans,
            "pairing_triggered": pairs > 0}


STAGE_DB = {"retrieve": ("search", "lexical_search", "exact_lookup"), "expand": ("load_evidence",)}


def _db_summary(timings: list[dict]) -> dict:
    out: dict[str, dict] = {}
    for t in timings:
        row = out.setdefault(t["method"], {"calls": 0, "total_ms": 0, "max_ms": 0, "errors": 0})
        row["calls"] += 1
        row["total_ms"] += t["elapsed_ms"]
        row["max_ms"] = max(row["max_ms"], t["elapsed_ms"])
        row["errors"] += t["outcome"] == "error"
    return out


def database_timing_summary(timings: list[dict], *, namespace_select_ms: int | None = None) -> dict:
    out = _db_summary(timings)
    if namespace_select_ms is not None:
        out["namespace_select"] = {"calls": 1, "total_ms": namespace_select_ms,
                                   "max_ms": namespace_select_ms, "errors": 0}
    return out


def latency_breakdown(elapsed_ms: int, events: list[dict], trace: dict) -> dict:
    """Where one case's wall time went: Gemini (by role), retrieval stages, database methods, rest.

    Embedding time sits inside ``retrieve`` and database time inside ``retrieve``/``expand``, so only
    the Gemini query/selection calls and the two stages are subtracted for ``residual_ms``.
    """
    def spent(*prefixes):
        return sum(e["latency_ms"] or 0 for e in events if e["operation"].startswith(prefixes))

    stages = {s["stage"]: s["elapsed_ms"] for s in trace["stage_timings"]}
    db = _db_summary(trace["db_timings"])
    db_in = {stage: sum(db.get(m, {}).get("total_ms", 0) for m in methods)
             for stage, methods in STAGE_DB.items()}
    query, selection = spent("legal_query"), spent("risk_selection")
    embedding = spent("embedding", "count_tokens")
    retrieve, expand = stages.get("retrieve", 0), stages.get("expand", 0)
    return {
        "elapsed_ms": elapsed_ms, "gemini_query_ms": query, "gemini_selection_ms": selection,
        "embedding_ms": embedding, "retrieve_ms": retrieve, "expand_ms": expand,
        "retrieve_other_ms": retrieve - db_in["retrieve"] - embedding,
        "expand_non_db_ms": expand - db_in["expand"],
        "residual_ms": elapsed_ms - (query + selection + retrieve + expand), "db_ms": db,
        "local_ranking_selection": "UNAVAILABLE: runs inside the production review service; no safe "
                                   "measurement point without changing it (offline timing: section 7k)",
    }


# Labels for QueryGenerationError categories (the categories come from the production generator).
QUERY_FAILURE_GROUPS = {
    "provider_http": frozenset({"provider_timeout", "provider_unavailable", "provider_rate_limited",
                                "provider_request_rejected"}),
    "validator_rejection": frozenset({"unverified_legal_identifier", "duplicate_generated_query",
                                      "issue_type_invalid", "provider_response_invalid"}),
    "token_budget": frozenset({"token_count_response_invalid"}),
}


def query_failure_group(category: str) -> str:
    return next((group for group, members in QUERY_FAILURE_GROUPS.items() if category in members),
                "other")


class Diagnostics:
    """What happened to each query and selection, as stable codes and counts only.

    No query, quote, prompt or provider error text is kept. ``raw_dir`` (opt-in, synthetic inputs
    only, outside the repository) additionally keeps the model's raw answer for debugging.
    """

    def __init__(self, raw_dir: Path | None = None) -> None:
        self.raw_dir = raw_dir
        self.case_id: str | None = None
        self.queries: list[dict] = []        # one per Query Generator call (outcome, category, group)
        self.responses: list[dict] = []      # one per query response that reached us (identifier groups)
        self.selections: list[dict] = []     # one per Risk Selection call
        self.db_timings: list[dict] = []     # one per repository method that really ran
        self.stage_timings: list[dict] = []  # retrieve / expand stage of the retrieval service
        self.retrieval: RetrievalObserver | None = None   # ids/ranks/scores per retrieval attempt (Tier 2)
        self._raw = 0
        if raw_dir is not None:
            raw_dir.mkdir(parents=True, exist_ok=False)

    def observe_response(self, kind: str, response) -> None:
        text = getattr(response, "text", None)
        finish = [str(getattr(getattr(c, "finish_reason", None), "value", getattr(c, "finish_reason", None)))
                  for c in (getattr(response, "candidates", None) or [])]
        if kind == "query":
            record = {"case": self.case_id, "parse": "invalid", "queries": 0, "identifier_groups": []}
            try:
                queries = _Candidate.model_validate_json(text).queries
            except (ValueError, TypeError):
                queries = None
            if queries is not None:
                matches = [_REFERENCE.search(query) for query in queries]
                record.update(parse="ok", queries=len(queries),
                              identifier_groups=sorted(m.lastgroup for m in matches if m))
            self.responses.append(record)
        if self.raw_dir is not None and isinstance(text, str):
            self._raw += 1
            (self.raw_dir / f"raw_{self._raw:02d}_{kind}.json").write_text(
                json.dumps({"case": self.case_id, "kind": kind, "finish_reasons": finish,
                            "response_text": text}, ensure_ascii=False), encoding="utf-8")

    def record_db(self, method: str, elapsed_ms: int, outcome: str) -> None:
        self.db_timings.append({"case": self.case_id, "method": method, "elapsed_ms": elapsed_ms,
                                "outcome": outcome})

    def record_branch(self, method: str, rows) -> None:
        if self.retrieval is not None:
            self.retrieval.record_branch(method, rows)

    def record_stage(self, stage: str, elapsed_ms: int, outcome: str) -> None:
        self.stage_timings.append({"case": self.case_id, "stage": stage, "elapsed_ms": elapsed_ms,
                                   "outcome": outcome})

    def for_case(self, case_id: str) -> dict:
        return {"queries": [r for r in self.queries if r["case"] == case_id],
                "responses": [r for r in self.responses if r["case"] == case_id],
                "selections": [r for r in self.selections if r["case"] == case_id],
                "db_timings": [r for r in self.db_timings if r["case"] == case_id],
                "stage_timings": [r for r in self.stage_timings if r["case"] == case_id],
                "retrieval": self.retrieval.export(case_id) if self.retrieval is not None else []}


class InspectingModels:
    """``client.models`` passthrough that shows each answer to the diagnostics; never alters a call."""

    def __init__(self, inner, diagnostics: Diagnostics, kind: str, *, owner=None) -> None:
        self._inner, self._diagnostics, self._kind = inner, diagnostics, kind
        # genai.Client.__del__ closes the HTTP client under .models: keep the client as long as us.
        self._owner = owner

    def count_tokens(self, **kwargs):
        return self._inner.count_tokens(**kwargs)

    def generate_content(self, **kwargs):
        response = self._inner.generate_content(**kwargs)
        try:
            self._diagnostics.observe_response(self._kind, response)
        except (ValueError, TypeError, AttributeError, OSError):
            pass            # a diagnostic problem must never change what the pipeline sees
        return response


class RecordingGenerator:
    """Delegates to the real Query Generator and records the outcome of each call."""

    def __init__(self, inner, diagnostics: Diagnostics) -> None:
        self.inner, self.diagnostics = inner, diagnostics

    def generate(self, clause):
        record = {"case": self.diagnostics.case_id, "outcome": "error", "category": None,
                  "group": None, "status": None, "queries": 0}
        self.diagnostics.queries.append(record)
        try:
            generation = self.inner.generate(clause)
        except QueryGenerationError as exc:
            record.update(category=exc.category, group=query_failure_group(exc.category))
            raise
        except Exception as exc:
            record.update(category=type(exc).__name__, group="other")
            raise
        record.update(outcome="ok", status=generation.status, queries=len(generation.queries))
        return generation


class RecordingReasoner:
    """Delegates to the real reasoner and records what each selection call really did.

    The rejection codes come from the production validator, run again on the same candidate with
    the same arguments the service uses, so no validator rule is copied here.
    """

    def __init__(self, inner, diagnostics: Diagnostics | None = None) -> None:
        self.inner = inner
        self.diagnostics = diagnostics
        self.calls: list[dict] = []
        self.case_id: str | None = None

    def generate_selection(self, clause, topics, references, **kwargs):
        record = {"case": self.case_id, "references": len(references), "outcome": "error",
                  "error": None, "items": 0, "legal_notes": 0, "items_rejected": 0,
                  "notes_rejected": 0, "rejection_codes": []}
        _safely(lambda: record.update(describe_references(references)))
        self.calls.append(record)
        if self.diagnostics is not None:
            self.diagnostics.selections.append(record)
        try:
            result = self.inner.generate_selection(clause, topics, references, **kwargs)
        except Exception as exc:
            record["error"] = str(getattr(exc, "category", None) or type(exc).__name__)
            raise
        record.update(outcome="ok", items=len(result.candidate.items),
                      legal_notes=len(result.candidate.legal_notes))
        used = [] if getattr(result, "references_dropped", False) else list(references)
        try:
            validation = validate_risk_selection(clause, result.candidate, used,
                                                 selectable=kwargs.get("window"))
            record.update(items_rejected=validation.rejected_items,
                          notes_rejected=validation.rejected_notes,
                          rejection_codes=sorted(validation.rejections))
        except (ValueError, TypeError, AttributeError):
            record["rejection_codes"] = ["validator_unavailable"]
        return result


def verify_namespace(manifest_path: Path) -> VectorNamespace:
    """Bind to the owner-approved manifest by hash; nothing is guessed, copied or edited."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = data["manifest"]
    namespace = VectorNamespace.model_validate(manifest["namespace"])
    if (data["manifest_sha256"] != APPROVED_MANIFEST_SHA256
            or payload_hash(manifest) != APPROVED_MANIFEST_SHA256
            or manifest["namespace_id"] != namespace.namespace_id
            or namespace.namespace_id != APPROVED_NAMESPACE_ID
            or manifest["destination"] != {"host": EXPECTED_HOST, "environment": "development"}
            or namespace.dataset_kind != "corpus"):
        raise ValueError("namespace_manifest_mismatch")
    return namespace


def verify_embedding_settings(namespace: VectorNamespace, settings: GeminiEmbeddingSettings) -> None:
    if (settings.model != namespace.model_id or settings.model_revision != namespace.model_revision
            or settings.output_dimensionality != namespace.output_dimensionality
            or settings.input_policy_version != namespace.input_policy_version
            or settings.usable_input_tokens != namespace.usable_input_tokens):
        raise ValueError("embedding_namespace_configuration_mismatch")


@dataclass
class Pipeline:
    generator: object
    reasoner: RecordingReasoner
    live_retrieval: object | None = None
    diagnostics: Diagnostics = field(default_factory=Diagnostics)

    def service(self, case: dict, mode: str) -> MvpContractReviewService:
        retrieval = {"empty": EmptyRetrieval(), "error": ErrorRetrieval(),
                     "live": self.live_retrieval}[mode]
        if retrieval is None:
            raise ValueError("live_retrieval_not_configured")
        n = len(case["clauses"])
        return MvpContractReviewService(
            self.generator, retrieval, reasoner=self.reasoner, max_retrieval_queries_per_clause=1,
            lexical_query_builder=lexical_builder_from_env(),     # None unless the flag is explicitly ON
            screening_limits=ScreeningLimits(
                max_requests=max(4, 2 * n), max_input_tokens=max(4096, 4096 * n),
                max_output_tokens=max(2048, 2048 * n)),
        )


def _google_client(api_key: str, timeout_ms: int):
    """The same client options the providers use (no SDK retry, bounded timeout)."""
    from google import genai
    from google.genai import types

    return genai.Client(
        vertexai=False, api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta", timeout=timeout_ms,
                                       retry_options=types.HttpRetryOptions(attempts=1)),
    )


def build_pipeline(ledger: Ledger, runtime: GeminiRuntime, *, query_settings, reasoning_settings,
                   llm_client=None, retrieval=None, diagnostics: Diagnostics | None = None) -> Pipeline:
    diagnostics = diagnostics or Diagnostics()
    query_sdk = None if llm_client is not None else _google_client(
        query_settings.api_key, query_settings.timeout_ms)
    reasoning_sdk = None if llm_client is not None else _google_client(
        reasoning_settings.api_key, reasoning_settings.timeout_ms)
    query_models = llm_client if query_sdk is None else query_sdk.models
    reasoning_models = llm_client if reasoning_sdk is None else reasoning_sdk.models
    generator = GeminiLegalQueryGenerator(
        query_settings, client=SimpleNamespace(models=InspectingModels(query_models, diagnostics, "query", owner=query_sdk)),
        runtime=runtime, on_request=ledger.reserve)
    reasoner = GeminiLegalReasoner(
        reasoning_settings,
        client=SimpleNamespace(models=InspectingModels(reasoning_models, diagnostics, "reasoning",
                                                     owner=reasoning_sdk)),
        runtime=runtime, on_request=ledger.reserve)
    return Pipeline(RecordingGenerator(generator, diagnostics),
                    RecordingReasoner(reasoner, diagnostics), retrieval, diagnostics)


# ---- evaluation ------------------------------------------------------------------------------

def _flags(report) -> list[str]:
    return sorted({flag for item in report.items for flag in item.review_flags})


def _combine(states: list[str]) -> str:
    """Several VERIFIED/FAILED/PARTIAL/NOT_RUN states as one; NOT_RUN entries do not count."""
    live = [state for state in states if state != "NOT_RUN"]
    if not live:
        return "NOT_RUN"
    if all(state == "VERIFIED" for state in live):
        return "VERIFIED"
    return "FAILED" if all(state == "FAILED" for state in live) else "PARTIAL"


def _call_state(ok: int, total: int) -> str:
    return "NOT_RUN" if total == 0 else "VERIFIED" if ok == total else "FAILED" if ok == 0 else "PARTIAL"


def _counts(values: list[str]) -> dict[str, int]:
    return dict(sorted(_count(values).items()))


def analyze_case(case: dict, *, tier: int, mode: str, report, traces, clauses, calls: list[dict],
                 stopped: tuple[str, str] | None, trace: dict | None = None) -> dict:
    """Classify one finished case from its own report. ``stopped`` is (kind, reason) if the
    ledger halted while this case ran."""
    items = report.items
    ai_risks = sum(1 for trace in traces for risk in trace.risks if risk.origin == "ai")
    keyword_risks = sum(1 for trace in traces for risk in trace.risks if risk.origin == "keyword")
    selection_ok = sum(1 for call in calls if call["outcome"] == "ok")
    gemini_items = [item for item in items if item.reasoning_status.startswith("gemini_")]
    contexts = sum(a.source_checked_context_count + a.validated_evidence_count
                   for item in items for a in item.query_attempts)
    references_passed = sum(call["references"] for call in calls if call["outcome"] == "ok")
    invariants_ok, invariants_error = True, None
    try:
        for item in items:
            assert_closed_vocabulary(item, clauses)
        assert_reference_provenance(report, clauses)
    except AssertionError:
        invariants_ok, invariants_error = False, "invariant_violation"
    references = [r for item in items for r in (*item.legal_references, *item.reference_contexts)]
    flags = _flags(report)
    if stopped is not None:
        status = ABORTED if stopped[0] == "abort" else BUDGET_EXHAUSTED
    elif selection_ok > 0 and gemini_items:
        status = GEMINI_VERIFIED
        if tier == 2 and mode == "live" and contexts > 0 and references_passed > 0:
            status = RETRIEVAL_VERIFIED
    else:
        status = FALLBACK_ONLY
    trace = trace or {"queries": [], "responses": [], "selections": calls}
    query_calls = trace["queries"]
    usable_queries = sum(record["queries"] for record in query_calls)
    attempted = sum(1 for item in items for a in item.query_attempts
                    if a.outcome in ("abstain", "retry", "accepted_reference"))
    rejected_items = sum(call["items_rejected"] for call in calls)
    rejection_codes = _counts([code for call in calls for code in call["rejection_codes"]])
    api_query = _call_state(sum(r["outcome"] == "ok" for r in query_calls), len(query_calls))
    api_selection = _call_state(selection_ok, len(calls))
    completeness = "COMPLETE" if report.screening_status == "complete" else "INCOMPLETE"
    if mode != "live":
        retrieval_state = "NOT_RUN"
    elif status == RETRIEVAL_VERIFIED:
        retrieval_state = "VERIFIED"
    elif attempted == 0:
        retrieval_state = "NOT_RUN"                      # no usable query, nothing was retrieved
    elif contexts == 0 and ({"RETRIEVAL_SERVICE_UNAVAILABLE", "RETRIEVAL_DATA_INVALID",
                             "RETRIEVAL_CIRCUIT_OPEN"} & set(flags)):
        retrieval_state = "FAILED"
    else:
        retrieval_state = "PARTIAL"
    caveats = []
    failed_queries = [r for r in query_calls if r["outcome"] != "ok"]
    if failed_queries:
        caveats.append({"code": "query_generation_failed", "detail": {
            "clauses": len(failed_queries), "of": len(query_calls),
            "groups": _counts([r["group"] for r in failed_queries]),
            "categories": _counts([r["category"] for r in failed_queries])}})
    if usable_queries == 0:
        caveats.append({"code": "no_usable_queries", "detail": {"query_calls": len(query_calls)}})
    if completeness == "INCOMPLETE":
        caveats.append({"code": "screening_incomplete", "detail": {
            "clauses_incomplete": report.screening_coverage.incomplete_clauses,
            "of": report.screening_coverage.total_clauses,
            "by_reason": dict(report.screening_coverage.incomplete_by_reason)}})
    if mode == "live" and attempted == 0 and usable_queries > 0:
        caveats.append({"code": "queries_blocked_before_retrieval", "detail": {
            "generated": usable_queries, "attempt_outcomes": _counts(
                [a.outcome for item in items for a in item.query_attempts])}})
    if rejected_items:
        caveats.append({"code": "risk_items_rejected", "detail": {
            "items": rejected_items, "codes": rejection_codes}})
    contract_only_ok = None
    if mode in ("empty", "error"):
        retrieval_tried = any(a.outcome in ("abstain", "retry", "accepted_reference")
                              for item in items for a in item.query_attempts)
        contract_only_ok = (
            not references
            and all(i.legal_context_status == "no_validated_reference" for i in items)
            and (not case["expect"]["min_ai_risks"] or any(i.potential_risks for i in items))
            and (mode != "error" or not retrieval_tried or "RETRIEVAL_SERVICE_UNAVAILABLE" in flags))
    ai_risk_types = sorted(f"{risk.issue_code}/{risk.risk_type}"
                           for trace in traces for risk in trace.risks if risk.origin == "ai")
    return {
        "case": case["id"], "category": case["category"], "tier": tier, "retrieval_mode": mode,
        "status": status, "ai_risks": ai_risks, "ai_risk_types": ai_risk_types,
        "keyword_risks": keyword_risks,
        "reasoning_statuses": sorted({item.reasoning_status for item in items}),
        "screening_status": report.screening_status,
        "screening_coverage": report.screening_coverage.model_dump(),
        "selection_calls": {"ok": selection_ok, "error": len(calls) - selection_ok,
                            "errors": sorted({c["error"] for c in calls if c["error"]})},
        "contexts_retrieved": contexts, "references_passed_to_selection": references_passed,
        "references_in_report": len(references),
        "validated_references": sum(len(item.legal_references) for item in items),
        "source_checked_references": sum(len(item.reference_contexts) for item in items),
        "legal_observations": sum(len(item.legal_observations) for item in items),
        "expects_min_ai_risks": case["expect"]["min_ai_risks"],
        "invariants_ok": invariants_ok, "invariants_error": invariants_error,
        "contract_only_ok": contract_only_ok, "review_flags": flags,
        "stop": stopped[1] if stopped else None,
        "api_verification": {"query_generation": api_query, "risk_selection": api_selection},
        "screening_completeness": completeness, "retrieval_verification": retrieval_state,
        "caveats": caveats,
        "query_gate": {
            "generated": usable_queries, "retrieval_attempts": attempted,
            "attempt_outcomes": _counts([a.outcome for item in items for a in item.query_attempts])},
        "query_diagnostics": {
            "calls": [{"outcome": r["outcome"], "category": r["category"], "group": r["group"],
                       "status": r["status"], "queries": r["queries"]} for r in query_calls],
            "responses": [{"parse": r["parse"], "queries": r["queries"],
                           "identifier_groups": r["identifier_groups"]} for r in trace["responses"]]},
        "selection_diagnostics": {
            "calls": len(calls), "items_proposed": sum(call["items"] for call in calls),
            "items_rejected": rejected_items, "rejection_codes": rejection_codes,
            "notes_rejected": sum(call["notes_rejected"] for call in calls),
            # the validator exposes only a stable code; its inner branch is not available here
            "rejection_branch": "UNAVAILABLE" if rejection_codes else None,
            "p1_pairing": {"triggered": any(c.get("pairing_triggered") for c in calls),
                           "pairs_sent": sum(c.get("pairs_sent", 0) for c in calls),
                           "orphan_points_sent": sum(c.get("orphan_points_sent", 0) for c in calls)},
            "reference_calls": [{"references": c.get("reference_identity", []),
                                 "pairs_sent": c.get("pairs_sent", 0),
                                 "orphan_points_sent": c.get("orphan_points_sent", 0)} for c in calls]},
        "retrieval_diagnostics": {
            "attempts": (trace or {}).get("retrieval", []),
            # the service's own per-attempt counts, keyed by a hash of the query (the text is never kept)
            "report_attempts": [{
                "query_sha256": hashlib.sha256(a.query_text.encode("utf-8")).hexdigest(), "outcome": a.outcome,
                "retrieved_candidate_count": a.retrieved_candidate_count,
                "expanded_candidate_count": a.expanded_candidate_count,
                "source_checked_context_count": a.source_checked_context_count,
                "validated_evidence_count": a.validated_evidence_count,
                "context_block_reason_counts": a.context_block_reason_counts}
                for item in items for a in item.query_attempts]},
    }


def tier_verdict(tier: int, results: list[dict]) -> dict:
    """PASS needs evidence. It is never given when a stop happened, when Gemini selection did not
    succeed in every case, when an invariant failed, or (Tier 2) when no real context reached selection.
    """
    reasons: list[str] = []
    if not results or any(r["status"] in (ABORTED, BUDGET_EXHAUSTED, NOT_RUN) for r in results):
        return {"verdict": "INCONCLUSIVE", "reasons": ["run_stopped_or_incomplete"]}
    if any(not r["invariants_ok"] for r in results):
        reasons.append("invariant_violation")
    if any(r["contract_only_ok"] is False for r in results):
        reasons.append("contract_only_check_failed")
    for r in results:
        if r["status"] not in (GEMINI_VERIFIED, RETRIEVAL_VERIFIED):
            reasons.append(f"{r['case']}:no_successful_gemini_selection")
        if r["ai_risks"] < r["expects_min_ai_risks"]:
            reasons.append(f"{r['case']}:expected_ai_risk_missing")
    if tier == 1 and not reasons and not any(r["expects_min_ai_risks"] >= 1 for r in results):
        # Controls only: nothing here can show that Gemini picks a risk where one clearly exists.
        return {"verdict": "CONTROLS_ONLY", "reasons": ["no_acceptance_case_in_run"]}
    live = [r for r in results if r["retrieval_mode"] == "live"]
    for r in live:      # a retrieval claim needs a usable query AND a context that reached selection
        if r["status"] == RETRIEVAL_VERIFIED and (
                r.get("retrieval_verification", "VERIFIED") != "VERIFIED"
                or r.get("api_verification", {}).get("query_generation") in ("FAILED", "NOT_RUN")):
            reasons.append(f"{r['case']}:retrieval_claim_not_supported")
    if tier == 2 and not reasons:
        if not live:
            reasons.append("no_live_retrieval_case")
        elif all(r.get("retrieval_verification") == "NOT_RUN" for r in live):
            return {"verdict": "INCONCLUSIVE", "reasons": ["no_usable_queries_for_live_retrieval"]}
        elif not any(r["status"] == RETRIEVAL_VERIFIED for r in live):
            if all(r["contexts_retrieved"] == 0 for r in live):
                return {"verdict": "PARTIAL", "reasons": ["no_retrieval_context_in_any_live_case"]}
            reasons.append("retrieved_context_never_reached_selection")
    return {"verdict": "FAIL" if reasons else "PASS", "reasons": reasons}


def run_session(cases: list[dict], *, tier: int, pipeline: Pipeline, ledger: Ledger,
                out_dir: Path | None = None) -> dict:
    results: list[dict] = []
    invalid_streak = 0
    for case in cases:
        mode = "empty" if tier == 1 else case["tier2"]["retrieval"]
        if ledger.stop_reason is not None:
            results.append({"case": case["id"], "category": case["category"], "tier": tier,
                            "retrieval_mode": mode, "status": NOT_RUN, "stop": ledger.stop_reason})
            continue
        extraction = build_extraction(case)
        clauses = extract_contract_clauses(extraction)
        pipeline.reasoner.case_id = case["id"]
        pipeline.diagnostics.case_id = case["id"]
        ledger.context.update(tier=tier, case=case["id"])
        calls_before = len(pipeline.reasoner.calls)
        started = time.monotonic()
        try:
            report, traces = pipeline.service(case, mode).review_clauses_traced(
                clauses, contract_id=extraction.contract_id, ocr_run_id=extraction.ocr_run_id)
        except Exception as exc:        # a review must never crash: record the type and stop the run
            ledger.halt("abort", f"review_raised_{type(exc).__name__}")
            results.append({"case": case["id"], "category": case["category"], "tier": tier,
                            "retrieval_mode": mode, "status": ABORTED, "stop": ledger.stop_reason})
            continue
        calls = pipeline.reasoner.calls[calls_before:]
        for call in calls:
            invalid_streak = invalid_streak + 1 if call["error"] == "provider_invalid_response" else 0
            if invalid_streak >= 2:
                ledger.halt("abort", "provider_invalid_response_twice")
        stopped = (ledger.stop_kind, ledger.stop_reason) if ledger.stop_reason else None
        result = analyze_case(case, tier=tier, mode=mode, report=report, traces=traces,
                              clauses=clauses, calls=calls, stopped=stopped,
                              trace=pipeline.diagnostics.for_case(case["id"]))
        result["elapsed_seconds"] = round(time.monotonic() - started, 2)
        trace = pipeline.diagnostics.for_case(case["id"])
        result["latency_breakdown_ms"] = latency_breakdown(
            round((time.monotonic() - started) * 1000),
            [e for e in ledger.events if e["case"] == case["id"]], trace)
        results.append(result)
        if out_dir is not None:
            (out_dir / f"report_{case['id']}.json").write_text(
                report.model_dump_json(indent=2), encoding="utf-8")
    verdict = tier_verdict(tier, results)
    queue = [{"case": r["case"], "category": r["category"], "ai_risks": r["ai_risks"],
              "ai_risk_types": r["ai_risk_types"], "review": "PENDING_HUMAN_REVIEW",
              "note": "neutral/symmetric control: the number of risks Gemini selected, for a person to "
                      "judge over-flagging; correctness is NOT inferred from these unreviewed labels"}
             for r in results if r.get("category") in ("neutral", "symmetric") and "ai_risks" in r]
    ran = [r for r in results if "api_verification" in r]
    caveats = [{"case": r["case"], **caveat} for r in ran for caveat in r["caveats"]]
    return {
        "tier": tier, "cases": results, **verdict, "human_review_queue": queue,
        "verdict_scope": "API_SMOKE_TEST_ONLY",
        "ai_backend_readiness": "NOT_ASSESSED",
        "api_verification": {
            "query_generation": _combine([r["api_verification"]["query_generation"] for r in ran]),
            "risk_selection": _combine([r["api_verification"]["risk_selection"] for r in ran])},
        "screening_completeness": (
            "NOT_RUN" if not ran else "COMPLETE" if all(
                r["screening_completeness"] == "COMPLETE" for r in ran) else "INCOMPLETE"),
        "retrieval_verification": _combine([r["retrieval_verification"] for r in ran]),
        "caveats": caveats,
        "ledger": ledger.summary(),
        "telemetry": ledger.events, "phase3_claim": "NOT_CLAIMED",
        "human_expert_review": "PENDING", "g5b": "BLOCKED_DEFERRED",
        "note": "synthetic AI-authored cases; one run proves nothing about stability",
    }


# ---- preflight, live entry point -------------------------------------------------------------

def _present(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def rate_limit_note(requests: int) -> dict:
    """The runtime waits for quota; this runner aborts on a wait over MAX_SLEEP_SECONDS instead.
    A plan larger than one minute of quota therefore needs a higher configured limit or fewer cases."""
    try:
        limit = GeminiRuntime.from_env().default_limit
    except ValueError:
        return {"status": "INVALID_RUNTIME_ENVIRONMENT"}
    exceeds = requests > limit.requests_per_minute
    return {"configured_rpm": limit.requests_per_minute, "configured_tpm": limit.tokens_per_minute,
            "plan_requests_exceed_one_minute_of_rpm": exceeds,
            "note": ("the run would abort with quota_wait_exceeds_limit once the minute is used; set "
                     "GEMINI_RUNTIME_DEFAULT_RPM to the key's real quota or run fewer cases (--cases)"
                     if exceeds else "plan fits one minute of the configured quota (quota itself UNVERIFIED)")}


def resolve_models(tier: int) -> dict[str, str]:
    """The models a live run of this tier would use, read from the environment the same way the
    providers read it (names are not secrets). An unset role stays an empty string."""
    query = (os.getenv("GEMINI_LEGAL_QUERY_MODEL") or os.getenv("GEMINI_MODEL") or "").strip()
    reasoning = (os.getenv("GEMINI_LEGAL_REASONING_MODEL") or query).strip()
    embedding = (os.getenv("GEMINI_EMBEDDING_MODEL", GeminiEmbeddingSettings().model).strip()
                 if tier == 2 else GeminiEmbeddingSettings().model)
    return {"query": query, "reasoning": reasoning, "embedding": embedding}


def model_status(tier: int) -> dict:
    """READY only when every role is set and has a price; otherwise BLOCKED and no cost is given."""
    models = resolve_models(tier)
    unset = sorted(role for role, model in models.items() if not model)
    unpriced = sorted({model for model in models.values() if model and model not in PRICES})
    status = "BLOCKED_UNSET" if unset else "BLOCKED_UNPRICED" if unpriced else "READY"
    return {"status": status, "models": models, "unset_roles": unset, "unpriced_models": unpriced,
            "rule": "live run refuses any model without a price; no other model's rates are assumed"}


def preflight(tier: int, cases: list[dict], manifest_path: Path | None,
              ids: list[str] | None = None) -> dict:
    """Offline: shapes, plan and configuration presence. Never prints a value, never calls out."""
    chosen = select_cases(cases, tier, ids)
    status = model_status(tier)
    ready = status["status"] == "READY"
    models = status["models"] if ready else DEFAULT_MODELS     # requests and tokens do not depend on it
    caps, plan = caps_for(chosen, tier, None, models), plan_tier(chosen, tier, models)
    caps_out, plan_out = dict(caps.__dict__), dict(plan)
    if not ready:        # never present a cost as if it were verified for models that are not
        caps_out["max_cost_usd"], plan_out["cost_usd"] = None, None
    result: dict = {
        "mode": "offline_preflight", "tier": tier, "live_requests_made": 0,
        "cases": [case["id"] for case in chosen], "caps": caps_out,
        "plan": plan_out, "pricing_status": PRICING_STATUS,
        "cost_forecast": ("READY (forecast for the configured models; not an invoice cap)" if ready
                          else f"BLOCKED: {status['status']}; live run would be refused"),
        "models": status,
        "rate_limit": rate_limit_note(caps.max_requests),
        "per_run_ceilings": {"requests": CEILINGS[tier], "cost_usd_forecast": CEILING_COST_USD},
        "cumulative_across_runs": "NOT_ENFORCED: each run is capped on its own; the operator keeps the total",
        "billing": "forecast only; the provider invoice is not capped by this runner",
        "config_present": {name: _present(name) for name in (
            "GEMINI_API_KEY", "GEMINI_LEGAL_QUERY_MODEL", "GEMINI_LEGAL_REASONING_MODEL")},
    }
    if tier == 2:
        result["config_present"].update({
            "GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED": os.getenv(
                "GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", "").strip().lower() == "true",
            "SUPABASE_SERVICE_ROLE_KEY": _present("SUPABASE_SERVICE_ROLE_KEY"),
            "SUPABASE_URL_host_is_approved": urlparse(os.getenv("SUPABASE_URL", "")).hostname
            == EXPECTED_HOST,
        })
        result["namespace"] = _namespace_report(manifest_path)
        result["database"] = database_plan(chosen)
        result["readiness"] = tier2_readiness(result)
    return result


def _namespace_report(manifest_path: Path | None) -> dict:
    if manifest_path is None:
        return {"status": "BLOCKED", "reason": "manifest_not_provided"}
    try:
        namespace = verify_namespace(manifest_path)
        # The environment's embedding configuration, as a live run reads it (not the code defaults).
        verify_embedding_settings(namespace, GeminiEmbeddingSettings.from_env())
    except (OSError, ValueError, KeyError) as exc:
        return {"status": "BLOCKED", "reason": type(exc).__name__ + ":" + str(exc)[:60]}
    return {"status": "MANIFEST_VERIFIED_OFFLINE", "namespace_id": namespace.namespace_id,
            "embedding_configuration": "MATCHES_NAMESPACE (read from the environment)",
            "model": namespace.model_id, "dimensionality": namespace.output_dimensionality,
            "corpus_status": "DATABASE_CORPUS_UNVERIFIED"}   # a manifest says nothing about the database


def tier2_readiness(result: dict) -> dict:
    """Why a live Tier 2 attempt would be refused, from the offline checks only."""
    present = result["config_present"]
    blockers = []
    if result["models"]["status"] != "READY":
        blockers.append(f"models:{result['models']['status']}")
    blockers += [f"{name}:{'missing' if name != 'GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED' else 'not_true'}"
                 for name in ("GEMINI_API_KEY", "GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED",
                              "SUPABASE_SERVICE_ROLE_KEY") if not present[name]]
    if not present["SUPABASE_URL_host_is_approved"]:
        blockers.append("SUPABASE_URL:not_the_approved_development_host")
    if result["namespace"]["status"] != "MANIFEST_VERIFIED_OFFLINE":
        blockers.append(f"namespace:{result['namespace'].get('reason', result['namespace']['status'])}")
    return {"status": "BLOCKED" if blockers else "READY_FOR_READ_ONLY_LIVE_ATTEMPT",
            "blockers": blockers, "corpus_in_database": "DATABASE_CORPUS_UNVERIFIED",
            "note": "READY means the offline checks pass; it does not mean the corpus is in Supabase "
                    "or that retrieval will return a context."}


def _outside_repo(path: Path) -> bool:
    resolved = path.resolve()
    return resolved != REPO_ROOT and REPO_ROOT not in resolved.parents


def make_supabase_client(url: str, key: str):
    """The runner's own client: same project and key as the application, but a short timeout."""
    from supabase import ClientOptions, create_client
    from supabase_auth import SyncMemoryStorage

    return create_client(url, key, options=ClientOptions(
        postgrest_client_timeout=DB_TIMEOUT_SECONDS, storage=SyncMemoryStorage()))


def execute_live(tier: int, cases: list[dict], out_dir: Path, manifest_path: Path | None,
                 requested_cap: int | None, ids: list[str] | None = None,
                 capture_raw: bool = False) -> dict:
    if not _outside_repo(out_dir):
        raise ValueError("out_dir_must_be_outside_repository")
    chosen = select_cases(cases, tier, ids)
    query_settings = replace(GeminiLegalQuerySettings.from_env(), max_attempts=1)
    reasoning_settings = GeminiReasoningSettings.from_env()
    if not query_settings.api_key or not query_settings.model:
        raise ValueError("gemini_configuration_missing")
    namespace, embedding_settings = None, None
    if tier == 2:
        if manifest_path is None:
            raise ValueError("manifest_required_for_tier2")
        namespace = verify_namespace(manifest_path)
        embedding_settings = replace(GeminiEmbeddingSettings.from_env(), max_attempts=1)
        verify_embedding_settings(namespace, embedding_settings)
        embedding_settings.require_live_configuration()   # needs GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED
    models = resolve_models(tier)                          # the same resolution the preflight printed
    if (models["query"], models["reasoning"]) != (query_settings.model, reasoning_settings.model) or (
            tier == 2 and models["embedding"] != embedding_settings.model):
        raise ValueError("model_resolution_mismatch")
    require_priced(models)                                 # before any key is used or file created
    caps = caps_for(chosen, tier, requested_cap, models)
    if tier == 2:
        from app.core.config import get_supabase_settings
        settings = get_supabase_settings()
        if not settings.service_role_key or urlparse(settings.url).hostname != EXPECTED_HOST:
            raise ValueError("supabase_project_configuration_mismatch")
    run_dir = out_dir / f"phase3_tier{tier}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{uuid4().hex[:8]}"
    run_dir.mkdir(parents=True, exist_ok=False)
    ledger = Ledger(caps, path=run_dir / "ledger.jsonl", models=models)
    repository = None
    try:
        retrieval = None
        runtime = build_runtime(ledger)
        # Raw answers only on request, only for these synthetic cases, only outside the repository.
        diagnostics = Diagnostics(run_dir / "raw_synthetic" if capture_raw else None)
        namespace_select_ms = None
        if tier == 2:
            from app.repositories.legal_vectors import SupabaseLegalVectorRepository
            client = make_supabase_client(settings.url, settings.service_role_key)
            repository = ReadOnlyRepository(
                SupabaseLegalVectorRepository(client, max_attempts=1),
                max_calls=database_plan(chosen)["method_call_cap"],
                on_exceeded=lambda: ledger.halt("budget", "database_call_cap"),
                on_timing=diagnostics.record_db, on_result=diagnostics.record_branch)
            repository.preflight()                         # read-only RPC: storage version
            select_started = time.perf_counter()
            rows = client.table("legal_rag_namespaces").select("namespace_id,payload").eq(
                "namespace_id", namespace.namespace_id).execute().data
            namespace_select_ms = _elapsed_ms(select_started)
            expected = {"namespace_id": namespace.namespace_id, **namespace.model_dump(mode="json")}
            if not isinstance(rows, list) or len(rows) != 1 or rows[0].get("payload") != expected:
                raise ValueError("live_namespace_row_mismatch")
            embedding = GeminiEmbeddingProvider(embedding_settings, runtime=runtime,
                                                on_request=ledger.reserve)
            try:
                targets = resolve_targets(manifest_path, namespace.namespace_id)
            except (ValueError, KeyError, OSError):
                targets = {}                      # diagnostics never decide whether the run happens
            diagnostics.retrieval = RetrievalObserver(namespace.namespace_id, targets)
            retrieval = TimedRetrieval(HybridRetrievalService(namespace, embedding, repository),
                                       diagnostics)
        pipeline = build_pipeline(ledger, runtime, query_settings=query_settings,
                                  reasoning_settings=reasoning_settings, retrieval=retrieval,
                                  diagnostics=diagnostics)
        session = run_session(chosen, tier=tier, pipeline=pipeline, ledger=ledger, out_dir=run_dir)
        session["raw_capture"] = "ON_SYNTHETIC_ONLY" if capture_raw else "OFF"
        if repository is not None:
            session["database"] = {"repository_method_calls": dict(repository.calls),
                                   "namespace_row_selects": 1, "writes": 0,
                                   "timings_ms": database_timing_summary(
                                       diagnostics.db_timings, namespace_select_ms=namespace_select_ms),
                                   "plan": database_plan(chosen)}
    finally:
        ledger.close()
    (run_dir / "result.json").write_text(json.dumps(session, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    return {"artifact_directory": str(run_dir), "verdict": session["verdict"],
            "verdict_scope": session.get("verdict_scope"), "reasons": session["reasons"],
            "cases": {r["case"]: r["status"] for r in session["cases"]},
            "api_verification": session.get("api_verification"),
            "screening_completeness": session.get("screening_completeness"),
            "retrieval_verification": session.get("retrieval_verification"),
            "caveats": session.get("caveats"), "ledger": session["ledger"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", type=int, choices=(1, 2), required=True)
    parser.add_argument("--manifest", type=Path, help="owner-approved full-run-manifest.json (read-only)")
    parser.add_argument("--out-dir", type=Path, help="private artifact directory OUTSIDE the repository")
    parser.add_argument("--cases", nargs="+", help="run only these case ids (e.g. P3-C01)")
    parser.add_argument("--max-requests", type=int, help="lower the request cap (never above the ceiling)")
    parser.add_argument("--capture-raw-synthetic", action="store_true",
                        help="also keep the model's raw answers (synthetic inputs only, outside the repo)")
    parser.add_argument("--execute-live-authorized", action="store_true")
    args = parser.parse_args()
    if args.max_requests is not None and not 1 <= args.max_requests <= CEILINGS[args.tier]:
        raise SystemExit("invalid --max-requests")
    cases = load_cases()
    if not args.execute_live_authorized:
        print(json.dumps(preflight(args.tier, cases, args.manifest, args.cases),
                         ensure_ascii=False, indent=2))
        return
    if args.out_dir is None:
        raise SystemExit("--out-dir is required for a live run")
    logging.disable(logging.CRITICAL)          # no library may log request or response content
    print(json.dumps(execute_live(args.tier, cases, args.out_dir, args.manifest, args.max_requests,
                     args.cases, args.capture_raw_synthetic),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

