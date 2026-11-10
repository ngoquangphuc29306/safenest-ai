"""Cloud-4H.3a: a transient OCR provider error is retried once, classified with its HTTP status, and never leaks (offline).

Real google-genai exception classes, a fake transport and a virtual clock. Nothing here calls Gemini.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors as genai_errors

from app.core.config import GeminiOcrSettings
from app.integrations.ai import telemetry
from app.integrations.ai.gemini_ocr import (
    MAX_RETRY_AFTER_SECONDS,
    GeminiVisionOcrProvider,
    OcrProviderError,
)
from app.integrations.ai.runtime import GeminiRuntime, ModelRateLimit, SlidingWindowRateLimiter

SECRET_KEY = "TEST-ONLY-FAKE-KEY-SENTINEL"
PRIVATE = "PRIVATE-PROVIDER-MESSAGE-SENTINEL"
PAGE = b"PRIVATE-PAGE-BYTES-SENTINEL"
OK = SimpleNamespace(text='{"blocks":[{"text":"Noi dung", "uncertainty_spans":[]}]}')


def api_error(code, headers=None):
    cls = genai_errors.ServerError if code >= 500 else genai_errors.ClientError
    response = SimpleNamespace(status_code=code, headers=headers or {})
    return cls(code, {"error": {"code": code, "message": PRIVATE, "status": "X"}}, response)


class Harness:
    def __init__(self, tmp_path: Path, outcomes, *, max_attempts=2, rpm=15):
        self.now, self.sleeps, self.events, self.admitted, self.calls = 0.0, [], [], [], 0
        runtime = GeminiRuntime(default_limit=ModelRateLimit(rpm, 50_000), event_sink=self.events.append, clock=lambda: self.now,
                                sleep=self._sleep, random_value=lambda: 0.5, limiter_factory=self._limiter)
        self.provider = GeminiVisionOcrProvider(
            GeminiOcrSettings(api_key=SECRET_KEY, model="gemini-3.1-flash-lite", max_attempts=max_attempts), runtime=runtime)
        self.outcomes = iter(outcomes)
        self.provider._generate = self._generate
        self.page = tmp_path / "page.png"
        self.page.write_bytes(PAGE)

    def _sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def _limiter(self, key, limit):
        inner, harness = SlidingWindowRateLimiter(limit, clock=lambda: self.now, sleep=self._sleep), self

        class Recording:
            def acquire(self, tokens=0):
                inner.acquire(tokens)
                harness.admitted.append((key, harness.now))

        return Recording()

    def _generate(self, *_):
        self.calls += 1
        value = next(self.outcomes)
        if isinstance(value, Exception):
            raise value
        return value

    def run(self):
        return self.provider.extract_page(self.page, "image/png")


def test_success_on_the_first_attempt_makes_one_request(tmp_path):
    h = Harness(tmp_path, [OK])
    assert h.run().attempts == 1
    assert (h.calls, len(h.admitted), h.sleeps) == (1, 1, [])
    assert [(e.outcome, e.http_status, e.endpoint) for e in h.events] == [("success", None, "generate_content")]


@pytest.mark.parametrize("code", [500, 502, 503, 504])
def test_a_transient_5xx_is_retried_once_and_its_status_is_recorded(tmp_path, code):
    h = Harness(tmp_path, [api_error(code), OK])
    result = h.run()
    assert result.attempts == 2 and result.candidate.blocks[0].text == "Noi dung"
    assert (h.calls, len(h.admitted)) == (2, 2)                           # every attempt passes the rate limiter
    assert h.sleeps == [0.5]                                              # 0.5 s x (0.5 + jitter 0.5), bounded by max_backoff
    assert [(e.attempt, e.outcome, e.error_category, e.http_status, e.retryable) for e in h.events] == [
        (1, "error", "provider_unavailable", code, True), (2, "success", None, None, None)]


def test_a_5xx_on_both_attempts_fails_without_a_third_request(tmp_path):
    h = Harness(tmp_path, [api_error(503), api_error(504), OK])
    with pytest.raises(OcrProviderError, match="provider_unavailable") as caught:
        h.run()
    assert caught.value.retryable and caught.value.http_status == 504
    assert (h.calls, len(h.admitted), len(h.sleeps)) == (2, 2, 1)         # no sleep after the last attempt, no partial result
    assert [e.http_status for e in h.events] == [503, 504]
    assert PRIVATE not in str(caught.value) and caught.value.__cause__ is None


@pytest.mark.parametrize("code,category", [(400, "provider_request_invalid"), (401, "provider_auth_failed"),
                                           (403, "provider_auth_failed"), (404, "provider_invalid_response")])
def test_permanent_errors_are_not_retried(tmp_path, code, category):
    h = Harness(tmp_path, [api_error(code), OK], max_attempts=3)
    with pytest.raises(OcrProviderError, match=category) as caught:
        h.run()
    assert not caught.value.retryable and caught.value.http_status == code
    assert (h.calls, h.sleeps) == (1, [])
    assert [(e.http_status, e.retryable) for e in h.events] == [(code, False)]


def test_429_follows_retry_after_and_stays_inside_the_limiter(tmp_path):
    h = Harness(tmp_path, [api_error(429, {"Retry-After": "7"}), OK])
    assert h.run().attempts == 2
    assert h.sleeps == [7.0] and len(h.admitted) == 2
    assert [(e.error_category, e.http_status) for e in h.events][0] == ("provider_rate_limited", 429)


def test_an_excessive_retry_after_is_capped(tmp_path):
    h = Harness(tmp_path, [api_error(429, {"Retry-After": "86400"}), OK])
    h.run()
    assert h.sleeps == [MAX_RETRY_AFTER_SECONDS]


@pytest.mark.parametrize("error,category", [(httpx.ReadTimeout("t"), "provider_timeout"), (TimeoutError(), "provider_timeout"),
                                            (httpx.ConnectError("c"), "provider_unavailable")])
def test_timeouts_and_network_errors_are_retried_without_a_status(tmp_path, error, category):
    h = Harness(tmp_path, [error, OK])
    assert h.run().attempts == 2
    assert [(e.error_category, e.http_status, e.retryable) for e in h.events][0] == (category, None, True)


def test_a_retry_cannot_exceed_the_inference_rpm(tmp_path):
    h = Harness(tmp_path, [api_error(503), OK], rpm=1)
    h.run()
    times = [at for _, at in h.admitted]
    assert times[1] - times[0] >= 60                                      # the retry waits for a free slot instead of bursting


def test_the_worst_case_ocr_time_fits_the_review_timeout():
    """Two pages, two attempts each, provider timeout and the largest jittered backoff: still far below the 600 s review limit."""
    settings = GeminiOcrSettings(api_key=SECRET_KEY, model="m", max_attempts=2)
    per_page = 2 * settings.timeout_ms / 1000 + settings.max_backoff_seconds * 1.5
    assert 2 * per_page <= 150 < 600


def test_telemetry_carries_the_status_and_nothing_private(tmp_path, monkeypatch):
    monkeypatch.setenv(telemetry.DIR_VARIABLE, str(tmp_path / "telemetry"))
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)
    h = Harness(tmp_path, [api_error(503), OK])
    h.provider.runtime.event_sink = lambda event: telemetry.record_request(event.__dict__)
    with telemetry.review_scope("r-1"):
        h.run()
    raw = "".join(file.read_text(encoding="utf-8") for file in (tmp_path / "telemetry").glob("*.jsonl"))
    rows = [json.loads(line) for line in raw.splitlines() if '"gemini_request"' in line]
    assert [(r["http_status"], r["outcome"], r["operation"], r["quota_bucket"]) for r in rows] == [
        (503, "error", "ocr", "model"), (None, "success", "ocr", "model")]
    assert not any(secret in raw for secret in (PRIVATE, SECRET_KEY, PAGE.decode(), "Noi dung"))
    telemetry._state.update(path=None, bytes=0, pruned=False, dir=None)
