from __future__ import annotations

import threading

import pytest

from app.integrations.ai.runtime import (
    GeminiRuntime,
    ModelPricing,
    ModelRateLimit,
    RequestFailure,
    SlidingWindowRateLimiter,
    ai_request_context,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


def classify(exc):
    return RequestFailure("rate_limited" if "429" in str(exc) else "timeout", True,
                          2.0 if "429" in str(exc) else None)


def test_sliding_window_enforces_per_model_rpm_and_tpm_without_race():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(
        ModelRateLimit(requests_per_minute=2, tokens_per_minute=10),
        clock=clock,
        sleep=clock.sleep,
    )
    limiter.acquire(6)
    limiter.acquire(4)
    limiter.acquire(1)
    assert clock.now == 60


def test_runtime_retries_429_with_retry_after_and_emits_safe_attempt_metrics():
    events = []
    delays = []
    results = iter([RuntimeError("429"), {"ok": True}])
    runtime = GeminiRuntime(
        event_sink=events.append,
        sleep=delays.append,
        random_value=lambda: 0,
        default_limit=ModelRateLimit(100, 1000),
    )
    with ai_request_context(run_id="run-safe-id", item_id="opaque-chunk-id"):
        result = runtime.request(
            lambda: _next(results),
            model="test-model",
            operation="embedding",
            max_attempts=2,
            initial_backoff_seconds=1,
            max_backoff_seconds=4,
            classify_error=classify,
            token_reservation=23,
            token_status="PREFLIGHT_VERIFIED",
        )

    assert result == {"ok": True}
    assert delays == [2.0]
    assert [event.outcome for event in events] == ["error", "success"]
    assert events[0].error_category == "rate_limited"
    assert events[1].token_count == 23
    assert events[1].token_status == "PREFLIGHT_VERIFIED"
    assert events[1].run_id == "run-safe-id"
    assert events[1].item_id == "opaque-chunk-id"
    assert not hasattr(events[1], "payload")


def test_runtime_retries_timeout_and_reports_api_verified_usage():
    events = []
    runtime = GeminiRuntime(
        event_sink=events.append,
        sleep=lambda _: None,
        default_limit=ModelRateLimit(100, 1000),
    )
    attempts = iter([TimeoutError("network timeout"), {"usage": 31}])
    response = runtime.request(
        lambda: _next(attempts),
        model="ocr-model",
        operation="ocr",
        max_attempts=2,
        initial_backoff_seconds=0,
        max_backoff_seconds=0,
        classify_error=classify,
        token_reservation=100,
        token_status="CONFIGURED_RESERVATION_ESTIMATE",
        response_tokens=lambda result: result.get("usage"),
    )
    assert response["usage"] == 31
    assert events[0].error_category == "timeout"
    assert events[1].token_count == 31
    assert events[1].token_status == "API_VERIFIED"
    assert events[1].cost_estimate_usd is None


def test_runtime_does_not_retry_permanent_errors_and_classifies_them():
    events = []
    runtime = GeminiRuntime(event_sink=events.append)
    with pytest.raises(ValueError, match="invalid request"):
        runtime.request(
            lambda: (_ for _ in ()).throw(ValueError("invalid request")),
            model="model",
            operation="count_tokens",
            max_attempts=3,
            initial_backoff_seconds=0,
            max_backoff_seconds=0,
            classify_error=lambda exc: RequestFailure("invalid_request", False),
        )
    assert len(events) == 1
    assert events[0].error_category == "invalid_request"


def test_distributed_limiter_can_replace_process_local_admission():
    reservations = []

    class ReplacementLimiter:
        def acquire(self, tokens=0):
            reservations.append(tokens)

    runtime = GeminiRuntime(
        limiter_factory=lambda model, limits: ReplacementLimiter(),
        event_sink=lambda _: None,
    )
    runtime.request(
        lambda: True,
        model="shared-model",
        operation="embedding",
        max_attempts=1,
        initial_backoff_seconds=0,
        max_backoff_seconds=0,
        classify_error=classify,
        token_reservation=19,
    )
    assert reservations == [19]


def test_cost_remains_an_estimate_and_accounts_for_input_and_output_separately():
    events = []
    runtime = GeminiRuntime(
        event_sink=events.append,
        model_pricing={
            "ocr-model": ModelPricing(
                input_usd_per_million_tokens=1.0,
                output_usd_per_million_tokens=2.0,
            )
        },
    )
    runtime.request(
        lambda: {"response": True},
        model="ocr-model",
        operation="ocr",
        max_attempts=1,
        initial_backoff_seconds=0,
        max_backoff_seconds=0,
        classify_error=classify,
        response_tokens=lambda _: 3,
        response_output_tokens=lambda _: 2,
    )
    assert events[0].input_token_count == 3
    assert events[0].output_token_count == 2
    assert events[0].token_count == 5
    assert events[0].cost_estimate_usd == pytest.approx(0.000007)


def test_concurrency_limit_is_shared_by_calls_for_same_model():
    active = 0
    maximum = 0
    lock = threading.Lock()
    barrier = threading.Barrier(6)
    runtime = GeminiRuntime(
        max_concurrency=2,
        default_limit=ModelRateLimit(100, 1000),
        sleep=lambda _: None,
    )

    def call():
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        threading.Event().wait(0.01)
        with lock:
            active -= 1
        return True

    def worker():
        barrier.wait()
        runtime.request(
            call,
            model="shared-model",
            operation="embedding",
            max_attempts=1,
            initial_backoff_seconds=0,
            max_backoff_seconds=0,
            classify_error=classify,
        )

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    assert all(not thread.is_alive() for thread in threads)
    assert maximum == 2


def test_env_model_limits_and_optional_estimated_pricing(monkeypatch):
    monkeypatch.setenv("GEMINI_RUNTIME_DEFAULT_RPM", "20")
    monkeypatch.setenv("GEMINI_RUNTIME_DEFAULT_TPM", "2000")
    monkeypatch.setenv("GEMINI_RUNTIME_MODEL_LIMITS_JSON", '{"gemini-embedding-2":{"rpm":7,"tpm":900}}')
    monkeypatch.setenv(
        "GEMINI_RUNTIME_MODEL_PRICING_JSON",
        '{"gemini-embedding-2":{"input_usd_per_million_tokens":0.15}}',
    )
    monkeypatch.setenv("GEMINI_RUNTIME_INPUT_USD_PER_MILLION_TOKENS", "0.2")
    monkeypatch.setenv("GEMINI_RUNTIME_OUTPUT_USD_PER_MILLION_TOKENS", "0.8")
    runtime = GeminiRuntime.from_env()
    assert runtime.default_limit == ModelRateLimit(20, 2000)
    assert runtime.model_limits["gemini-embedding-2"] == ModelRateLimit(7, 900)
    assert runtime.model_pricing["gemini-embedding-2"].input_usd_per_million_tokens == 0.15
    assert runtime._estimate_cost("gemini-embedding-2", "embedding", 500, None) == pytest.approx(0.000075)
    assert runtime.output_price_per_million == 0.8


def _next(values):
    result = next(values)
    if isinstance(result, Exception):
        raise result
    return result
