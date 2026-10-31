"""Worker behavior with fake storage/database; subprocess tests use mock AI only."""

import multiprocessing
from copy import deepcopy
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

from app.core.review_config import ReviewSettings
from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter
from app.integrations.ai.extraction_adapter import ExtractionReviewAdapter
from app.integrations.ai.gemini_ocr import OcrProviderError
from app.workers.bounded_ai import BoundedAdapter, TransientAIError
from app.workers.contracts import ContractWorker


@pytest.fixture(autouse=True)
def isolated_worker_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "safenest-ai-workspaces"))


class FakeStorage:
    def __init__(self):
        self.removed = []
        self.fail = False

    def ensure_private(self):
        if self.fail:
            raise RuntimeError("private-provider-error")

    def download(self, path, size):
        assert size == 3
        return b"abc"

    def remove(self, path):
        if self.fail:
            raise RuntimeError("private-provider-error")
        self.removed.append(path)


class FailedOcrFactory:
    def __init__(self, retryable):
        self.retryable = retryable

    def __call__(self):
        return self

    def extract(self, *args):
        raise OcrProviderError("private-provider-error", retryable=self.retryable)


class WorkerRepository:
    def __init__(self):
        self.owner = uuid4()
        self.contract = uuid4()
        self.task = {
            "job_id": str(uuid4()),
            "review_id": str(uuid4()),
            "contract_id": str(self.contract),
            "owner_id": str(self.owner),
            "lease_token": str(uuid4()),
            "corpus_version": "demo-corpus-v1",
            "storage_path": f"{self.owner}/{self.contract}/source.jpg",
            "content_type": "image/jpeg",
            "size_bytes": 3,
            "attempt_count": 1,
            "run_id": str(uuid4()),
        }
        self.deleted = False
        self.expired = False
        self.calls = []
        self.report = None
        self.deletion = None

    def rpc(self, name, **p):
        self.calls.append((name, deepcopy(p)))
        if name == "claim_review_job_v2":
            return self.task
        if name in {"activate_review_execution", "review_execution_is_current"}:
            return not self.deleted and not self.expired
        if name == "release_review_execution":
            return True
        if name == "record_review_component_event":
            return not self.deleted and not self.expired
        if name == "finish_review_job":
            if self.deleted or self.expired:
                return False
            assert p["p_lease_token"] == self.task["lease_token"]
            self.report = p["p_report"]
            return True
        if name == "retry_review_job":
            assert p["p_lease_token"] == self.task["lease_token"]
            return True
        if name == "claim_contract_deletion":
            return self.deletion
        if name == "finish_contract_deletion":
            return True
        raise AssertionError("Unknown worker operation")


def worker(adapter=None):
    repo = WorkerRepository()
    storage = FakeStorage()
    return (
        ContractWorker(
            repo,
            storage,
            adapter or MockAIAdapter(),
            ReviewSettings(),
            bounded=False,
            cleanup_workspaces=lambda contract: None,
        ),
        repo,
        storage,
    )


@pytest.mark.parametrize(
    "boundary", ["before_download", "during_download", "after_download", "before_candidate"]
)
@pytest.mark.parametrize("revocation", ["deleted", "expired"])
def test_revoked_execution_does_not_analyze_or_finish_late(boundary, revocation):
    runner, repo, storage = worker()
    calls = []
    original_rpc = repo.rpc
    checks = 0

    def rpc(name, **parameters):
        nonlocal checks
        if name == "review_execution_is_current":
            checks += 1
            if (
                (boundary == "before_download" and checks == 1)
                or (boundary == "after_download" and checks == 2)
                or (boundary == "before_candidate" and checks == 3)
            ):
                setattr(repo, revocation, True)
        return original_rpc(name, **parameters)

    repo.rpc = rpc

    def download(path, size):
        calls.append("download")
        # Activation is durable BEFORE any network operation, and release is still absent.
        assert any(n == "activate_review_execution" for n, _ in repo.calls)
        assert not any(n == "release_review_execution" for n, _ in repo.calls)
        if boundary == "during_download":
            setattr(repo, revocation, True)
        return b"abc"

    storage.download = download
    assert runner.review_once()
    assert len(calls) == (0 if boundary == "before_download" else 1)
    assert not any(n in {"finish_review_job", "retry_review_job"} for n, _ in repo.calls)
    assert repo.calls[-1][0] == "release_review_execution"


def test_activation_rejection_prevents_download():
    runner, repo, storage = worker()
    repo.deleted = True
    storage.download = lambda *args: pytest.fail("download after activation rejected")
    assert runner.review_once()
    assert repo.calls[-1][0] == "release_review_execution"


def test_worker_mock_report_is_valid_and_no_private_content_logged(caplog):
    runner, repo, _ = worker()
    assert runner.review_once() is True
    assert repo.report["overall_assessment"]["overall_risk_level"] == "undetermined"
    assert "MOCK AI" in repo.report["overall_assessment"]["limitations"][0]
    assert "source.jpg" not in caplog.text
    finish = next(p for n, p in repo.calls if n == "finish_review_job")
    assert finish["p_status"] == "needs_attention" and finish["p_error_code"] is None


@pytest.mark.parametrize("retryable", [True, False])
def test_merged_ocr_failure_crosses_bounded_process_with_correct_job_action(retryable, caplog):
    runner, repo, _ = worker()
    runner.adapter = BoundedAdapter(ExtractionReviewAdapter(FailedOcrFactory(retryable), None))
    runner.review_once()
    if retryable:
        assert any(name == "retry_review_job" for name, _ in repo.calls)
        assert not any(name == "finish_review_job" for name, _ in repo.calls)
    else:
        finish = next(p for name, p in repo.calls if name == "finish_review_job")
        assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None
    assert repo.report is None and "private-provider-error" not in caplog.text


@pytest.mark.parametrize("case", ["deleted", "expired"])
def test_worker_cannot_persist_after_delete_or_lease_loss(case):
    runner, repo, _ = worker()
    setattr(repo, case, True)
    assert runner.review_once()
    assert repo.report is None


class InvalidAdapter:
    def __init__(self):
        self.calls = []

    def analyze(self, context, *, regeneration=False):
        self.calls.append(regeneration)
        output = MockAIAdapter().analyze(context)
        output.candidate["private-forbidden-field"] = "private-provider-error"
        return output


def test_worker_schema_failure_never_saves_candidate_and_regenerates_once(caplog):
    adapter = InvalidAdapter()
    runner, repo, _ = worker(adapter)
    runner.review_once()
    assert adapter.calls == [False, True]
    finish = next(p for n, p in repo.calls if n == "finish_review_job")
    assert finish["p_status"] == "failed" and finish["p_error_code"] == "SCHEMA_VALIDATION_FAILED"
    assert finish["p_report"] is None
    assert "private-provider-error" not in caplog.text


@pytest.mark.parametrize(
    "error,code", [(TimeoutError, "LLM_TIMEOUT"), (TransientAIError, "PIPELINE_ERROR")]
)
def test_transient_failures_request_bounded_database_retry(error, code):
    class FailAdapter:
        def analyze(self, context, *, regeneration=False):
            raise error("private-provider-error")

    runner, repo, _ = worker(FailAdapter())
    runner.review_once()
    retry = next(p for n, p in repo.calls if n == "retry_review_job")
    assert retry["p_error_code"] == code
    assert retry["p_delay_seconds"] > 0
    assert repo.report is None


def test_unknown_failure_is_terminal_not_mislabeled_network():
    class FailAdapter:
        def analyze(self, context, *, regeneration=False):
            raise ValueError("private-provider-error")

    runner, repo, _ = worker(FailAdapter())
    runner.review_once()
    assert not any(n == "retry_review_job" for n, _ in repo.calls)
    finish = next(p for n, p in repo.calls if n == "finish_review_job")
    assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None


def test_trusted_resolver_schema_failure_is_pipeline_error_without_llm_regeneration(caplog):
    from app.schemas.reviews import LegalReference

    class CandidateAdapter:
        calls = 0

        def analyze(self, context, *, regeneration=False):
            self.calls += 1
            output = MockAIAdapter().analyze(context)
            output.candidate["findings"] = [
                {
                    "category": "deposit",
                    "severity": "informational",
                    "title": "[DEMO] resolver",
                    "quote_candidate_text": None,
                    "quote_candidate_page": None,
                    "explanation": "[DEMO] This is only a synthetic pipeline error fixture.",
                    "cited_law_keywords": ["demo"],
                    "recommended_questions": [],
                    "recommended_actions": [],
                    "limitations": [],
                }
            ]
            return output

    def broken_resolver(*_):
        return [LegalReference.model_validate({"private": "private-provider-error"})]

    adapter = CandidateAdapter()
    runner, repo, _ = worker(adapter)
    runner.resolve_references = broken_resolver
    runner.review_once()
    finish = next(p for n, p in repo.calls if n == "finish_review_job")
    assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None
    assert adapter.calls == 1
    assert "private-provider-error" not in caplog.text


def test_deletion_manifest_is_validated_before_any_storage_removal():
    runner, repo, storage = worker()
    repo.deletion = {
        "deletion_request_id": str(uuid4()),
        "lease_token": str(uuid4()),
        "owner_id": str(repo.owner),
        "contract_id": str(repo.contract),
        "storage_paths": [repo.task["storage_path"], "other-owner/source.jpg"],
    }
    runner.deletion_once()
    assert not storage.removed
    assert next(p for n, p in repo.calls if n == "finish_contract_deletion")["p_success"] is False


@pytest.mark.parametrize("failure", [False, True])
def test_deletion_only_completes_after_all_objects_succeed(failure):
    runner, repo, storage = worker()
    paths = [repo.task["storage_path"], f"{repo.owner}/{repo.contract}/derived/extracted.txt"]
    repo.deletion = {
        "deletion_request_id": str(uuid4()),
        "lease_token": str(uuid4()),
        "owner_id": str(repo.owner),
        "contract_id": str(repo.contract),
        "storage_paths": paths,
    }
    storage.fail = failure
    runner.deletion_once()
    finish = next(p for n, p in repo.calls if n == "finish_contract_deletion")
    assert finish["p_success"] is (not failure)
    assert storage.removed == ([] if failure else paths)


def test_deletion_does_not_complete_with_active_or_unknown_private_workspace():
    runner, repo, storage = worker()

    def incomplete(contract_id):
        assert contract_id == repo.contract
        raise RuntimeError("Private workspace is still active")

    runner.cleanup_workspaces = incomplete
    repo.deletion = {
        "deletion_request_id": str(uuid4()),
        "lease_token": str(uuid4()),
        "owner_id": str(repo.owner),
        "contract_id": str(repo.contract),
        "storage_paths": [repo.task["storage_path"]],
    }
    assert runner.deletion_once()
    assert not storage.removed
    finish = next(p for n, p in repo.calls if n == "finish_contract_deletion")
    assert finish["p_success"] is False


class BlockingAdapter:
    def analyze(self, context, *, regeneration=False):
        Event().wait()  # Killed by the hard deadline; no sleep to advance a rate window.


def test_hard_timeout_terminates_child_and_leaves_no_active_process():
    before = {p.pid for p in multiprocessing.active_children()}
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"fake", "image/jpeg", 0.05)
    with pytest.raises(TimeoutError):
        BoundedAdapter(BlockingAdapter()).analyze(context)
    assert {p.pid for p in multiprocessing.active_children()} == before


def test_real_spawn_roundtrip_uses_mock_only():
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"fake", "image/jpeg", 10)
    result = BoundedAdapter(MockAIAdapter()).analyze(context)
    assert result.evidence.evidence_sufficient is False
    assert result.candidate["findings"] == []


@pytest.mark.parametrize("timeout", [False, True])
def test_parent_cleans_managed_scratch_after_success_or_hard_timeout(monkeypatch, timeout):
    from app.workers.workspaces import ManagedAIWorkspace

    original = ManagedAIWorkspace
    created = []

    class RecordedDirectory(original):
        def __enter__(self):
            path = super().__enter__()
            created.append(path)
            return path

    monkeypatch.setattr("app.workers.bounded_ai.ManagedAIWorkspace", RecordedDirectory)
    context = AnalysisContext(
        uuid4(), uuid4(), "demo", b"fake", "image/jpeg", 0.05 if timeout else 10
    )
    if timeout:
        with pytest.raises(TimeoutError):
            BoundedAdapter(BlockingAdapter()).analyze(context)
    else:
        BoundedAdapter(MockAIAdapter()).analyze(context)
    assert created and all(not Path(p).exists() for p in created)
