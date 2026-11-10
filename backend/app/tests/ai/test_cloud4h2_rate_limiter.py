"""Cloud-4H.2: models.countTokens is admitted through its own bucket, not the model's inference RPM/TPM (offline).

Fake provider and a virtual clock: nothing here calls Gemini, and the waits below are limiter arithmetic, not Cloud latency.
"""

from __future__ import annotations

import threading

import pytest

from app.integrations.ai.child_config import (
    ChildConfigMismatch,
    effective_settings,
    verify_child_settings,
)
from app.integrations.ai.runtime import (
    DEFAULT_COUNT_TOKENS_RPM,
    GeminiRuntime,
    ModelRateLimit,
    RequestFailure,
    SlidingWindowRateLimiter,
)
from app.workers.ai_child_entrypoint import FORWARDED_CONFIG_VARIABLES

LITE_31, LITE_35, EMBEDDING = "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-embedding-2"
CONFIRMED = {LITE_31: ModelRateLimit(15, 50_000), LITE_35: ModelRateLimit(15, 50_000), EMBEDDING: ModelRateLimit(100, 30_000)}


class Clock:
    def __init__(self):
        self.now = 0.0
        self._lock = threading.Lock()

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        with self._lock:
            self.now += seconds


class Harness:
    """A runtime whose limiters are observable: ``admitted[key]`` is the virtual time of every admission of that bucket."""

    def __init__(self, **kwargs):
        self.clock, self.events, self.admitted = Clock(), [], {}
        self.runtime = GeminiRuntime(model_limits=CONFIRMED, limiter_factory=self._limiter, event_sink=self.events.append,
                                     sleep=self.clock.sleep, clock=self.clock, random_value=lambda: 0.5, **kwargs)

    def _limiter(self, key, limit):
        inner, log, clock = SlidingWindowRateLimiter(limit, clock=self.clock, sleep=self.clock.sleep), [], self.clock
        self.admitted[key] = log

        class Recording:
            def acquire(self, tokens=0):
                inner.acquire(tokens)
                log.append((clock.now, tokens))

        return Recording()

    def call(self, model, endpoint=None, *, tokens=100, fn=lambda: True, attempts=1, operation="op"):
        extra = {} if endpoint is None else {"endpoint": endpoint}
        return self.runtime.request(fn, model=model, operation=operation, max_attempts=attempts, initial_backoff_seconds=1,
                                    max_backoff_seconds=4, classify_error=_classify, token_reservation=tokens, **extra)

    def count(self, key):
        return len(self.admitted.get(key, []))


def _classify(exc):
    text = str(exc)
    if "429" in text:
        return RequestFailure("rate_limited", True, 2.0, 429)
    if "504" in text:
        return RequestFailure("timeout", True, None, 504)
    return RequestFailure("invalid", False, None, 400)


def _max_in_any_minute(times):
    return max((sum(1 for other in times if 0 <= other - start < 60) for start in times), default=0)


def test_count_tokens_does_not_consume_the_inference_bucket():
    h = Harness()
    for _ in range(8):
        h.call(LITE_31, "count_tokens", tokens=1_500)
        h.call(LITE_31, "generate_content", tokens=2_524)
    assert (h.count(LITE_31), h.count(f"{LITE_31}:count_tokens")) == (8, 8)
    assert h.clock.now == 0                                               # 16 requests, no wait: only 8 count against 15 RPM
    assert {tokens for _, tokens in h.admitted[f"{LITE_31}:count_tokens"]} == {0}     # no inference TPM reserved
    assert sum(tokens for _, tokens in h.admitted[LITE_31]) == 8 * 2_524               # generation still reserves its input+output


def test_sixteen_generations_never_exceed_fifteen_per_minute():
    h = Harness()
    for _ in range(16):
        h.call(LITE_31, "generate_content")
    times = [at for at, _ in h.admitted[LITE_31]]
    assert _max_in_any_minute(times) == 15 and times[-1] == 60


def test_models_have_independent_buckets():
    h = Harness()
    for _ in range(15):
        h.call(LITE_31)
        h.call(LITE_35)
    assert h.clock.now == 0 and (h.count(LITE_31), h.count(LITE_35)) == (15, 15)
    h.call(LITE_35)
    assert h.clock.now == 60 and h.count(LITE_31) == 15                  # only the model that is full waits


def test_embedding_uses_its_own_model_limits_and_never_the_count_rule():
    h = Harness()
    for _ in range(15):
        h.call(LITE_31)                                                   # Flash Lite is full; embedding is unaffected
    for _ in range(6):
        h.call(EMBEDDING, "count_tokens", tokens=40)
        h.call(EMBEDDING, "embed_content", tokens=40)
    assert h.clock.now == 0 and (h.count(EMBEDDING), h.count(f"{EMBEDDING}:count_tokens")) == (6, 6)
    embed_events = [e for e in h.events if e.endpoint == "embed_content"]
    assert {(e.quota_bucket, e.rpm_limit, e.tpm_limit) for e in embed_events} == {("model", 100, 30_000)}
    h.call(EMBEDDING, "embed_content", tokens=29_000)                     # 240 + 29_000 fits
    h.call(EMBEDDING, "embed_content", tokens=29_000)                     # would pass 30_000 TPM: waits for the window
    assert h.clock.now == 60
    with pytest.raises(ValueError):
        h.call(EMBEDDING, "embed_content", tokens=30_001)                 # a single request above TPM is refused, not sent


def test_embedding_rpm_is_enforced():
    h = Harness()
    for _ in range(101):
        h.call(EMBEDDING, "embed_content", tokens=1)
    assert _max_in_any_minute([at for at, _ in h.admitted[EMBEDDING]]) == 100


@pytest.mark.parametrize("error,delay", [("429", 2.0), ("504", 1.0)])
def test_a_retry_takes_a_new_inference_slot_and_stops_at_max_attempts(error, delay):
    h, calls = Harness(), []

    def failing():
        calls.append(1)
        raise RuntimeError(error)

    with pytest.raises(RuntimeError):
        h.call(LITE_31, fn=failing, attempts=2)
    assert len(calls) == 2 and h.count(LITE_31) == 2                      # every attempt is a provider request and is counted
    assert h.clock.now == delay                                           # one backoff, none after the last attempt
    assert [(e.attempt, e.http_status, e.endpoint, e.quota_bucket) for e in h.events] == [
        (1, int(error), "generate_content", "model"), (2, int(error), "generate_content", "model")]


def test_retries_cannot_push_a_full_window_over_the_limit():
    h, outcomes = Harness(), iter([RuntimeError("429"), True])

    def flaky():
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    for _ in range(14):
        h.call(LITE_31)
    assert h.call(LITE_31, fn=flaky, attempts=2) is True                  # attempt 1 is the 15th; the retry must wait
    times = [at for at, _ in h.admitted[LITE_31]]
    assert len(times) == 16 and _max_in_any_minute(times) == 15 and times[-1] == 60


def test_a_count_tokens_retry_stays_in_the_count_bucket():
    h, outcomes = Harness(), iter([RuntimeError("504"), True])

    def flaky():
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    h.call(LITE_31, "count_tokens", fn=flaky, attempts=2)
    assert (h.count(f"{LITE_31}:count_tokens"), h.count(LITE_31)) == (2, 0)


def test_the_count_bucket_is_still_limited_and_configurable():
    h = Harness(count_tokens_rpm=3)
    for _ in range(4):
        h.call(LITE_31, "count_tokens")
    assert h.clock.now == 60 and h.count(LITE_31) == 0
    assert [e.rpm_limit for e in h.events] == [3, 3, 3, 3] and {e.tpm_limit for e in h.events} == {None}
    assert GeminiRuntime().count_tokens_limit.requests_per_minute == DEFAULT_COUNT_TOKENS_RPM == 60
    with pytest.raises(ValueError):
        GeminiRuntime(count_tokens_rpm=0)


def test_an_unlabelled_call_keeps_the_conservative_inference_bucket_and_an_unknown_label_is_refused():
    h = Harness()
    h.call(LITE_31, operation="something_count_tokens")                   # the operation NAME never exempts a call
    assert (h.count(LITE_31), h.count(f"{LITE_31}:count_tokens")) == (1, 0)
    with pytest.raises(ValueError):
        h.call(LITE_31, "tokens_count")
    assert h.count(LITE_31) == 1


def test_generation_still_checks_input_tpm():
    h = Harness()
    h.call(LITE_31, "count_tokens", tokens=10**7)                         # an estimate: never reserved, never refused
    h.call(LITE_31, "generate_content", tokens=30_000)
    h.call(LITE_31, "generate_content", tokens=30_000)                    # 60_000 > 50_000 TPM: waits
    assert h.clock.now == 60
    with pytest.raises(ValueError):
        h.call(LITE_31, "generate_content", tokens=50_001)


def test_two_threads_never_admit_more_than_the_limit():
    h = Harness()

    def worker():
        for _ in range(10):
            h.call(LITE_31, "count_tokens")
            h.call(LITE_31, "generate_content")

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads)
    assert (h.count(LITE_31), h.count(f"{LITE_31}:count_tokens")) == (20, 20)          # same number of requests
    assert _max_in_any_minute([at for at, _ in h.admitted[LITE_31]]) <= 15


def test_the_count_limit_is_part_of_the_parent_child_contract(monkeypatch):
    for name in FORWARDED_CONFIG_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    assert "GEMINI_RUNTIME_COUNT_TOKENS_RPM" in FORWARDED_CONFIG_VARIABLES
    monkeypatch.setenv("GEMINI_RUNTIME_COUNT_TOKENS_RPM", "30")
    expected = effective_settings()
    assert expected["runtime.count_tokens_rpm"] == 30
    monkeypatch.setenv("GEMINI_RUNTIME_COUNT_TOKENS_RPM", "600")
    with pytest.raises(ChildConfigMismatch) as raised:
        verify_child_settings(expected)                                   # fail closed, names only the setting
    assert str(raised.value) == "AI_CHILD_CONFIG_MISMATCH: runtime.count_tokens_rpm"
    monkeypatch.setenv("GEMINI_RUNTIME_COUNT_TOKENS_RPM", "0")
    with pytest.raises(ValueError):
        effective_settings()


# ---- Phase 7: the Cloud-4H.1 workload, before (every call in the model bucket) and after -----------------------------
def _replay(labelled: bool):
    h = Harness()
    label = (lambda endpoint: endpoint) if labelled else (lambda endpoint: None)   # None = the pre-4H.2 behaviour
    for _ in range(2):
        h.call(LITE_31, label("generate_content"), tokens=4_000)                    # OCR
    for model in (LITE_31, LITE_35):                                               # query generation, then screening
        for _ in range(8):
            h.call(model, label("count_tokens"), tokens=1_500)
            h.call(model, label("generate_content"), tokens=2_524)
    for _ in range(6):
        h.call(EMBEDDING, label("count_tokens"), tokens=40)
        h.call(EMBEDDING, label("embed_content"), tokens=40)
    return h


def test_replaying_the_cloud_4h1_workload():
    before, after = _replay(False), _replay(True)
    assert len(before.events) == len(after.events) == 46                  # the same 46 requests
    assert (before.count(LITE_31), before.count(LITE_35), before.count(EMBEDDING)) == (18, 16, 12)
    assert (after.count(LITE_31), after.count(LITE_35), after.count(EMBEDDING)) == (10, 8, 6)
    assert sum(after.count(f"{m}:count_tokens") for m in (LITE_31, LITE_35, EMBEDDING)) == 22
    assert (before.clock.now, after.clock.now) == (120, 0)                # virtual limiter wait, not Cloud latency
    for h in (before, after):
        assert all(_max_in_any_minute([at for at, _ in h.admitted[m]]) <= 15 for m in (LITE_31, LITE_35))
