"""Fake repositories prove rejected content never reaches the finish/persist RPC."""

from copy import deepcopy

import pytest

from app.integrations.ai.adapter import PipelineOutput
from app.services.review_reports import InvalidCandidate
from app.tests.test_contract_worker import worker
from app.tests.test_review_models import candidate, evidence, finding


class CandidateAdapter:
    def __init__(self, candidates, *, source="Bên thuê không được hoàn cọc."):
        self.candidates = candidates
        self.source = source
        self.calls = []

    def analyze(self, context, *, regeneration=False):
        self.calls.append(regeneration)
        return PipelineOutput(
            deepcopy(self.candidates[min(len(self.calls) - 1, len(self.candidates) - 1)]),
            evidence(pages={1: self.source}),
        )


@pytest.mark.parametrize(
    "field", ["document_summary", "overall_summary", "explanation", "recommended_actions"]
)
def test_worker_never_persists_unsafe_candidate_and_only_regenerates_once(field, caplog):
    from app.tests.test_review_policy import with_text

    invalid = with_text(field, "[DEMO] Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện.")
    adapter = CandidateAdapter([invalid])
    runner, repository, _ = worker(adapter)
    runner.review_once()
    finishes = [p for name, p in repository.calls if name == "finish_review_job"]
    assert len(finishes) == 1
    assert finishes[0]["p_status"] == "failed"
    assert finishes[0]["p_error_code"] == "SCHEMA_VALIDATION_FAILED"
    assert finishes[0]["p_report"] is None and repository.report is None
    assert adapter.calls == [False, True]
    assert "chắc chắn vô hiệu" not in caplog.text


def test_worker_persists_only_safe_regeneration_and_preserves_the_candidate():
    invalid = {
        **candidate(),
        "overall_summary": "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện.",
    }
    safe = candidate()
    adapter = CandidateAdapter([invalid, safe])
    runner, repository, _ = worker(adapter)
    runner.review_once()
    assert adapter.calls == [False, True]
    assert repository.report["overall_assessment"]["summary"] == safe["overall_summary"]
    assert "chắc chắn vô hiệu" not in str(repository.report)
    assert adapter.candidates == [invalid, safe]


def test_worker_cannot_persist_verified_quote_with_a_dropped_negation():
    data = {**candidate(), "findings": [{**finding(), "quote_candidate_text": "được hoàn cọc"}]}
    adapter = CandidateAdapter([data])
    runner, repository, _ = worker(adapter)
    runner.review_once()
    quote = repository.report["findings"][0]["contract_quote"]
    assert quote["quote_status"] == "uncertain" and quote["text"] == "được hoàn cọc"
    assert adapter.calls == [False]


def test_trusted_failure_after_safe_regeneration_is_not_a_candidate_failure():
    invalid = {
        **candidate(),
        "overall_summary": "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện.",
    }
    safe = {**candidate(), "findings": [{**finding(), "cited_law_keywords": ["demo"]}]}
    adapter = CandidateAdapter([invalid, safe])
    runner, repository, _ = worker(adapter)

    def failed_resolver(*_):
        raise InvalidCandidate("private-provider-details")

    runner.resolve_references = failed_resolver
    runner.review_once()
    finish = next(p for name, p in repository.calls if name == "finish_review_job")
    assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None
    assert adapter.calls == [False, True] and repository.report is None
