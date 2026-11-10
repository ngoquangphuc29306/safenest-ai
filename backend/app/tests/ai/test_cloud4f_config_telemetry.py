"""Cloud-4F: the AI child runs with the parent's approved tuning, and its telemetry is payload-free.

Offline only: fake clocks and fake providers, one real (non-AI) child interpreter to prove environment propagation.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.integrations.ai import telemetry
from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.child_config import (
    ChildConfigMismatch,
    effective_settings,
    verify_child_settings,
)
from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError
from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter
from app.integrations.ai.runtime import (
    GeminiRuntime,
    ModelRateLimit,
    RequestFailure,
    ai_request_context,
)
from app.tests.ai.test_risk_selection_report import choice, picked, review
from app.tests.ai.test_screening_budget import Scripted, limits, many
from app.workers.ai_child_entrypoint import FORWARDED_CONFIG_VARIABLES, child_environment

BACKEND = Path(__file__).resolve().parents[3]
SECRET = "TEST-ONLY-FAKE-SECRET-SENTINEL"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    for name in (*FORWARDED_CONFIG_VARIABLES, "GEMINI_API_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
        monkeypatch.delenv(name, raising=False)
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)


def _approved(monkeypatch, **extra):
    monkeypatch.setenv("SAFENEST_SCREENING_MAX_REQUESTS", "12")
    monkeypatch.setenv("GEMINI_RUNTIME_DEFAULT_RPM", "15")
    monkeypatch.setenv("GEMINI_RUNTIME_DEFAULT_TPM", "50000")
    monkeypatch.setenv("GEMINI_RUNTIME_MAX_CONCURRENCY", "2")
    for key, value in extra.items():
        monkeypatch.setenv(key, value)


# ---- Phase 1: configuration reaches the child -----------------------------------------------------------

def test_child_environment_forwards_tuning_but_never_credentials(monkeypatch, tmp_path):
    _approved(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", SECRET)
    env = child_environment(tmp_path)
    assert env["SAFENEST_SCREENING_MAX_REQUESTS"] == "12"
    assert env["GEMINI_RUNTIME_DEFAULT_RPM"] == "15"
    assert SECRET not in json.dumps(env)
    assert "GEMINI_API_KEY" not in env and "SUPABASE_SERVICE_ROLE_KEY" not in env


_PROBE = (
    "import json,sys;sys.path.insert(0,sys.argv[1]);"
    "from app.integrations.ai.child_config import effective_settings;"
    "print(json.dumps(effective_settings()))"
)


def _child_settings(env):
    out = subprocess.run([sys.executable, "-I", "-c", _PROBE, str(BACKEND)], env=env, capture_output=True,
                         text=True, timeout=120, cwd=str(BACKEND), check=True)
    return json.loads(out.stdout)


def test_a_real_child_interpreter_reads_the_same_settings_as_the_parent(monkeypatch, tmp_path):
    _approved(monkeypatch, GEMINI_RUNTIME_MODEL_LIMITS_JSON='{"m":{"rpm":7,"tpm":9000}}')
    parent = json.loads(json.dumps(effective_settings()))
    assert parent["screening.max_requests"] == 12
    assert _child_settings(child_environment(tmp_path)) == parent


def test_without_forwarding_the_child_falls_back_to_defaults(monkeypatch, tmp_path):
    """The Cloud-4E defect, reproduced: the same child, minus the forwarded names, silently uses 60."""
    _approved(monkeypatch)
    env = {k: v for k, v in child_environment(tmp_path).items() if k not in FORWARDED_CONFIG_VARIABLES}
    assert _child_settings(env)["screening.max_requests"] == 60


def test_mismatch_is_detected_and_names_only_the_setting(monkeypatch):
    _approved(monkeypatch)
    expected = effective_settings()
    monkeypatch.setenv("SAFENEST_SCREENING_MAX_REQUESTS", "60")
    with pytest.raises(ChildConfigMismatch) as raised:
        verify_child_settings(expected)
    assert str(raised.value) == "AI_CHILD_CONFIG_MISMATCH: screening.max_requests"
    monkeypatch.setenv("SAFENEST_SCREENING_MAX_REQUESTS", "12")
    verify_child_settings(expected)


@pytest.mark.parametrize("name,value", [
    ("SAFENEST_SCREENING_MAX_REQUESTS", "abc"), ("SAFENEST_SCREENING_MAX_REQUESTS", "0"),
    ("GEMINI_RUNTIME_DEFAULT_RPM", "0"), ("GEMINI_RUNTIME_MAX_CONCURRENCY", "-1"),
    ("GEMINI_RUNTIME_MODEL_LIMITS_JSON", "[1]"),
])
def test_invalid_tuning_fails_instead_of_using_defaults(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        effective_settings()


def test_adapter_stops_before_any_provider_work_when_settings_differ(monkeypatch, tmp_path):
    _approved(monkeypatch)
    expected = effective_settings()
    monkeypatch.setenv("SAFENEST_SCREENING_MAX_REQUESTS", "60")      # what a child with lost env would read
    touched = []

    def extractor_factory(*_a, **_k):
        touched.append("extractor")
        raise AssertionError("OCR must not start")

    adapter = RealLegalRagAIAdapter(extractor_factory=extractor_factory, service_factory=lambda: None,
                                    expected_settings=expected)
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"x", "image/png", 60, str(tmp_path), uuid4())
    with pytest.raises(ChildConfigMismatch):
        adapter.analyze(context)
    assert touched == []


# ---- Phase 2: telemetry is structured and payload-free ---------------------------------------------------

def _rows(directory):
    return [json.loads(line) for file in sorted(Path(directory).glob("ai-telemetry-*.jsonl"))
            for line in file.read_text(encoding="utf-8").splitlines()]


def test_telemetry_is_off_without_a_directory(tmp_path):
    telemetry.record("x", model="m")
    assert list(tmp_path.iterdir()) == []


def test_only_allowed_identifier_like_fields_are_written(monkeypatch, tmp_path):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    telemetry.record("gemini_request", model="gemini-3.5-flash-lite", prompt="Bên B đặt cọc 3.000.000 đồng",
                     authorization=f"Bearer {SECRET}", api_key=SECRET, error_category="Bên A: nội dung hợp đồng",
                     clause_id="k00", provider_ms=12)
    (row,) = _rows(tmp_path)
    assert set(row) == {"event", "ts", "review_id", "model", "error_category", "clause_id", "provider_ms"}
    assert row["error_category"] == "redacted"
    blob = json.dumps(row, ensure_ascii=False)
    assert SECRET not in blob and "đặt cọc" not in blob


def test_old_files_are_deleted_by_retention(monkeypatch, tmp_path):
    old = tmp_path / "ai-telemetry-1-1.jsonl"
    old.write_text("{}\n")
    stamp = time.time() - 10 * 86400
    os.utime(old, (stamp, stamp))
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    monkeypatch.setenv(telemetry.RETENTION_VARIABLE, "7")
    telemetry.record("x")
    assert not old.exists() and len(_rows(tmp_path)) == 1


def test_file_size_is_capped(monkeypatch, tmp_path):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    monkeypatch.setattr(telemetry, "MAX_FILE_BYTES", 300)
    for _ in range(50):
        telemetry.record("x", model="m")
    assert sum(f.stat().st_size for f in tmp_path.iterdir()) <= 300


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _classify(exc):
    return RequestFailure("timeout" if "slow" in str(exc) else "rate_limited", True)


def test_limiter_wait_is_separate_from_provider_time(monkeypatch, tmp_path):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    clock = Clock()
    runtime = GeminiRuntime(default_limit=ModelRateLimit(requests_per_minute=1, tokens_per_minute=1000),
                            sleep=clock.sleep, clock=clock)

    def call():
        clock.now += 3.0
        return {"ok": True}

    with telemetry.review_scope("r-1"), ai_request_context(item_id="k00"):
        for operation in ("count_tokens", "generation"):
            runtime.request(call, model="m", operation=operation, max_attempts=1, initial_backoff_seconds=0,
                            max_backoff_seconds=0, classify_error=_classify, token_reservation=10)
    first, second = [r for r in _rows(tmp_path) if r["event"] == "gemini_request"]
    assert (first["limiter_wait_ms"], first["provider_ms"]) == (0, 3000)
    assert (second["limiter_wait_ms"], second["provider_ms"]) == (57000, 3000)   # 60 s window minus the first call
    assert second["clause_id"] == "k00" and second["review_id"] == "r-1" and second["retry_count"] == 0


def test_summary_counts_calls_by_operation_retries_and_error_category(monkeypatch, tmp_path):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    clock = Clock()
    runtime = GeminiRuntime(default_limit=ModelRateLimit(requests_per_minute=100, tokens_per_minute=100000),
                            sleep=clock.sleep, clock=clock, random_value=lambda: 0.5)
    results = iter([RuntimeError("slow"), {"ok": True}])

    def flaky():
        value = next(results)
        if isinstance(value, Exception):
            raise value
        return value

    with telemetry.review_scope("r-2"):
        runtime.request(lambda: {"ok": True}, model="m", operation="count_tokens", max_attempts=1,
                        initial_backoff_seconds=0, max_backoff_seconds=0, classify_error=_classify)
        runtime.request(lambda: {"ok": True}, model="e", operation="embedding", max_attempts=1,
                        initial_backoff_seconds=0, max_backoff_seconds=0, classify_error=_classify)
        runtime.request(flaky, model="m", operation="generation", max_attempts=2, initial_backoff_seconds=1,
                        max_backoff_seconds=1, classify_error=_classify)
    rows = _rows(tmp_path)
    per_op = {r["operation"]: r["calls"] for r in rows if r["event"] == "summary_operation"}
    assert per_op == {"count_tokens": 1, "embedding": 1, "generation": 2}       # a retry is a second API call
    (summary,) = [r for r in rows if r["event"] == "summary"]
    assert (summary["calls"], summary["retries"]) == (4, 1)
    errors = [r for r in rows if r["event"] == "summary_error"]
    assert [(e["error_category"], e["calls"]) for e in errors] == [("timeout", 1)]
    failed = [r for r in rows if r["event"] == "gemini_request" and r["outcome"] == "error"]
    assert failed[0]["error_category"] == "timeout" and failed[0]["attempt"] == 1


# ---- Phase 3/4: screening budget, guardrails, ledger -----------------------------------------------------

@pytest.mark.parametrize("budget,screened", [(12, 6), (24, 8), (36, 8), (60, 8)])
def test_budget_for_eight_clauses(budget, screened):
    """Two requests per clause (count + generate), no references: 12 reaches 6 clauses, 16 requests cover all 8."""
    reasoner = Scripted(request_count=2)
    report = review(many(8), None, reasoner, screening_limits=limits(max_requests=budget))
    complete = [i for i in report.items if i.screening_status == "complete"]
    left = [i for i in report.items if i.screening_status == "incomplete"]
    assert len(reasoner.calls) == len(complete) == screened
    assert all(i.screening_incomplete_reasons == ["budget_exhausted"] for i in left)
    assert report.screening_status == ("complete" if screened == 8 else "incomplete")
    assert report.screening_coverage.requests_used == 2 * screened <= budget
    assert report.screening_coverage.incomplete_clauses == 8 - screened


def _scripted_outcomes():
    return Scripted(outcomes={
        "k00": picked(choice("một câu không có trong hợp đồng", "deposit_terms", "deposit")),   # rejected
        "k01": GeminiReasoningError("provider_timeout", request_count=1),                    # provider error
    })


def test_telemetry_does_not_change_the_report_and_records_each_clause(monkeypatch, tmp_path):
    clauses = many(3)
    baseline = review(clauses, {"k00": ["deposit"]}, _scripted_outcomes())
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path))
    with telemetry.review_scope("r-3"):
        observed = review(clauses, {"k00": ["deposit"]}, _scripted_outcomes())
    assert observed.model_dump(exclude={"ocr_run_id"}) == baseline.model_dump(exclude={"ocr_run_id"})
    outcomes = {r["clause_id"]: r for r in _rows(tmp_path) if r["event"] == "clause_outcome"}
    assert outcomes["k00"]["reasons"] == ["items_rejected"] and outcomes["k00"]["rejected_items"] == 1
    assert outcomes["k01"]["reasons"] == ["provider_error"] and outcomes["k01"]["error_code"] == "provider_timeout"
    assert outcomes["k02"]["screening_status"] == "complete" and outcomes["k02"]["reasons"] == []
    assert {r["clause_id"] for r in _rows(tmp_path) if r["event"] == "clause_screen"} == {"k00", "k01", "k02"}
    by_id = {i.clause_id: i for i in observed.items}
    assert by_id["k00"].potential_risks == []                # the rejected AI item stays rejected
    assert by_id["k01"].screening_status == "incomplete"      # a provider error is never reported as complete
