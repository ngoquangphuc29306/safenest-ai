"""Payload-free, time-limited local telemetry for the AI pipeline (JSON Lines).

Off unless ``SAFENEST_AI_TELEMETRY_DIR`` is set. One file per process, size-capped; files older than
``SAFENEST_AI_TELEMETRY_RETENTION_DAYS`` (default 7) are deleted the first time a process writes.
Only fields in ``_ALLOWED`` are written and strings must look like identifiers, so prompts, contract text,
provider responses, credentials and personal data cannot reach the file even by mistake.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

DIR_VARIABLE = "SAFENEST_AI_TELEMETRY_DIR"
RETENTION_VARIABLE = "SAFENEST_AI_TELEMETRY_RETENTION_DAYS"
DEFAULT_RETENTION_DAYS = 7
MAX_FILE_BYTES = 5_000_000
_PREFIX = "ai-telemetry-"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:\-]{1,80}$")
_ALLOWED = frozenset({
    "event", "ts", "review_id", "clause_id", "model", "operation", "attempt", "retry_count", "outcome",
    "error_category", "http_status", "retryable", "limiter_wait_ms", "semaphore_wait_ms", "provider_ms",
    "latency_ms", "input_tokens", "output_tokens", "token_status", "elapsed_ms", "retrieve_ms", "expand_ms",
    "depth", "candidates", "expanded", "requests", "reasoning_status", "screening_status", "reasons",
    "windows_total", "windows_completed", "rejected_items", "error_code", "calls", "wait_ms", "clauses",
    "retries", "queries", "retrieved", "rows", "screening_max_requests", "rpm", "tpm", "max_concurrency", "match", "differs",
    "endpoint", "quota_bucket", "rpm_limit", "tpm_limit",
})
_review: ContextVar[str | None] = ContextVar("ai_telemetry_review", default=None)
_totals: ContextVar[Counter | None] = ContextVar("ai_telemetry_totals", default=None)
_lock = threading.Lock()
_totals_lock = threading.Lock()
_state: dict = {"path": None, "bytes": 0, "pruned": False, "dir": None}


def _clean(value):
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return value if _IDENTIFIER.match(value) else "redacted"
    if isinstance(value, (list, tuple)):
        return [item for item in (_clean(v) for v in value) if isinstance(item, (str, int, float, bool))][:16]
    return "redacted"


def sanitize(fields: dict) -> dict:
    return {key: _clean(value) for key, value in fields.items() if key in _ALLOWED}


def _retention_days() -> float:
    try:
        return max(0.0, float(os.environ.get(RETENTION_VARIABLE, DEFAULT_RETENTION_DAYS)))
    except ValueError:
        return float(DEFAULT_RETENTION_DAYS)


def _open_path(directory: str) -> Path | None:
    if _state["dir"] != directory:
        _state.update(path=None, bytes=0, pruned=False, dir=directory)
    base = Path(directory)
    if not _state["pruned"]:
        _state["pruned"] = True
        cutoff = time.time() - _retention_days() * 86400
        for old in base.glob(_PREFIX + "*.jsonl"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
    if _state["path"] is None:
        _state["path"] = base / f"{_PREFIX}{os.getpid()}-{int(time.time())}.jsonl"
    return _state["path"]


def record(event: str, **fields) -> None:
    """Write one event. Never raises: telemetry must not change a review's outcome."""
    directory = os.environ.get(DIR_VARIABLE, "").strip()
    if not directory:
        return
    try:
        row = sanitize({"event": event, "ts": round(time.time(), 3), "review_id": _review.get(), **fields})
        line = json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
        with _lock:
            if _state["bytes"] + len(line) > MAX_FILE_BYTES:
                return
            Path(directory).mkdir(parents=True, exist_ok=True)
            path = _open_path(directory)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
            _state["bytes"] += len(line)
    except Exception:  # noqa: BLE001
        return


def record_request(event: dict) -> None:
    """A ``RequestEvent`` as a dict: adds the per-review totals and writes the sanitized request row."""
    totals = _totals.get()
    if totals is not None:
        with _totals_lock:      # two query-generation threads may report at once (Cloud-4H.1)
            totals[f"calls:{event.get('operation')}"] += 1
            totals["calls:all"] += 1
            totals["wait_ms"] += int(event.get("limiter_wait_ms") or 0) + int(event.get("semaphore_wait_ms") or 0)
            totals["retries"] += max(0, int(event.get("attempt") or 1) - 1)
            if event.get("outcome") != "success":
                totals[f"errors:{event.get('error_category')}"] += 1
    record(
        "gemini_request", model=event.get("model"), operation=event.get("operation"),
        attempt=event.get("attempt"), retry_count=max(0, int(event.get("attempt") or 1) - 1),
        outcome=event.get("outcome"), error_category=event.get("error_category"),
        http_status=event.get("http_status"), retryable=event.get("retryable"),
        limiter_wait_ms=event.get("limiter_wait_ms"), semaphore_wait_ms=event.get("semaphore_wait_ms"),
        provider_ms=event.get("provider_ms"), latency_ms=event.get("latency_ms"),
        input_tokens=event.get("input_token_count"), output_tokens=event.get("output_token_count"),
        token_status=event.get("token_status"), clause_id=event.get("item_id"),
        endpoint=event.get("endpoint"), quota_bucket=event.get("quota_bucket"),
        rpm_limit=event.get("rpm_limit"), tpm_limit=event.get("tpm_limit"),
    )


@contextmanager
def review_tag(review_id: str):
    """Tag events with a review id without opening a summary (parent-side reads that happen inside one review)."""
    token = _review.set(review_id)
    try:
        yield
    finally:
        _review.reset(token)


@contextmanager
def review_scope(review_id: str):
    """Tag every event in this block with the review id and write a per-review summary on exit."""
    totals: Counter = Counter()
    review_token, totals_token = _review.set(review_id), _totals.set(totals)
    started = time.monotonic()
    try:
        yield totals
    finally:
        for key, count in sorted(totals.items()):
            if key.startswith("calls:") and key != "calls:all":
                record("summary_operation", operation=key[6:], calls=count)
            elif key.startswith("errors:"):
                record("summary_error", error_category=key[7:], calls=count)
        record("summary", elapsed_ms=round((time.monotonic() - started) * 1000), calls=totals["calls:all"],
               wait_ms=totals["wait_ms"], retries=totals["retries"])
        _review.reset(review_token)
        _totals.reset(totals_token)
