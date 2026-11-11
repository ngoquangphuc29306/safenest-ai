"""W1-T5 (offline half): two interruptions the existing worker tests did not pin. Synthetic data, fake database and storage, no provider.

Already covered elsewhere and NOT repeated here: the parent dying stops the AI child and recovery removes the scratch
(test_ai_workspaces.test_parent_crash_stops_child_and_recovery_removes_leftover), a lease or contract revoked before/while downloading or
before the candidate (test_contract_worker.test_revoked_execution_*), a hung retrieval read (test_cloud4h1_retrieval_timeout), deadlines
(test_review_deadlines).

Vocabulary used below (these are different things and are never interchanged):
  killed child     the isolated AI process ends without a reply (out of memory, SIGKILL). SIMULATED with ``os._exit(137)``: it proves the parent's
                   handling of an abnormal exit, not that a real OOM kill on Render was reproduced.
  terminal failure ``finish_review_job(status="failed", error="PIPELINE_ERROR")``. A killed child may already have spent paid provider calls,
                   so it is NOT replayed: no ``retry_review_job`` (that is reserved for the explicit TimeoutError / TransientAIError / transport
                   errors, see test_contract_worker).
  lease lost       the database no longer recognises this worker's lease. Every fenced RPC then answers False.
  stale abandoned  the worker noticed (``review_execution_is_current`` is False) and stopped: no report, no terminal write, no retry.
  late write       a write that reached the database after the lease was lost; the database refuses it (``finish_review_job`` -> False) and the
                   worker only logs ``review_result_obsolete``.
  next job         a DIFFERENT queued job (own job/review/contract/run ids and lease token), claimed in a later ``review_once``.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
from copy import deepcopy
from uuid import uuid4

import pytest

from app.core.review_config import ReviewSettings
from app.integrations.ai.adapter import MockAIAdapter
from app.tests.test_contract_worker import FakeStorage, WorkerRepository
from app.workers.bounded_ai import BoundedAdapter
from app.workers.contracts import ContractWorker


@pytest.fixture(autouse=True)
def isolated_worker_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "safenest-ai-workspaces"))


def new_task():
    """A queued review that shares nothing with another one (ids, lease token, run, contract and storage path are all fresh)."""
    owner, contract = uuid4(), uuid4()
    return {
        "job_id": str(uuid4()), "review_id": str(uuid4()), "contract_id": str(contract), "owner_id": str(owner),
        "lease_token": str(uuid4()), "corpus_version": "demo-corpus-v1", "storage_path": f"{owner}/{contract}/source.jpg",
        "content_type": "image/jpeg", "size_bytes": 3, "attempt_count": 1, "run_id": str(uuid4()),
    }


class QueueRepository(WorkerRepository):
    """The fake database of test_contract_worker plus the three rules of the real queue this file depends on:
    a claimed job leaves the queue, a job that already finished is never handed out again, and every fenced call is answered for the CURRENTLY
    claimed lease only. Every RPC and its answer is recorded in ``results``."""

    def __init__(self, *tasks):
        super().__init__()
        self.queue = list(tasks) or [self.task]
        self.claimed: list[str] = []                       # job ids, in claim order
        self.terminal: dict[str, tuple[str, dict | None]] = {}       # job id -> (status, report) for ACCEPTED finish_review_job calls only
        self.results: list[tuple[str, object]] = []
        self.provenance_blind = False                     # True: record_review_component_event keeps answering True after the lease is lost

    def rpc(self, name, **params):
        if name == "claim_review_job_v2":
            if not self.queue:
                self.calls.append((name, deepcopy(params)))
                self.results.append((name, None))
                return None
            self.task = self.queue.pop(0)
            assert self.task["job_id"] not in self.terminal, "a finished job was handed out again"
            self.claimed.append(self.task["job_id"])
        if name == "record_review_component_event" and self.provenance_blind:
            self.calls.append((name, deepcopy(params)))
            self.results.append((name, True))
            return True
        if name in {"finish_review_job", "retry_review_job"}:
            assert params["p_job_id"] == self.task["job_id"], "terminal write for a job that is not the claimed one"
        answer = super().rpc(name, **params)
        self.results.append((name, answer))
        if name == "finish_review_job" and answer is True:
            assert params["p_job_id"] not in self.terminal, "a job was finished twice"
            self.terminal[params["p_job_id"]] = (params["p_status"], params["p_report"])
        return answer

    def names(self):
        return [name for name, _ in self.calls]

    def writes(self, name):
        """(params, answer) of every call to ``name``, in order."""
        answers = iter([answer for call, answer in self.results if call == name])
        return [(params, next(answers)) for call, params in self.calls if call == name]


def make_worker(repo, adapter):
    return ContractWorker(repo, FakeStorage(), adapter, ReviewSettings(), bounded=False, cleanup_workspaces=lambda contract: None)


class KilledChildAdapter:
    """Runs in the spawned child and dies the way an out-of-memory kill does: no exception, no reply, no cleanup."""

    def analyze(self, context, *, regeneration=False):
        os._exit(137)


class LeaseLostAfterAnalysis:
    """Analyses normally, then the database loses the lease before the worker can use the result."""

    def __init__(self, repo, *, provenance_blind):
        self.repo, self.provenance_blind, self.analysed = repo, provenance_blind, False
        self.inner = MockAIAdapter()

    def analyze(self, context, *, regeneration=False):
        output = self.inner.analyze(context, regeneration=regeneration)
        self.analysed = True
        self.repo.expired = True
        self.repo.provenance_blind = self.provenance_blind
        return output


def leftovers(tmp_path):
    root = tmp_path / "safenest-ai-workspaces"
    return sorted(path.name for path in root.iterdir() if not path.name.startswith(".")) if root.exists() else []


# ---- 1. a killed AI child --------------------------------------------------------------------------------------------------------------
def test_a_killed_ai_child_is_a_terminal_failure_without_replay_report_or_leftovers(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    repo = QueueRepository()
    runner = make_worker(repo, BoundedAdapter(KilledChildAdapter()))
    assert runner.review_once() is True

    ((params, accepted),) = repo.writes("finish_review_job")
    assert (params["p_status"], params["p_error_code"], params["p_report"], accepted) == ("failed", "PIPELINE_ERROR", None, True)
    assert "retry_review_job" not in repo.names()                                  # a possibly paid operation is never replayed automatically
    assert repo.report is None and repo.terminal == {repo.task["job_id"]: ("failed", None)}
    assert '"phase":"pipeline"' in caplog.text and '"phase":"retry"' not in caplog.text   # classified as a failure, not as a retryable error
    assert repo.names()[-1] == "release_review_execution"                           # the worker acknowledged and released its own execution workspace
    assert leftovers(tmp_path) == []                                               # ... and the scratch of the dead child is gone
    assert multiprocessing.active_children() == []                                 # the dead child was reaped: no orphan process


def test_an_independent_job_after_a_killed_child_completes_with_its_own_report(tmp_path):
    job_a, job_b = new_task(), new_task()
    assert len({job_a[key] for key in ("job_id", "review_id", "contract_id", "lease_token", "run_id")} &
               {job_b[key] for key in ("job_id", "review_id", "contract_id", "lease_token", "run_id")}) == 0
    repo = QueueRepository(job_a, job_b)
    runner = make_worker(repo, BoundedAdapter(KilledChildAdapter()))

    assert runner.review_once() is True                                            # job A: the child dies
    assert repo.terminal == {job_a["job_id"]: ("failed", None)}
    assert repo.queue == [job_b]                                                   # job B was not touched by A's failure
    assert leftovers(tmp_path) == []

    runner.adapter = BoundedAdapter(MockAIAdapter())                               # a healthy worker process picks up the next job
    assert runner.review_once() is True                                            # job B
    assert repo.claimed == [job_a["job_id"], job_b["job_id"]]                      # A was claimed once and never again
    status, report = repo.terminal[job_b["job_id"]]
    assert status in {"completed", "needs_attention"} and report is not None
    second_claim = [i for i, (name, _) in enumerate(repo.calls) if name == "claim_review_job_v2"][1]
    for name, params in repo.calls[second_claim + 1:]:                             # everything done for B (events, result) is bound to B's job and lease
        assert params.get("p_job_id", job_b["job_id"]) == job_b["job_id"] and params.get("p_lease_token", job_b["lease_token"]) == job_b["lease_token"], name
    assert not any(job_a["lease_token"] in str(params) or job_a["job_id"] in str(params) for _, params in repo.calls[second_claim + 1:])   # nothing of A
    assert repo.terminal[job_a["job_id"]] == ("failed", None)                      # A is unchanged
    assert "retry_review_job" not in repo.names()
    assert leftovers(tmp_path) == []

    assert runner.review_once() is False                                           # queue drained: nothing is replayed
    assert repo.claimed == [job_a["job_id"], job_b["job_id"]]
    assert multiprocessing.active_children() == []


# ---- 2. the lease is lost AFTER the analysis finished ----------------------------------------------------------------------------------
def test_a_lease_lost_after_the_analysis_makes_the_database_refuse_the_late_write(tmp_path, caplog):
    """The database already answers False to the provenance event that follows the analysis, so the worker takes the generic failure path and
    tries to record PIPELINE_ERROR. That late write is refused too (the lease fence). At no point is a report sent or a retry requested."""
    caplog.set_level(logging.INFO)
    repo = QueueRepository()
    adapter = LeaseLostAfterAnalysis(repo, provenance_blind=False)
    runner = make_worker(repo, adapter)
    assert runner.review_once() is True

    assert adapter.analysed is True                                                # the analysis really finished before the lease was lost
    assert ("record_review_component_event", False) in repo.results                # the exercised path: the database refused a write after the loss
    ((params, accepted),) = repo.writes("finish_review_job")                       # exactly one late write ...
    assert (params["p_status"], params["p_error_code"], params["p_report"], accepted) == ("failed", "PIPELINE_ERROR", None, False)   # ... never a report
    assert "retry_review_job" not in repo.names()
    assert repo.report is None and repo.terminal == {}                             # nothing persisted
    assert "review_result_obsolete" in caplog.text                                 # the worker only logged that the database refused it
    assert repo.names().count("claim_review_job_v2") == 1                          # no second claim in the same invocation
    assert repo.names()[-1] == "release_review_execution" and leftovers(tmp_path) == []


def test_a_lease_check_that_fails_after_the_analysis_abandons_the_execution_without_any_write(tmp_path, caplog):
    """The lease is lost but nothing else notices: the provenance events are still accepted. The post-analysis ``review_execution_is_current``
    check is what stops the worker, and a stale execution writes nothing at all (no report, no failure, no retry)."""
    caplog.set_level(logging.INFO)
    repo = QueueRepository()
    adapter = LeaseLostAfterAnalysis(repo, provenance_blind=True)
    runner = make_worker(repo, adapter)
    assert runner.review_once() is True

    assert adapter.analysed is True
    checks = [answer for name, answer in repo.results if name == "review_execution_is_current"]
    assert checks[-1] is False and True in checks                                  # valid before the analysis, rejected after it
    assert ("record_review_component_event", False) not in repo.results            # this test really takes the lease-check path, not the other one
    assert "finish_review_job" not in repo.names() and "retry_review_job" not in repo.names()
    assert repo.report is None and repo.terminal == {}
    assert "review_result_obsolete" not in caplog.text                             # no write was even attempted
    assert repo.names().count("claim_review_job_v2") == 1
    assert repo.names()[-1] == "release_review_execution" and leftovers(tmp_path) == []


def test_without_the_lease_loss_the_same_flow_persists_exactly_one_report(tmp_path):
    """Control for the two tests above: if they passed only because the flow never reaches a write, this one would fail."""
    repo = QueueRepository()
    runner = make_worker(repo, MockAIAdapter())
    assert runner.review_once() is True
    ((params, accepted),) = repo.writes("finish_review_job")
    assert accepted is True and params["p_status"] in {"completed", "needs_attention"} and params["p_report"] is not None
    assert repo.report is not None and repo.names().count("claim_review_job_v2") == 1 and leftovers(tmp_path) == []
