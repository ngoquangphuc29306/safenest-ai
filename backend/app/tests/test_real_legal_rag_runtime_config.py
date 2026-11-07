# ruff: noqa: F811  (fixtures are imported from the E2E and IPC tests, the usual pytest pattern)
"""Phase III-H3: runtime budget (100/100/100, total 300), AI attempt timeout vs lease, one candidate attempt for the
Real Legal RAG adapter. Offline: real spawn path, fake Gemini and fake repository. Production deadlines, lease
defaults, provider pacing and the AI core are untouched."""

import json
import multiprocessing
import pickle

import pytest

from app.core.review_config import ReviewSettings
from app.integrations.ai.legal_rag_boundary import RetrievalPolicy
from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter
from app.services.contract_legal_retrieval import MAX_QUERIES_TOTAL
from app.services.review_reports import InvalidCandidate, generate_validated_report
from app.tests.test_contract_worker import InvalidAdapter, worker
from app.tests.test_real_legal_rag_e2e import SyntheticServiceFactory, manifest, world  # noqa: F401 - fixtures
from app.tests.test_real_legal_rag_performance import NO_DELAY, measure
from app.tests.test_real_legal_rag_retrieval_safety import scarce_policy
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401 - fixture
from app.workers.review_deadlines import ReviewDeadline


# --- retrieval budget ------------------------------------------------------------------------------------------
def test_the_mvp_review_policy_allows_100_reads_per_kind_and_300_in_total(world):
    policy = RetrievalPolicy.for_mvp_review(world.namespace)
    assert (policy.max_search, policy.max_lexical, policy.max_evidence) == (100, 100, 100)
    assert policy.max_total == 300  # the aggregate stays bounded; exact lookup is unused and only draws from it


def test_query_generation_caps_and_other_policies_are_unchanged(world):
    assert MAX_QUERIES_TOTAL == 30
    other = RetrievalPolicy.for_queries(world.namespace, 7)
    assert (other.max_search, other.max_lexical, other.max_evidence, other.max_total) == (7, 7, 7, 28)


def test_the_broker_a_review_really_gets_carries_the_100_budget(world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("budget-100", world, manifest, private_root, monkeypatch, tmp_path, clauses=2,
                        candidate_attempts=1)
    assert result["broker_limits"] == {"search": 100, "lexical": 100, "evidence": 100, "total": 300}
    assert result["status"] == "completed"


def test_the_worst_case_single_pass_fits_the_budget_and_is_not_degraded(
        world, manifest, private_root, monkeypatch, tmp_path):
    # 15 clauses x 2 queries, every search empty, so each query is retried once with a rewrite (the maximum).
    result, _ = measure("worst-pass", world, manifest, private_root, monkeypatch, tmp_path, clauses=15, per_clause=2,
                        dense="none", candidate_attempts=1,
                        wordings=("hoàn lại tiền cọc khi hủy", "hoàn lại tiền cọc đặt trước khi hủy"))
    assert result["children"] == 1
    assert all(n <= 100 for n in result["broker_reads_by_kind"].values()), result["broker_reads_by_kind"]
    assert result["broker_reads_total"] <= 300
    assert result["status"] == "completed", "empty retrieval is a finding of absence, not a failure"


def test_an_exhausted_budget_in_the_only_attempt_is_needs_attention_with_one_child(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("exhausted-single", world, manifest, private_root, monkeypatch, tmp_path, clauses=15,
                                 per_clause=2, policy_factory=scarce_policy(20), candidate_attempts=1)
    assert result["children"] == 1 and result["broker_reads_total"] <= 60
    assert result["status"] == "needs_attention" and repository.report is not None


# --- regeneration -----------------------------------------------------------------------------------------------
def test_the_real_adapter_makes_one_candidate_attempt_by_default_and_stays_picklable():
    adapter = RealLegalRagAIAdapter(extractor_factory=None, service_factory=None)
    assert adapter.candidate_attempts == 1
    assert pickle.loads(pickle.dumps(adapter)).candidate_attempts == 1


@pytest.mark.parametrize("bad", [0, 3, True, 1.0, None])
def test_the_candidate_attempt_count_is_validated(bad):
    with pytest.raises(ValueError):
        RealLegalRagAIAdapter(extractor_factory=None, service_factory=None, candidate_attempts=bad)


def test_an_invalid_candidate_from_the_real_adapter_is_one_child_and_a_failed_review_without_a_report(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("invalid-single", world, manifest, private_root, monkeypatch, tmp_path, clauses=3,
                                 invalidate_always=True, candidate_attempts=1)
    assert result["children"] == 1 and repository.report is None
    finish = next(p for n, p in repository.calls if n == "finish_review_job")
    assert finish["p_status"] == "failed" and finish["p_error_code"] == "SCHEMA_VALIDATION_FAILED"
    assert finish["p_report"] is None and result["retry_code"] is None


def test_the_legacy_two_attempt_behaviour_is_still_available_to_other_adapters(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("invalid-legacy", world, manifest, private_root, monkeypatch, tmp_path, clauses=3,
                                 invalidate_always=True, candidate_attempts=2)
    assert result["children"] == 2 and repository.report is None


def test_generate_validated_report_defaults_to_two_attempts_and_honours_one():
    class Counting(InvalidAdapter):
        pass

    from app.integrations.ai.adapter import AnalysisContext

    context = AnalysisContext(None, None, "c", b"abc", "image/jpeg", 60, None, None)
    for attempts, expected in ((None, [False, True]), (1, [False])):
        adapter = Counting()
        kwargs = {} if attempts is None else {"candidate_attempts": attempts}
        with pytest.raises(InvalidCandidate):
            generate_validated_report(adapter, context, lambda keywords, corpus: [], **kwargs)
        assert adapter.calls == expected


def test_the_worker_reads_the_attempt_count_from_the_adapter_and_defaults_to_two_for_everyone_else():
    legacy = InvalidAdapter()
    runner, _, _ = worker(legacy)
    runner.review_once()
    assert legacy.calls == [False, True]

    class Single(InvalidAdapter):
        candidate_attempts = 1

    single = Single()
    runner, repository, _ = worker(single)
    runner.review_once()
    assert single.calls == [False] and repository.report is None
    finish = next(p for n, p in repository.calls if n == "finish_review_job")
    assert finish["p_status"] == "failed" and finish["p_error_code"] == "SCHEMA_VALIDATION_FAILED"


def test_a_transient_provider_failure_is_still_a_job_retry_not_a_candidate_attempt(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, repository = measure("transient", world, manifest, private_root, monkeypatch, tmp_path, clauses=2,
                                 ocr_error=("timeout", True), candidate_attempts=1)
    assert result["retry_code"] is not None and result["status"] is None and repository.report is None


# --- timeout and lease ------------------------------------------------------------------------------------------
def test_200_second_attempts_need_a_lease_of_at_least_460_and_the_default_is_unchanged():
    defaults = ReviewSettings()
    assert (defaults.ai_timeout_seconds, defaults.lease_seconds) == (60, 180)
    assert ReviewSettings(ai_timeout_seconds=200, lease_seconds=460).lease_seconds == 460
    for lease in (180, 459):
        with pytest.raises(ValueError):
            ReviewSettings(ai_timeout_seconds=200, lease_seconds=lease)


def test_the_attempt_cap_and_the_review_deadline_are_different_budgets():
    now = [1000.0]
    deadline = ReviewDeadline.start(2 * 200 + 10, finalization_reserve=0, cleanup_reserve=10, safety_margin=0,
                                    clock=lambda: now[0])
    assert deadline.remaining(cap=200) == 200          # one attempt is capped at the AI timeout
    now[0] += 200
    assert deadline.remaining(cap=200) == 200          # a second attempt still fits ...
    now[0] += 1
    assert deadline.remaining(cap=200) == 199          # ... but is clipped by the shared review deadline
    now[0] += 199
    with pytest.raises(TimeoutError):
        deadline.remaining(cap=200)                    # the review deadline, not the attempt cap, ends the job


def test_a_200_second_configuration_reaches_the_child_and_a_review_completes(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("cfg-200", world, manifest, private_root, monkeypatch, tmp_path, clauses=2, ai_timeout=200,
                        lease=600, candidate_attempts=1)
    assert result["status"] == "completed" and result["lease_token_consistent"]
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {e["timeout"] for e in events if e["stage"] == "child_start"} == {200}


def test_a_hung_attempt_is_terminated_at_its_timeout_and_asks_for_a_job_retry(
        world, manifest, private_root, monkeypatch, tmp_path):
    hung = dict(NO_DELAY, query=30.0)
    result, repository = measure("hung-attempt", world, manifest, private_root, monkeypatch, tmp_path, clauses=2,
                                 delays=hung, ai_timeout=2, retrieval_timeout=1.0, candidate_attempts=1)
    assert result["retry_code"] == "LLM_TIMEOUT" and result["status"] is None and repository.report is None
    assert result["wall_seconds"] < 25
    assert multiprocessing.active_children() == [], "the child was not terminated"


def test_the_lease_token_is_checked_on_every_write_after_the_budget_change(
        world, manifest, private_root, monkeypatch, tmp_path):
    result, _ = measure("lease-consistent", world, manifest, private_root, monkeypatch, tmp_path, clauses=2,
                        candidate_attempts=1)
    assert result["lease_token_consistent"] and result["rpc_calls"].get("finish_review_job") == 1


def test_the_default_service_factory_helper_is_unaffected(world):
    assert SyntheticServiceFactory(world.namespace).namespace == world.namespace
