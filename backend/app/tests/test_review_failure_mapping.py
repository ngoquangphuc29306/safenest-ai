"""W1-T4: what the worker does with each way a review can end badly, and what an operator can learn from it without seeing private data.

The table below is asserted against the REAL worker (fake database and storage, fake adapters): a change of any mapping is a visible failure.
It is documented for people in docs/backend/CLOUD_5_6_FAILURE_MAPPING.md.

  situation                                  -> worker action                      API status / error_code
  input unreadable or rejected               -> finish_review_job                  needs_attention / DOCUMENT_UNREADABLE (no report)
  OCR provider failure, not retryable        -> finish_review_job                  failed / PIPELINE_ERROR
  OCR provider failure, retryable            -> retry_review_job                   (retry) PIPELINE_ERROR
  retrieval/dependency unavailable           -> retry_review_job                   (retry) PIPELINE_ERROR
  provider timeout                           -> retry_review_job                   (retry) LLM_TIMEOUT
  too many clauses / fragments               -> finish_review_job                  failed / PIPELINE_ERROR
  Coverage Ledger invariant violated         -> finish_review_job                  failed / PIPELINE_ERROR
  report candidate fails validation          -> finish_review_job                  failed / SCHEMA_VALIDATION_FAILED
  worker lost its lease / contract deleted   -> path 1: nothing is written (StaleExecution); path 2 (the database refuses the provenance
                                                event after the analysis): ONE late finish_review_job(failed) that the database refuses.
                                                Either way no report is persisted (see test_review_worker_interruption.py)
  invalid provider JSON for ONE clause       -> not a worker outcome: that clause is incomplete in the report (provider_error)

``retry_review_job`` ends as a terminal failure in the database when the job has no attempt left (REVIEW_MAX_ATTEMPTS=1 in staging).
"""

from __future__ import annotations

import json
import logging

import pytest

from app.integrations.ai.extraction_adapter import ExtractionReviewAdapter
from app.integrations.ai.gemini_ocr import OcrProviderError
from app.services.contract_legal_retrieval import ContractClauseLimitExceeded
from app.services.coverage_validation import CoverageInvalid
from app.services.extractions import DocumentExtractionError
from app.services.review_reports import InvalidCandidate
from app.tests.test_contract_worker import FailedOcrFactory, worker
from app.workers.bounded_ai import TransientAIError
from app.workers.failure_diagnostics import clean, describe

PRIVATE = "PRIVATE-CONTRACT-TEXT-SENTINEL"


@pytest.fixture(autouse=True)
def isolated_worker_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "safenest-ai-workspaces"))


class Raising:
    def __init__(self, error):
        self.error = error

    def analyze(self, context, *, regeneration=False):
        raise self.error


class ExtractorRaising:
    def __init__(self, error):
        self.error = error

    def __call__(self):
        return self

    def extract(self, *args):
        raise self.error


def invariant_failure():
    try:
        raise CoverageInvalid("uncertain_page_mismatch", pages=2, uncertain_pages=1, ledger_uncertain_spans=0, entries=4)
    except CoverageInvalid:
        try:
            raise ValueError("Invalid trusted pipeline metadata") from None      # exactly how review_reports wraps it
        except ValueError as exc:
            return exc


def terminal(repo):
    return [(name, params) for name, params in repo.calls if name in {"finish_review_job", "retry_review_job"}]


def diagnostics(caplog):
    rows = [json.loads(m.split(" ", 1)[1]) for m in caplog.messages if m.startswith("PIPELINE_DIAGNOSTIC ")]
    return rows[-1] if rows else None


def run(adapter, caplog):
    runner, repo, _ = worker(adapter)
    caplog.set_level(logging.INFO)
    assert runner.review_once() is True
    return repo, terminal(repo)


def test_unreadable_input_ends_as_needs_attention_with_no_report(caplog):
    adapter = ExtractionReviewAdapter(ExtractorRaising(DocumentExtractionError("document_unreadable")), lambda *a, **k: None)
    repo, calls = run(adapter, caplog)
    ((name, params),) = calls
    assert name == "finish_review_job" and params["p_status"] == "needs_attention"
    assert params["p_error_code"] == "DOCUMENT_UNREADABLE" and params["p_report"] is None


@pytest.mark.parametrize("retryable,action,status,code", [
    (False, "finish_review_job", "failed", "PIPELINE_ERROR"),
    (True, "retry_review_job", None, "PIPELINE_ERROR"),
])
def test_an_ocr_provider_failure_is_a_pipeline_error_and_only_a_retryable_one_is_retried(retryable, action, status, code, caplog):
    adapter = ExtractionReviewAdapter(FailedOcrFactory(retryable), lambda *a, **k: None)
    repo, calls = run(adapter, caplog)
    ((name, params),) = calls
    assert name == action and params["p_error_code"] == code and params.get("p_status") == status
    assert "private-provider-error" not in caplog.text


def test_a_dependency_that_is_unavailable_is_retried_as_a_pipeline_error(caplog):
    repo, calls = run(Raising(TransientAIError("Retrieval dependency unavailable")), caplog)
    ((name, params),) = calls
    assert (name, params["p_error_code"]) == ("retry_review_job", "PIPELINE_ERROR")


def test_a_provider_timeout_is_retried_as_llm_timeout(caplog):
    repo, calls = run(Raising(TimeoutError("LLM_TIMEOUT")), caplog)
    ((name, params),) = calls
    assert (name, params["p_error_code"]) == ("retry_review_job", "LLM_TIMEOUT")


def test_too_many_clauses_fail_the_review_and_say_how_many(caplog):
    repo, calls = run(Raising(ContractClauseLimitExceeded(clauses=21, limit=20)), caplog)
    ((name, params),) = calls
    assert (name, params["p_status"], params["p_error_code"], params["p_report"]) == ("finish_review_job", "failed", "PIPELINE_ERROR", None)
    chain = diagnostics(caplog)["chain"]
    assert chain[0]["category"] == "contract_clause_limit_exceeded"
    assert chain[0]["facts"] == {"clauses": 21, "limit": 20}               # counts only


def test_a_coverage_invariant_failure_names_the_invariant_and_carries_counts_only(caplog):
    repo, calls = run(Raising(invariant_failure()), caplog)
    ((name, params),) = calls
    assert (name, params["p_status"], params["p_error_code"]) == ("finish_review_job", "failed", "PIPELINE_ERROR")
    chain = diagnostics(caplog)["chain"]
    invariant = next(entry for entry in chain if entry.get("category") == "uncertain_page_mismatch")
    assert invariant["facts"] == {"pages": 2, "uncertain_pages": 1, "ledger_uncertain_spans": 0, "entries": 4}
    assert repo.report is None


def test_a_report_candidate_that_fails_validation_is_a_schema_failure(caplog):
    repo, calls = run(Raising(InvalidCandidate("SCHEMA_VALIDATION_FAILED")), caplog)
    ((name, params),) = calls
    assert (name, params["p_status"], params["p_error_code"]) == ("finish_review_job", "failed", "SCHEMA_VALIDATION_FAILED")


def test_a_worker_that_lost_its_lease_writes_nothing(caplog):
    runner, repo, _ = worker(Raising(RuntimeError("never reached")))
    repo.expired = True
    caplog.set_level(logging.INFO)
    assert runner.review_once() is True
    assert terminal(repo) == [] and repo.report is None


@pytest.mark.parametrize("error", [
    ValueError(PRIVATE), RuntimeError(PRIVATE), ContractClauseLimitExceeded(clauses=21, limit=20),
    OcrProviderError(PRIVATE, retryable=False), TimeoutError(PRIVATE),
])
def test_no_terminal_call_or_log_ever_carries_private_text(error, caplog):
    repo, calls = run(Raising(error), caplog)
    assert PRIVATE not in json.dumps(calls, default=str)
    assert PRIVATE not in caplog.text


# ---- the sanitizer, with hostile input ------------------------------------------------------------------------------------------------------
HOSTILE = {
    "pages": 2, "entries": True, "negative": -1, "huge": 10**12, "float": 1.5, "text": PRIVATE, "Bad Name": 3, "x" * 60: 1,
    "nested": {"a": 1}, "list": [1, 2], "none": None, "ünï": 4, **{f"k{i}": i for i in range(30)},
}


def test_hostile_facts_are_reduced_to_a_few_named_non_negative_integers_or_booleans():
    cleaned = clean([{"class": "x.Y", "facts": HOSTILE}])
    facts = cleaned[0]["facts"]
    assert len(facts) <= 12 and PRIVATE not in json.dumps(cleaned)
    assert all(type(v) in (int, bool) and (v is True or v is False or 0 <= v <= 1_000_000) for v in facts.values())
    assert {"pages", "entries"} <= set(facts) and not {"negative", "huge", "float", "text", "Bad Name", "nested", "list", "none"} & set(facts)


def test_facts_from_an_exception_pass_the_same_filter():
    class Odd(Exception):
        facts = HOSTILE

    chain = describe(Odd(PRIVATE))
    assert PRIVATE not in json.dumps(chain) and "text" not in chain[0]["facts"] and chain[0]["facts"]["pages"] == 2


def test_a_successful_review_persists_its_report_and_emits_no_failure_diagnostic(caplog):
    """The happy path does not describe any failure: no PIPELINE_DIAGNOSTIC line, no failed terminal state, no retry."""
    caplog.set_level(logging.DEBUG)
    runner, repo, _ = worker()
    assert runner.review_once() is True
    ((params,),) = [(p,) for name, p in repo.calls if name == "finish_review_job"]
    assert params["p_status"] == "needs_attention" and params["p_error_code"] is None and params["p_report"] is not None
    assert repo.report == params["p_report"]
    assert "retry_review_job" not in [name for name, _ in repo.calls]
    assert "PIPELINE_DIAGNOSTIC" not in caplog.text
