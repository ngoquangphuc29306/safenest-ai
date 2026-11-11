"""W1-T5 (offline half): two interruptions the existing worker tests did not pin.

Already covered elsewhere and NOT repeated here: the parent dying stops the AI child and recovery removes the scratch
(test_ai_workspaces.test_parent_crash_stops_child_and_recovery_removes_leftover), a lease or contract revoked before/while downloading or
before the candidate (test_contract_worker.test_revoked_execution_*), a hung retrieval read (test_cloud4h1_retrieval_timeout), deadlines
(test_review_deadlines).

1. The isolated AI child is killed in the middle of a review (out of memory, SIGKILL): the review is a retryable pipeline error, no report is
   written, and no private scratch is left behind.
2. The lease is lost AFTER the analysis finished but before the result is written: nothing is written, not even a failure.
"""

from __future__ import annotations

import os

import pytest

from app.integrations.ai.adapter import MockAIAdapter
from app.tests.test_contract_worker import worker
from app.workers.bounded_ai import BoundedAdapter


@pytest.fixture(autouse=True)
def isolated_worker_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "safenest-ai-workspaces"))


class KilledChildAdapter:
    """Runs in the spawned child and dies the way an out-of-memory kill does: no exception, no reply, no cleanup."""

    def analyze(self, context, *, regeneration=False):
        os._exit(137)


class LeaseLostAfterAnalysis:
    """Analyses normally, then the database revokes the lease before the worker can write the result."""

    def __init__(self, repo):
        self.repo = repo
        self.inner = MockAIAdapter()

    def analyze(self, context, *, regeneration=False):
        output = self.inner.analyze(context, regeneration=regeneration)
        self.repo.expired = True
        return output


def terminal(repo):
    return [(name, params) for name, params in repo.calls if name in {"finish_review_job", "retry_review_job"}]


def leftovers(tmp_path):
    root = tmp_path / "safenest-ai-workspaces"
    return sorted(path.name for path in root.iterdir() if not path.name.startswith(".")) if root.exists() else []


def test_a_killed_ai_child_fails_the_review_without_an_automatic_replay_and_leaves_no_scratch(tmp_path, caplog):
    """A child that died may already have spent paid provider calls, so the review is NOT replayed automatically (no retry_review_job): it ends as
    a terminal PIPELINE_ERROR and the user starts a new review deliberately."""
    runner, repo, _ = worker()
    runner.adapter = BoundedAdapter(KilledChildAdapter())
    assert runner.review_once() is True
    ((name, params),) = terminal(repo)
    assert (name, params["p_status"], params["p_error_code"], params["p_report"]) == ("finish_review_job", "failed", "PIPELINE_ERROR", None)
    assert repo.report is None
    assert leftovers(tmp_path) == []                                              # the parent removed the scratch of the dead child


def test_the_next_attempt_after_a_killed_child_starts_clean(tmp_path):
    runner, repo, _ = worker()
    runner.adapter = BoundedAdapter(KilledChildAdapter())
    runner.review_once()
    runner.adapter = BoundedAdapter(MockAIAdapter())
    repo.calls.clear()
    assert runner.review_once() is True
    finish = next(params for name, params in repo.calls if name == "finish_review_job")
    assert finish["p_status"] in {"completed", "needs_attention"} and finish["p_report"] is not None
    assert leftovers(tmp_path) == []


def test_a_lease_lost_after_the_analysis_never_persists_a_report(tmp_path, caplog):
    """The provenance ledger refuses the late write, the worker then tries to record a failure, and the database refuses THAT too (the lease fence):
    nothing is persisted and the attempt is logged as obsolete. At no point is a completed report sent."""
    import logging

    caplog.set_level(logging.INFO)
    runner, repo, _ = worker()
    runner.adapter = LeaseLostAfterAnalysis(repo)
    assert runner.review_once() is True
    assert repo.report is None                                                    # nothing persisted
    assert all(name == "finish_review_job" and params["p_status"] == "failed" and params["p_report"] is None
               for name, params in terminal(repo))                                # only a fenced failure attempt, never a report
    assert "review_result_obsolete" in caplog.text                                # the database rejected it: the lease is no longer ours
    assert [name for name, _ in repo.calls].count("claim_review_job_v2") == 1      # claimed exactly once: this run never claims again
    assert leftovers(tmp_path) == []
