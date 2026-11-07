"""T10: the report schema version travels review row -> claim task -> worker -> assembly; config and repository."""

import pytest

from app.core.review_config import ReviewSettings
from app.repositories.reviews import ReviewRepository
from app.tests.test_contract_worker import worker
from app.tests.test_coverage_assembly import output_of


class Recording:
    def __init__(self, output):
        self.output, self.contexts = output, []

    def analyze(self, context, *, regeneration=False):
        self.contexts.append(context)
        return self.output


def finish_of(repo):
    return next(p for name, p in repo.calls if name == "finish_review_job")


def test_worker_finishes_a_v1_1_report_with_its_coverage(tmp_path):
    _, output = output_of(tmp_path)
    adapter = Recording(output)
    runner, repo, _ = worker(adapter)
    repo.task["schema_version"] = "1.1"
    repo.task["corpus_version"] = "dev-legal-rag-local"
    runner.review_once()
    finish = finish_of(repo)
    assert adapter.contexts[0].schema_version == "1.1"
    assert finish["p_report"]["schema_version"] == "1.1" and finish["p_report"]["coverage"]["scope"] == "extracted_clauses"
    linked = sorted(i["finding_id"] for i in finish["p_report"]["coverage"]["items"] if i["finding_id"])
    assert linked == sorted(f["finding_id"] for f in finish["p_report"]["findings"])


def test_a_task_without_schema_version_is_v1_0(tmp_path):
    _, output = output_of(tmp_path, "1.0")
    adapter = Recording(output)
    runner, repo, _ = worker(adapter)
    repo.task["corpus_version"] = "dev-legal-rag-local"
    runner.review_once()
    assert adapter.contexts[0].schema_version == "1.0" and finish_of(repo)["p_report"]["schema_version"] == "1.0"


def test_an_unknown_task_schema_version_is_refused_before_any_analysis(tmp_path):
    _, output = output_of(tmp_path)
    adapter = Recording(output)
    runner, repo, _ = worker(adapter)
    repo.task["schema_version"] = "2.0"
    with pytest.raises(ValueError):
        runner.review_once()
    assert adapter.contexts == [] and not any(name == "finish_review_job" for name, _ in repo.calls)


@pytest.mark.parametrize("task_version", ["1.0", "1.1"])
def test_a_draft_that_does_not_match_the_task_version_fails_without_a_report(tmp_path, task_version):
    _, output = output_of(tmp_path, "1.1" if task_version == "1.0" else "1.0")  # the opposite version's output
    runner, repo, _ = worker(Recording(output))
    repo.task["schema_version"] = task_version
    repo.task["corpus_version"] = "dev-legal-rag-local"
    runner.review_once()
    finish = finish_of(repo)
    assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None


def test_review_schema_version_setting(monkeypatch):
    assert ReviewSettings().schema_version == "1.0"
    monkeypatch.setenv("REVIEW_SCHEMA_VERSION", "1.1")
    assert ReviewSettings.from_env().schema_version == "1.1"
    monkeypatch.setenv("REVIEW_SCHEMA_VERSION", "2.0")
    with pytest.raises(ValueError):
        ReviewSettings.from_env()


class FakeClient:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        client = self

        class Call:
            def execute(self):
                return type("R", (), {"data": {"created": True, "review": {}}})()

        client.last = Call()
        return client.last


@pytest.mark.parametrize(("version", "sent"), [("1.0", False), ("1.1", True)])
def test_repository_sends_p_schema_version_only_for_1_1(monkeypatch, version, sent):
    client = FakeClient()
    monkeypatch.setattr("app.repositories.reviews.get_supabase_client", lambda: client)
    ReviewRepository().create("00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
                              "a" * 64, "b" * 64, "corpus", 1, schema_version=version)
    params = client.calls[0][1]
    assert ("p_schema_version" in params) is sent and (params.get("p_schema_version", "1.0") == version)


def test_review_service_passes_the_configured_version():
    from app.services.reviews import ReviewService

    seen = {}

    class Repo:
        def create(self, *args, **kwargs):
            seen.update(kwargs)
            raise RuntimeError("stop after the call")

    settings = ReviewSettings(schema_version="1.1")
    from app.core.errors import ApiError

    with pytest.raises((RuntimeError, ApiError)):
        ReviewService(Repo(), settings).create("00000000-0000-4000-8000-000000000001",
                                               "00000000-0000-4000-8000-000000000002",
                                               "00000000-0000-4000-8000-000000000003")
    assert seen.get("schema_version") == "1.1"


# --- the real spawned child process: closed IPC protocol -> parent validation -> worker (fake repository) -------------
class SpawnedCaseB:
    """Module-level so the spawn bootstrap can pickle it. Deterministic fake OCR/AI, built inside the child process:
    the synthetic Case B contract with the deposit article's AI suggestion rejected."""

    def __init__(self, hostile=False):
        self.hostile = hostile

    def analyze(self, context, *, regeneration=False):
        import tempfile
        from dataclasses import replace
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            _, output = output_of(Path(folder), context.schema_version, paraphrase=("deposit",))
        if self.hostile:
            draft = output.coverage_draft
            span = draft.entries[0].segments[0].model_copy(update={"page_end": 10**6, "block_end": 10**6})
            entries = [draft.entries[0].model_copy(update={"segments": [span]}), *draft.entries[1:]]
            output = replace(output, coverage_draft=draft.model_copy(update={"entries": entries}))
        return output


def spawned_worker(adapter):
    from app.tests.test_contract_worker import FakeStorage, WorkerRepository
    from app.workers.contracts import ContractWorker

    repo = WorkerRepository()
    repo.task["schema_version"] = "1.1"
    repo.task["corpus_version"] = "dev-legal-rag-local"
    return ContractWorker(repo, FakeStorage(), adapter, ReviewSettings(), bounded=True,
                          cleanup_workspaces=lambda contract: None), repo


def test_spawned_child_case_b_reaches_the_finished_report_with_its_ledger():
    runner, repo = spawned_worker(SpawnedCaseB())
    runner.review_once()
    finish = finish_of(repo)
    report = finish["p_report"]
    assert finish["p_error_code"] is None and report["schema_version"] == "1.1"
    deposit = next(i for i in report["coverage"]["items"] if i["outcome"] == "risk_rejected")
    assert (deposit["completion"], deposit["incomplete_reasons"]) == ("incomplete", ["items_rejected"])
    assert report["coverage"]["summary"]["risk_rejected"] == 1 and report["coverage"]["legal_verification"] == "not_performed"
    linked = sorted(i["finding_id"] for i in report["coverage"]["items"] if i["finding_id"])
    assert linked == sorted(f["finding_id"] for f in report["findings"])


def test_spawned_child_with_a_hostile_draft_fails_without_a_report():
    runner, repo = spawned_worker(SpawnedCaseB(hostile=True))
    runner.review_once()
    finish = finish_of(repo)
    assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None
