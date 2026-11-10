"""Shared synchronous Gemini request controls and payload-free telemetry."""

from __future__ import annotations

import json
import logging
import math
import os
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Any, Protocol
from uuid import uuid4

from app.integrations.ai import telemetry

logger = logging.getLogger(__name__)
_request_correlation: ContextVar[tuple[str | None, str | None, str | None]] = ContextVar(
    "gemini_request_correlation", default=(None, None, None)
)


@contextmanager
def ai_request_context(*, run_id: str | None = None, item_id: str | None = None,
                       correlation_id: str | None = None):
    """Attach opaque ingestion identifiers to telemetry without logging payload text."""
    token = _request_correlation.set((run_id, item_id, correlation_id))
    try:
        yield
    finally:
        _request_correlation.reset(token)


@dataclass(frozen=True)
class ModelRateLimit:
    requests_per_minute: int = 15
    tokens_per_minute: int = 50_000

    def __post_init__(self) -> None:
        if self.requests_per_minute <= 0 or self.tokens_per_minute <= 0:
            raise ValueError("Gemini runtime RPM and TPM limits must be positive")


# Which Gemini endpoint a call uses. models.countTokens has its own (much higher) Google limit and does not consume the
# model's inference RPM/TPM/RPD, so it gets its own bucket. Everything else (generateContent, embedContent, OCR) shares the
# model's inference bucket. An unlabelled call defaults to the conservative inference bucket.
ENDPOINT_GENERATE = "generate_content"
ENDPOINT_EMBED = "embed_content"
ENDPOINT_COUNT_TOKENS = "count_tokens"
_ENDPOINTS = (ENDPOINT_GENERATE, ENDPOINT_EMBED, ENDPOINT_COUNT_TOKENS)
DEFAULT_COUNT_TOKENS_RPM = 60  # conservative internal cap per model (Google's own countTokens limit is far higher)
_UNMETERED_TPM = 10**9  # the count bucket never reserves tokens; this only satisfies ModelRateLimit validation


@dataclass(frozen=True)
class ModelPricing:
    input_usd_per_million_tokens: float | None = None
    output_usd_per_million_tokens: float | None = None

    def __post_init__(self) -> None:
        for value in (self.input_usd_per_million_tokens, self.output_usd_per_million_tokens):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("Gemini runtime pricing must be finite and non-negative")


@dataclass(frozen=True)
class RequestFailure:
    category: str
    retryable: bool
    retry_after_seconds: float | None = None
    http_status: int | None = None


class RequestReservationError(RuntimeError):
    """Signals that an upstream durable request reservation failed before an API call."""

    def __init__(self, original_error: Exception) -> None:
        self.original_error = original_error
        super().__init__("request_reservation_failed")


@dataclass(frozen=True)
class RequestEvent:
    model: str
    operation: str
    attempt: int
    latency_ms: int
    outcome: str
    error_category: str | None
    retry_after_seconds: float | None
    token_count: int | None
    input_token_count: int | None
    output_token_count: int | None
    token_status: str
    cost_estimate_usd: float | None
    run_id: str | None
    item_id: str | None
    input_item_count: int = 1
    http_status: int | None = None
    retryable: bool | None = None
    correlation_id: str | None = None
    # Where the time went: queued behind the RPM/TPM limiter, queued behind the concurrency cap, the provider call.
    limiter_wait_ms: int = 0
    semaphore_wait_ms: int = 0
    provider_ms: int = 0
    # Quota accounting: which endpoint, which bucket it was admitted through, and that bucket's configured limits.
    endpoint: str = ENDPOINT_GENERATE
    quota_bucket: str = "model"
    rpm_limit: int | None = None
    tpm_limit: int | None = None


class SlidingWindowRateLimiter:
    """Thread-safe, process-local per-model RPM/TPM limiter."""

    def __init__(
        self,
        limits: ModelRateLimit,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.limits = limits
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._events: deque[tuple[float, int]] = deque()

    def acquire(self, tokens: int = 0) -> None:
        if tokens < 0:
            raise ValueError("token reservation cannot be negative")
        if tokens > self.limits.tokens_per_minute:
            raise ValueError("single request token reservation exceeds configured TPM")
        while True:
            with self._lock:
                now = self._clock()
                while self._events and now - self._events[0][0] >= 60:
                    self._events.popleft()
                used_tokens = sum(item[1] for item in self._events)
                requests_full = len(self._events) >= self.limits.requests_per_minute
                tokens_full = used_tokens + tokens > self.limits.tokens_per_minute
                if not requests_full and not tokens_full:
                    self._events.append((now, tokens))
                    return
                window_delay = (
                    max(0.0, 60 - (now - self._events[0][0]))
                    if requests_full or tokens_full
                    else 0.0
                )
                delay = max(0.001, window_delay)
            self._sleep(delay)


class RateLimiter(Protocol):
    """Admission contract replaceable by a shared/distributed limiter."""

    def acquire(self, tokens: int = 0) -> None: ...


class GeminiRuntime:
    """Shared retry, rate-limit and telemetry policy for Gemini model calls."""

    def __init__(
        self,
        *,
        default_limit: ModelRateLimit | None = None,
        model_limits: Mapping[str, ModelRateLimit] | None = None,
        model_pricing: Mapping[str, ModelPricing] | None = None,
        limiter_factory: Callable[[str, ModelRateLimit], RateLimiter] | None = None,
        event_sink: Callable[[RequestEvent], None] | None = None,
        input_price_per_million: float | None = None,
        output_price_per_million: float | None = None,
        max_concurrency: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        random_value: Callable[[], float] = random.random,
        count_tokens_rpm: int = DEFAULT_COUNT_TOKENS_RPM,
    ) -> None:
        if count_tokens_rpm <= 0:
            raise ValueError("Gemini runtime countTokens RPM must be positive")
        self.count_tokens_limit = ModelRateLimit(count_tokens_rpm, _UNMETERED_TPM)
        self.default_limit = default_limit or ModelRateLimit()
        self.model_limits = dict(model_limits or {})
        self.model_pricing = dict(model_pricing or {})
        self._limiter_factory = limiter_factory
        self.event_sink = event_sink or _log_event
        self.input_price_per_million = input_price_per_million
        self.output_price_per_million = output_price_per_million
        if max_concurrency <= 0:
            raise ValueError("Gemini runtime concurrency must be positive")
        self.max_concurrency = max_concurrency
        self._sleep = sleep
        self._clock = clock
        self._random_value = random_value
        self._limiters: dict[str, RateLimiter] = {}
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._limiters_lock = threading.Lock()

    @classmethod
    def from_env(cls) -> GeminiRuntime:
        try:
            rpm = int(os.getenv("GEMINI_RUNTIME_DEFAULT_RPM", "15"))
            tpm = int(os.getenv("GEMINI_RUNTIME_DEFAULT_TPM", "50000"))
            limits_raw = os.getenv("GEMINI_RUNTIME_MODEL_LIMITS_JSON", "{}").strip() or "{}"
            configured = json.loads(limits_raw)
            if not isinstance(configured, dict) or any(
                not isinstance(model, str) or not model.strip() or not isinstance(values, dict)
                for model, values in configured.items()
            ):
                raise ValueError
            model_limits = {
                model: ModelRateLimit(
                    requests_per_minute=int(values["rpm"]),
                    tokens_per_minute=int(values["tpm"]),
                )
                for model, values in configured.items()
            }
            pricing_raw = os.getenv("GEMINI_RUNTIME_MODEL_PRICING_JSON", "{}").strip() or "{}"
            pricing_config = json.loads(pricing_raw)
            if not isinstance(pricing_config, dict) or any(
                not isinstance(model, str) or not model.strip() or not isinstance(values, dict)
                for model, values in pricing_config.items()
            ):
                raise ValueError
            model_pricing = {
                model: ModelPricing(
                    input_usd_per_million_tokens=(
                        float(values["input_usd_per_million_tokens"])
                        if values.get("input_usd_per_million_tokens") is not None else None
                    ),
                    output_usd_per_million_tokens=(
                        float(values["output_usd_per_million_tokens"])
                        if values.get("output_usd_per_million_tokens") is not None else None
                    ),
                )
                for model, values in pricing_config.items()
            }
            price_raw = os.getenv("GEMINI_RUNTIME_INPUT_USD_PER_MILLION_TOKENS")
            price = float(price_raw) if price_raw else None
            output_price_raw = os.getenv("GEMINI_RUNTIME_OUTPUT_USD_PER_MILLION_TOKENS")
            output_price = float(output_price_raw) if output_price_raw else None
            max_concurrency = int(os.getenv("GEMINI_RUNTIME_MAX_CONCURRENCY", "2"))
            count_rpm = int(os.getenv("GEMINI_RUNTIME_COUNT_TOKENS_RPM", str(DEFAULT_COUNT_TOKENS_RPM)))
            if count_rpm <= 0:
                raise ValueError
            if max_concurrency <= 0:
                raise ValueError
            if price is not None and (not math.isfinite(price) or price < 0):
                raise ValueError
            if output_price is not None and (not math.isfinite(output_price) or output_price < 0):
                raise ValueError
            return cls(
                default_limit=ModelRateLimit(rpm, tpm),
                model_limits=model_limits,
                model_pricing=model_pricing,
                input_price_per_million=price,
                output_price_per_million=output_price,
                max_concurrency=max_concurrency,
                count_tokens_rpm=count_rpm,
            )
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            raise ValueError("Gemini runtime environment limits or pricing are invalid") from None

    def request(
        self,
        call: Callable[[], Any],
        *,
        model: str,
        operation: str,
        max_attempts: int,
        initial_backoff_seconds: float,
        max_backoff_seconds: float,
        classify_error: Callable[[Exception], RequestFailure],
        token_reservation: int = 0,
        token_status: str = "UNAVAILABLE",
        before_attempt: Callable[[str], None] | None = None,
        attempt_observer: Callable[[int], None] | None = None,
        response_tokens: Callable[[Any], int | None] | None = None,
        response_output_tokens: Callable[[Any], int | None] | None = None,
        input_item_count: int = 1,
        endpoint: str = ENDPOINT_GENERATE,
    ) -> Any:
        if max_attempts <= 0 or input_item_count <= 0:
            raise ValueError("max_attempts and input_item_count must be positive")
        if endpoint not in _ENDPOINTS:
            raise ValueError("unknown Gemini endpoint")
        counting = endpoint == ENDPOINT_COUNT_TOKENS
        quota_bucket = ENDPOINT_COUNT_TOKENS if counting else "model"
        limit = self.count_tokens_limit if counting else self.limits_for(model)
        # countTokens consumes no inference TPM: its byte estimate stays in telemetry but is not reserved.
        reserved_tokens = 0 if counting else token_reservation
        limiter = self._limiter(model, counting)
        semaphore = self._semaphore(model)
        run_id, item_id, correlation_id = _request_correlation.get()
        correlation_id = correlation_id or uuid4().hex
        for attempt in range(1, max_attempts + 1):
            if attempt_observer is not None:
                attempt_observer(attempt)
            if before_attempt is not None:
                try:
                    before_attempt(operation)
                except Exception as exc:
                    raise RequestReservationError(exc) from None
            limiter_started = self._clock()
            limiter.acquire(reserved_tokens)
            started = self._clock()
            limiter_wait_ms = max(0, round((started - limiter_started) * 1000))
            call_started = started
            try:
                with semaphore:
                    call_started = self._clock()
                    response = call()
            except Exception as exc:
                failure = classify_error(exc)
                self._emit(RequestEvent(
                    model=model,
                    operation=operation,
                    attempt=attempt,
                    latency_ms=max(0, round((self._clock() - started) * 1000)),
                    outcome="error",
                    error_category=failure.category,
                    retry_after_seconds=failure.retry_after_seconds,
                    token_count=token_reservation or None,
                    input_token_count=token_reservation or None,
                    output_token_count=None,
                    token_status=token_status,
                    cost_estimate_usd=self._estimate_cost(
                        model, operation, token_reservation, None
                    ),
                    run_id=run_id,
                    item_id=item_id,
                    input_item_count=input_item_count,
                    http_status=failure.http_status,
                    retryable=failure.retryable,
                    correlation_id=correlation_id,
                    limiter_wait_ms=limiter_wait_ms,
                    semaphore_wait_ms=max(0, round((call_started - started) * 1000)),
                    provider_ms=max(0, round((self._clock() - call_started) * 1000)),
                    endpoint=endpoint, quota_bucket=quota_bucket,
                    rpm_limit=limit.requests_per_minute, tpm_limit=None if counting else limit.tokens_per_minute,
                ))
                if not failure.retryable or attempt == max_attempts:
                    raise
                delay = failure.retry_after_seconds
                if delay is None:
                    delay = min(max_backoff_seconds, initial_backoff_seconds * 2 ** (attempt - 1))
                    delay *= 0.5 + self._random_value()
                self._sleep(max(0, delay))
                continue

            measured_tokens = response_tokens(response) if response_tokens else None
            measured_output_tokens = (
                response_output_tokens(response) if response_output_tokens else None
            )
            event_input = measured_tokens if measured_tokens is not None else token_reservation or None
            event_output = measured_output_tokens
            event_tokens = (
                event_input + event_output if event_input is not None and event_output is not None
                else event_input or event_output
            )
            event_status = (
                "API_VERIFIED"
                if measured_tokens is not None or measured_output_tokens is not None
                else token_status
            )
            self._emit(RequestEvent(
                model=model,
                operation=operation,
                attempt=attempt,
                latency_ms=max(0, round((self._clock() - started) * 1000)),
                outcome="success",
                error_category=None,
                retry_after_seconds=None,
                token_count=event_tokens,
                input_token_count=event_input,
                output_token_count=event_output,
                token_status=event_status,
                cost_estimate_usd=self._estimate_cost(
                    model, operation, event_input, event_output
                ),
                run_id=run_id,
                item_id=item_id,
                input_item_count=input_item_count,
                correlation_id=correlation_id,
                limiter_wait_ms=limiter_wait_ms,
                semaphore_wait_ms=max(0, round((call_started - started) * 1000)),
                provider_ms=max(0, round((self._clock() - call_started) * 1000)),
                endpoint=endpoint, quota_bucket=quota_bucket,
                rpm_limit=limit.requests_per_minute, tpm_limit=None if counting else limit.tokens_per_minute,
            ))
            return response
        raise AssertionError("unreachable")

    def _limiter(self, model: str, counting: bool = False) -> RateLimiter:
        key = f"{model}:{ENDPOINT_COUNT_TOKENS}" if counting else model
        with self._limiters_lock:
            if key not in self._limiters:
                limit = self.count_tokens_limit if counting else self.limits_for(model)
                self._limiters[key] = (
                    self._limiter_factory(key, limit)
                    if self._limiter_factory
                    else SlidingWindowRateLimiter(limit, clock=self._clock, sleep=self._sleep)
                )
            return self._limiters[key]

    def limits_for(self, model: str) -> ModelRateLimit:
        """Return configured per-model limits for safe request planning."""
        return self.model_limits.get(model, self.default_limit)

    def _semaphore(self, model: str) -> threading.BoundedSemaphore:
        with self._limiters_lock:
            if model not in self._semaphores:
                self._semaphores[model] = threading.BoundedSemaphore(self.max_concurrency)
            return self._semaphores[model]

    def _estimate_cost(
        self, model: str, operation: str, input_tokens: int | None, output_tokens: int | None
    ) -> float | None:
        if operation == "count_tokens":
            return None
        pricing = self.model_pricing.get(model)
        input_rate = (
            pricing.input_usd_per_million_tokens if pricing else self.input_price_per_million
        )
        output_rate = (
            pricing.output_usd_per_million_tokens if pricing else self.output_price_per_million
        )
        if input_tokens and input_rate is None:
            return None
        if output_tokens and output_rate is None:
            return None
        input_cost = (input_tokens or 0) * (input_rate or 0)
        output_cost = (output_tokens or 0) * (output_rate or 0)
        if input_tokens is None and output_tokens is None:
            return None
        return (input_cost + output_cost) / 1_000_000

    def _emit(self, event: RequestEvent) -> None:
        try:
            self.event_sink(event)
        except Exception:
            # Telemetry must not change provider success/failure semantics.
            logger.exception("gemini_runtime_telemetry_sink_failed")


def _log_event(event: RequestEvent) -> None:
    payload = json.dumps(asdict(event), separators=(",", ":"), sort_keys=True)
    logger.info("gemini_request %s", payload, extra={"gemini_usage": asdict(event)})
    telemetry.record_request(asdict(event))


_default_runtime: GeminiRuntime | None = None
_default_runtime_lock = threading.Lock()


def get_gemini_runtime() -> GeminiRuntime:
    global _default_runtime
    with _default_runtime_lock:
        if _default_runtime is None:
            _default_runtime = GeminiRuntime.from_env()
        return _default_runtime
