"""Regression for live Case A2: the review stayed ``queued`` because the JOB (created by the API) kept max_attempts=3 while only the worker
had REVIEW_MAX_ATTEMPTS=1; a retryable OCR failure became ``retry_wait`` and the runner stopped after one worker invocation.
Offline: fakes only; no database, no Gemini."""

import json
import logging

import pytest

from app.integrations.ai.gemini_ocr import OcrProviderError
from app.workers.bounded_ai import TransientAIError
from app.workers.failure_diagnostics import clean, describe
from scripts import mvp_real_ai_e2e as tool


def _retryable_ocr_failure():
    try:
        try:
            raise OcrProviderError("provider_rate_limited", retryable=True)
        except OcrProviderError:
            raise TransientAIError("OCR dependency unavailable") from None  # the mapping extraction_adapter applies
    except TransientAIError as exc:
        return exc


def test_the_provider_category_survives_the_transient_mapping_in_the_diagnostic():
    chain = describe(_retryable_ocr_failure())
    names = [item["class"].rsplit(".", 1)[-1] for item in chain]
    assert names == ["TransientAIError", "OcrProviderError"]
    assert chain[1]["category"] == "provider_rate_limited" and chain[1]["retryable"] is True
    assert "OCR dependency unavailable" not in json.dumps(chain)


def test_clean_keeps_a_plain_category_and_drops_a_hostile_one():
    assert clean([{"class": "a.B", "category": "provider_timeout", "retryable": True}]) == [
        {"class": "a.B", "category": "provider_timeout", "retryable": True}]
    assert clean([{"class": "a.B", "category": "Token sk-123 leaked", "retryable": "yes"}]) == [{"class": "a.B"}]


def test_a_retry_is_logged_with_the_child_diagnostic_and_requests_a_bounded_retry(caplog):
    from app.tests.test_contract_worker import worker

    failure = _retryable_ocr_failure()
    failure.child_diagnostic = describe(failure)

    class RetryAdapter:
        def analyze(self, context, *, regeneration=False):
            raise failure

    runner, repo, _ = worker(RetryAdapter())
    with caplog.at_level(logging.WARNING, logger="app.workers.contracts"):
        runner.review_once()
    retry = next(p for n, p in repo.calls if n == "retry_review_job")
    assert retry["p_error_code"] == "PIPELINE_ERROR" and 1 <= retry["p_delay_seconds"] <= 60
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("PIPELINE_DIAGNOSTIC "))
    data = json.loads(line.removeprefix("PIPELINE_DIAGNOSTIC "))
    assert data["phase"] == "retry" and any(item.get("category") == "provider_rate_limited" for item in data["chain"])


def test_the_api_and_the_worker_share_one_set_of_review_limits(tmp_path):
    env = tool.live_environment({}, "k", tmp_path / "m.json", {})
    for name, value in tool.REVIEW_LIMITS.items():
        assert env[name] == value
    assert tool.REVIEW_LIMITS["REVIEW_MAX_ATTEMPTS"] == "1"  # the job stamps this value at creation, so a retry can never repeat paid calls


@pytest.mark.parametrize(("status", "job", "final", "accepted"), [
    ("queued", {"job_status": "retry_wait"}, False, False),
    ("running", {"job_status": "running"}, False, False),
    ("failed", {"job_status": "failed"}, True, False),
    ("needs_attention", {"job_status": "succeeded"}, True, True),
    ("completed", {"job_status": "succeeded"}, True, True),
    (None, {}, False, False),
])
def test_only_a_final_status_with_an_accepted_report_is_a_pass(status, job, final, accepted):
    verdict = tool.terminal_verdict(0, status, job)
    assert verdict["terminal"] is final and verdict["accepted_report"] is accepted
    assert ("non_terminal_reason" in verdict) is (not final)
    if status == "queued":
        assert "retry_wait" in verdict["non_terminal_reason"]


def test_a_zero_worker_exit_never_turns_a_failed_review_into_a_pass():
    assert tool.terminal_verdict(0, "failed", {})["accepted_report"] is False
    assert tool.terminal_verdict(1, "completed", {})["accepted_report"] is False


def test_the_closed_child_protocol_accepts_a_diagnostic_only_on_an_error_final_message():
    from app.integrations.ai.provenance import ProvenanceError
    from app.workers.bounded_ai import classify_child_message

    assert classify_child_message({"error": "TRANSIENT", "diagnostic": []}) == "final"
    assert classify_child_message({"error": "TRANSIENT"}) == "final"
    for breach in ({"candidate": {}, "evidence": {}, "diagnostic": []}, {"error": "X", "extra": 1}, {"diagnostic": []},
                   {"error": "X", "diagnostic": [], "extra": 1}):
        with pytest.raises(ProvenanceError):
            classify_child_message(breach)
