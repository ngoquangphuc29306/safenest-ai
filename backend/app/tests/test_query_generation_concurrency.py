"""Cloud-4H.1 P3: bounded (max 2) concurrent query generation. Offline: fake generator / fake Gemini SDK, no network.

What is proved here: the concurrent run builds the SAME report as the sequential one, makes the SAME requests (never more), keeps every
query with its own clause, respects the rate limiter, never exceeds 2 threads, and isolates a failing clause. The timing benchmark
uses a fake provider: it shows the overlap mechanism works, NOT what live latency will be.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.integrations.ai.gemini_legal_queries import (
    GeminiLegalQueryGenerator,
    GeminiLegalQuerySettings,
    QueryGenerationError,
)
from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit, SlidingWindowRateLimiter
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.services.mvp_contract_review import GUARANTEED_GENERATION_CLAUSES, MvpContractReviewService
from app.tests.ai.test_risk_selection_report import CONTRACT_ID, NoRetrieval, clause

OCR_RUN = UUID("00000000-0000-4000-8000-000000000042")
# No deposit anchor in the clause text: queries are generated but never bound to the source, so retrieval is never reached.
TEXTS = [f"Điều {n}. Bên B giữ gìn phòng sạch sẽ và báo cho Bên A khi có sự cố số {n}." for n in range(1, 13)]


def clauses(count=12):
    return [clause(TEXTS[n], clause_id=f"k{n:02d}") for n in range(count)]


class FakeGenerator:
    """Query Generator stand-in. Thread-safe call log; per-clause delay, scripted failure and scripted identity mismatch."""

    def __init__(self, *, delay=0.0, fail=None, mismatch=(), unexpected=None, delay_for=None):
        self.delay, self.fail, self.mismatch, self.unexpected = delay, fail or {}, set(mismatch), unexpected
        self.delay_for = delay_for or {}
        self.calls, self.active, self.peak = [], 0, 0
        self.lock = threading.Lock()

    def generate(self, clause_):
        with self.lock:
            self.calls.append(clause_.clause_id)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delay_for.get(clause_.clause_id, self.delay))
            if clause_.clause_id == self.unexpected:
                raise RuntimeError("unexpected provider crash")
            if clause_.clause_id in self.fail:
                raise QueryGenerationError(self.fail[clause_.clause_id])
            target = "other" if clause_.clause_id in self.mismatch else clause_.clause_id
            return LegalQueryGeneration(
                clause_id=target, status="ready", legal_issues=["deposit"],
                queries=[LegalQuery(text=f"hoàn trả tiền cọc của điều khoản {clause_.clause_id} câu hỏi {i}") for i in range(3)])
        finally:
            with self.lock:
                self.active -= 1


def review(generator, concurrency, count=12):
    service = MvpContractReviewService(generator, NoRetrieval(), reasoner=None, query_generation_concurrency=concurrency)
    report, _, _ = service.review_clauses_diagnosed(clauses(count), contract_id=CONTRACT_ID, ocr_run_id=OCR_RUN)
    return report


def dump(report):
    return [item.model_dump(mode="json") for item in report.items]


# ---- equivalence with the sequential flow -----------------------------------------------------------------------------------------

def test_the_concurrent_report_is_identical_and_makes_the_same_requests():
    sequential, concurrent = FakeGenerator(), FakeGenerator()
    assert dump(review(concurrent, 2)) == dump(review(sequential, 1))
    # 3 queries per clause and a budget of 30: clauses 11 and 12 find the budget spent in BOTH flows, so neither generates them.
    assert sorted(sequential.calls) == sorted(concurrent.calls) == [f"k{n:02d}" for n in range(GUARANTEED_GENERATION_CLAUSES)]
    assert len(concurrent.calls) == len(set(concurrent.calls))               # every clause is generated exactly once


def test_queries_never_mix_between_clauses_and_the_order_is_the_clause_order():
    report = review(FakeGenerator(delay=0.01), 2)
    assert [item.clause_id for item in report.items] == [f"k{n:02d}" for n in range(12)]
    for item in report.items[:GUARANTEED_GENERATION_CLAUSES]:
        assert item.query_attempts and all(item.clause_id in attempt.query_text for attempt in item.query_attempts)


def test_the_result_does_not_depend_on_which_generation_finishes_first():
    slow_first = FakeGenerator(delay_for={f"k{n:02d}": 0.12 - 0.01 * n for n in range(10)})     # earlier clauses finish LAST
    assert dump(review(slow_first, 2)) == dump(review(FakeGenerator(), 1))


def test_at_most_two_generations_run_at_once_and_two_do_overlap():
    concurrent = FakeGenerator(delay=0.05)
    review(concurrent, 2)
    assert concurrent.peak == 2
    sequential = FakeGenerator(delay=0.01)
    review(sequential, 1)
    assert sequential.peak == 1


@pytest.mark.parametrize("value", [0, 3, -1, True, 1.5, None])
def test_the_concurrency_limit_is_validated(value):
    with pytest.raises(ValueError):
        MvpContractReviewService(FakeGenerator(), NoRetrieval(), reasoner=None, query_generation_concurrency=value)


def test_budget_exhaustion_is_decided_in_clause_order_not_by_arrival_order():
    """Clauses 0-9 spend the 30 queries; clause 10 and 11 are never generated, so the later ones cannot steal budget by finishing first."""
    generator = FakeGenerator(delay_for={"k09": 0.0, "k00": 0.1})
    report = review(generator, 2)
    assert {"k10", "k11"}.isdisjoint(generator.calls)
    assert any("MVP_CONTRACT_QUERY_BUDGET_EXCEEDED" in item.review_flags for item in report.items[GUARANTEED_GENERATION_CLAUSES:])


# ---- failures ---------------------------------------------------------------------------------------------------------------------

def test_a_failing_clause_does_not_lose_the_others_and_matches_the_sequential_report():
    failing = {"k03": "provider_unavailable"}
    concurrent = review(FakeGenerator(fail=failing), 2)
    assert dump(concurrent) == dump(review(FakeGenerator(fail=failing), 1))
    by_id = {item.clause_id: item for item in concurrent.items}
    assert "QUERY_GENERATION_PROVIDER_UNAVAILABLE" in by_id["k03"].review_flags and not by_id["k03"].query_attempts
    assert all(by_id[f"k{n:02d}"].query_attempts for n in (0, 1, 2, 4, 5, 9))


def test_an_identity_mismatch_is_flagged_exactly_as_before():
    concurrent = review(FakeGenerator(mismatch=["k02"]), 2)
    assert dump(concurrent) == dump(review(FakeGenerator(mismatch=["k02"]), 1))
    assert "QUERY_CLAUSE_IDENTITY_MISMATCH" in {item.clause_id: item for item in concurrent.items}["k02"].review_flags


def test_an_unexpected_exception_still_stops_the_review_in_both_flows():
    for concurrency in (1, 2):
        with pytest.raises(RuntimeError, match="unexpected provider crash"):
            review(FakeGenerator(unexpected="k04"), concurrency)


def test_a_contract_with_fewer_than_two_generable_clauses_stays_sequential():
    generator = FakeGenerator()
    review(generator, 2, count=1)
    assert generator.peak == 1 and generator.calls == ["k00"]


# ---- the real generator over a fake SDK: request count, rate limiter, 504, retry -------------------------------------------------

class Http504(Exception):
    status_code = 504


class FakeModels:
    """Counts every SDK call; ``latency`` per call; the first generation of the clauses in ``flaky`` answers HTTP 504."""

    def __init__(self, *, latency=0.0, flaky=()):
        self.latency, self.flaky, self.lock = latency, set(flaky), threading.Lock()
        self.calls, self.failed_once = [], set()

    def count_tokens(self, **_kwargs):
        with self.lock:
            self.calls.append("count")
        time.sleep(self.latency)
        return SimpleNamespace(total_tokens=40)

    def generate_content(self, **kwargs):
        key = kwargs["contents"].rsplit("Clause: ", 1)[-1]
        with self.lock:
            self.calls.append("generate")
            first_try = key in self.flaky and key not in self.failed_once
            self.failed_once.add(key)
        time.sleep(self.latency * (2 if first_try else 1))
        if first_try:
            raise Http504("deadline exceeded")
        return SimpleNamespace(
            text='{"status":"ready","legal_issues":["deposit"],"queries":["khi nào tiền cọc được hoàn trả cho bên thuê"]}',
            usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=25))


def real_service(models, runtime, concurrency):
    generator = GeminiLegalQueryGenerator(GeminiLegalQuerySettings(api_key="test", model="fake-model"),
                                          client=SimpleNamespace(models=models), runtime=runtime)
    return MvpContractReviewService(generator, NoRetrieval(), reasoner=None, query_generation_concurrency=concurrency)


def fast_runtime(**kwargs):
    """Backoff sleeps are shortened; the limiter is wide open here (its behaviour has its own test below)."""
    kwargs.setdefault("default_limit", ModelRateLimit(requests_per_minute=10_000, tokens_per_minute=10**8))
    return GeminiRuntime(sleep=lambda seconds: time.sleep(min(seconds, 0.01)), random_value=lambda: 0.5, **kwargs)


def run_real(models, concurrency, count=8, runtime=None):
    service = real_service(models, runtime or fast_runtime(), concurrency)
    started = time.monotonic()
    report, _, _ = service.review_clauses_diagnosed(clauses(count), contract_id=CONTRACT_ID, ocr_run_id=OCR_RUN)
    return report, time.monotonic() - started


def test_the_real_generator_sends_the_same_requests_concurrently_or_not():
    one, two = FakeModels(), FakeModels()
    report_one, _ = run_real(one, 1)
    report_two, _ = run_real(two, 2)
    assert len(one.calls) == len(two.calls) == 16                              # 8 clauses x (count_tokens + generate)
    assert sorted(one.calls) == sorted(two.calls)
    assert dump(report_one) == dump(report_two)


def test_http_504_is_retried_per_clause_with_one_extra_request_each_and_nothing_else():
    flaky = [TEXTS[1], TEXTS[5]]
    one, two = FakeModels(flaky=flaky), FakeModels(flaky=flaky)
    report_one, _ = run_real(one, 1)
    report_two, _ = run_real(two, 2)
    assert len(one.calls) == len(two.calls) == 18                              # 16 + one retried generation for each of the two clauses
    assert dump(report_one) == dump(report_two)
    assert all(item.query_attempts for item in report_two.items)               # the retry succeeded: no clause lost its queries


def test_a_clause_whose_retries_are_exhausted_is_flagged_and_the_others_are_kept():
    class AlwaysDown(FakeModels):
        def generate_content(self, **kwargs):
            if TEXTS[2] in kwargs["contents"]:
                with self.lock:
                    self.calls.append("generate")
                raise Http504("deadline exceeded")
            return super().generate_content(**kwargs)

    models = AlwaysDown()
    report, _ = run_real(models, 2)
    by_id = {item.clause_id: item for item in report.items}
    assert "QUERY_GENERATION_PROVIDER_UNAVAILABLE" in by_id["k02"].review_flags
    assert all(by_id[f"k{n:02d}"].query_attempts for n in (0, 1, 3, 4, 5, 6, 7))
    assert len(models.calls) == 8 + 8 + 1                                       # 8 counts, 8 generations and the ONE retry of the failing clause


def limited_run(concurrency):
    """Virtual clock, inference RPM 4. Returns (SDK calls, inference admission times, countTokens admissions)."""
    lock, state, admitted, counted = threading.Lock(), {"now": 0.0}, [], []

    def clock():
        with lock:
            return state["now"]

    def sleep(seconds):
        with lock:
            state["now"] += seconds
        time.sleep(0.001)

    class Recording(SlidingWindowRateLimiter):
        log = admitted

        def acquire(self, tokens=0):
            super().acquire(tokens)
            with lock:
                self.log.append(state["now"])

    def limiter(key, limit):      # Cloud-4H.2: countTokens has its own bucket and does not use the inference RPM
        recording = Recording(limit, clock=clock, sleep=sleep)
        recording.log = counted if key.endswith(":count_tokens") else admitted
        return recording

    runtime = GeminiRuntime(default_limit=ModelRateLimit(requests_per_minute=4, tokens_per_minute=10**6), sleep=sleep, clock=clock,
                            random_value=lambda: 0.5, limiter_factory=limiter)
    models = FakeModels()
    run_real(models, concurrency, count=6, runtime=runtime)
    return models.calls, admitted, counted


@pytest.mark.parametrize("concurrency", [1, 2])
def test_the_rate_limiter_is_respected_when_two_generations_run_together(concurrency):
    """No 60 s window may ever hold more than 4 inference admissions, with one thread or two; the request count is the same."""
    calls, admitted, counted = limited_run(concurrency)
    assert len(calls) == 12 and (len(admitted), len(counted)) == (6, 6)
    assert max(sum(1 for later in admitted if 0 <= later - earlier < 60) for earlier in admitted) <= 4


def test_simulated_benchmark_requests_equal_and_time_lower_with_two_workers(capsys):
    """Fake provider, 0.15 s per call, two clauses answering HTTP 504 once. Shows the mechanism, not live latency."""
    flaky = [TEXTS[0], TEXTS[1]]
    results = {}
    for concurrency in (1, 2):
        models = FakeModels(latency=0.15, flaky=flaky)
        _, elapsed = run_real(models, concurrency)
        results[concurrency] = (len(models.calls), elapsed)
    with capsys.disabled():
        print(f"\n[fake-provider benchmark] sequential: {results[1][0]} requests, {results[1][1]:.2f}s | "
              f"2 workers: {results[2][0]} requests, {results[2][1]:.2f}s")
    assert results[1][0] == results[2][0] == 18
    assert results[2][1] < results[1][1] * 0.85


def test_telemetry_stays_exact_and_tagged_with_review_and_clause_under_concurrency(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from app.integrations.ai import telemetry

    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path / "t"))
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)
    models = FakeModels(flaky=[TEXTS[2]])
    runtime = fast_runtime(event_sink=lambda event: telemetry.record_request(event.__dict__))
    with telemetry.review_scope("r-parallel") as totals:
        run_real(models, 2, runtime=runtime)
    rows = [json.loads(line) for file in Path(tmp_path / "t").glob("*.jsonl") for line in file.read_text(encoding="utf-8").splitlines()]
    requests = [r for r in rows if r["event"] == "gemini_request"]
    assert len(requests) == len(models.calls) == 17 and totals["calls:all"] == 17        # no count lost to a race
    assert {r["review_id"] for r in rows} == {"r-parallel"}                             # the thread inherited the review scope
    generations = [r for r in requests if r["operation"] == "legal_query_generation"]
    assert sorted({r["clause_id"] for r in generations}) == [f"k{n:02d}" for n in range(8)]
    assert sum(r["outcome"] == "error" for r in generations) == 1 and totals["retries"] == 1
    assert {r["event"] for r in rows} >= {"clause_generate", "query_generation_parallel", "summary_operation"}


class FlakyTimeoutModels(FakeModels):
    """The first generation of each clause in ``flaky`` raises a provider timeout (TimeoutError) instead of HTTP 504."""

    def generate_content(self, **kwargs):
        key = kwargs["contents"].rsplit("Clause: ", 1)[-1]
        with self.lock:
            self.calls.append("generate")
            first_try = key in self.flaky and key not in self.failed_once
            self.failed_once.add(key)
        time.sleep(self.latency)
        if first_try:
            raise TimeoutError("provider timeout")
        return SimpleNamespace(
            text='{"status":"ready","legal_issues":["deposit"],"queries":["khi nào tiền cọc được hoàn trả cho bên thuê"]}',
            usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=25))


@pytest.mark.parametrize("name,factory,expected", [
    ("fast", lambda: FakeModels(latency=0.01), 16),
    ("slow", lambda: FakeModels(latency=0.12), 16),
    ("http-504 x2", lambda: FakeModels(latency=0.06, flaky=[TEXTS[0], TEXTS[3]]), 18),
    ("timeout x2", lambda: FlakyTimeoutModels(latency=0.06, flaky=[TEXTS[1], TEXTS[4]]), 18),
])
def test_scenarios_requests_are_equal_with_one_or_two_workers(name, factory, expected, capsys):
    """Fake provider only: the request count never depends on the worker count, and a transient failure costs exactly one retry."""
    outcome = {}
    for workers in (1, 2):
        models = factory()
        report, elapsed = run_real(models, workers)
        outcome[workers] = (len(models.calls), elapsed, [item.model_dump(mode="json") for item in report.items])
    with capsys.disabled():
        print(f"\n[fake {name:12s}] 1 worker: {outcome[1][0]} req {outcome[1][1]:.2f}s | 2 workers: {outcome[2][0]} req {outcome[2][1]:.2f}s")
    assert outcome[1][0] == outcome[2][0] == expected
    assert outcome[1][2] == outcome[2][2]
