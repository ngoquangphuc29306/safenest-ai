"""Offline recovery unit tests: no SDK/network; SQL integration lives in the local tool."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.workers.upload_recovery import UploadRecovery
from scripts import recover_pending_uploads as cli


class Repository:
    def __init__(self, kind="contract"):
        file_id, owner, resource = uuid4(), uuid4(), uuid4()
        if kind == "contract":
            resource = file_id
        self.task = dict(
            kind=kind, file_id=str(file_id), owner_id=str(owner), resource_id=str(resource),
            job_id=str(uuid4()), lease_token=str(uuid4()), content_type="image/png", size_bytes=10,
            storage_path=f"{owner}/{resource}/" + ("" if kind == "contract" else f"{file_id}/") + "source.png",
        )
        self.calls = []
        self.accepted = True
        self.fail_finish = False

    def rpc(self, name, **params):
        self.calls.append((name, params))
        if name == "claim_upload_recovery":
            return deepcopy(self.task)
        if self.fail_finish:
            raise RuntimeError("private-database-error")
        return self.accepted


class Storage:
    bucket = "contracts"

    def __init__(self):
        self.removed = []
        self.public = False
        self.fail = False

    def get_bucket(self):
        return SimpleNamespace(id=self.bucket, public=self.public)

    def remove(self, path):
        if self.fail:
            raise RuntimeError("private-storage-error")
        self.removed.append(path)


@pytest.mark.parametrize("kind", ["contract", "verification", "media"])
def test_recovery_removes_exact_object_before_completing_metadata(kind):
    repo, storage = Repository(kind), Storage()
    assert UploadRecovery(repo, lambda _: storage).recover(kind, repo.task["file_id"]) == "completed"
    assert storage.removed == [repo.task["storage_path"]]
    assert repo.calls[-1][1]["p_success"] is True
    assert repo.calls[-1][1]["p_lease_token"] == repo.task["lease_token"]


def test_recovery_skip_never_contacts_storage():
    repo = Repository()
    file_id = uuid4()
    repo.task = None
    assert UploadRecovery(repo, lambda _: pytest.fail("No storage")).recover("contract", file_id) == "skipped"


@pytest.mark.parametrize("field,value", [
    ("storage_path", "another-owner/private.txt"), ("file_id", str(uuid4())),
    ("owner_id", str(uuid4())), ("kind", "media"), ("size_bytes", 0),
])
def test_malformed_or_mismatched_claim_does_not_remove_or_finalize(field, value):
    repo, storage = Repository(), Storage()
    file_id = repo.task["file_id"]
    repo.task[field] = value
    with pytest.raises(ValueError):
        UploadRecovery(repo, lambda _: storage).recover("contract", file_id)
    assert storage.removed == []
    assert len(repo.calls) == 1


@pytest.mark.parametrize("problem", ["public", "storage"])
def test_storage_failure_keeps_journal_for_bounded_retry(problem, caplog):
    repo, storage = Repository(), Storage()
    storage.public = problem == "public"
    storage.fail = problem == "storage"
    assert UploadRecovery(repo, lambda _: storage).recover("contract", repo.task["file_id"]) == "retry_required"
    assert repo.calls[-1][1]["p_success"] is False
    assert "private-storage-error" not in caplog.text


def test_lost_lease_does_not_claim_success():
    repo, storage = Repository(), Storage()
    repo.accepted = False
    assert UploadRecovery(repo, lambda _: storage).recover("contract", repo.task["file_id"]) == "obsolete"


def test_ambiguous_finish_remains_durable_and_propagates_for_nonzero_cli():
    repo, storage = Repository(), Storage()
    repo.fail_finish = True
    with pytest.raises(RuntimeError):
        UploadRecovery(repo, lambda _: storage).recover("contract", repo.task["file_id"])
    assert len(storage.removed) == 1


@pytest.fixture
def local_env(monkeypatch):
    for key, value in dict(
        PYTHON_DOTENV_DISABLED="1", APP_ENV="development", SUPABASE_URL="http://127.0.0.1:55321",
        SUPABASE_SERVICE_ROLE_KEY="fake-local-only", SUPABASE_PRIVATE_BUCKET="contracts",
        VERIFICATION_PRIVATE_BUCKET="demo-verification", LISTING_MEDIA_PRIVATE_BUCKET="demo-media",
    ).items():
        monkeypatch.setenv(key, value)


@pytest.mark.parametrize("url", [
    "https://project.supabase.co", "http://127.0.0.1:54321", "http://user:password@127.0.0.1:55321",
    "http://127.0.0.1:55321/private", "http://127.0.0.1:55321?secret=fake",
])
def test_cli_rejects_nonmatching_target_before_sdk(local_env, monkeypatch, url):
    monkeypatch.setenv("SUPABASE_URL", url)
    with pytest.raises(ValueError):
        cli.local_configuration(55321)


def test_cli_apply_requires_explicit_quiescence_before_configuration(monkeypatch):
    monkeypatch.setattr("sys.argv", ["recovery", "--expected-port", "55321", "--apply"])
    monkeypatch.setattr(cli, "local_configuration", lambda _: pytest.fail("No configuration"))
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2


def test_cli_dry_run_cannot_claim_or_remove(local_env, monkeypatch, capsys):
    import supabase

    from app.repositories.reviews import ReviewRepository

    monkeypatch.setattr("sys.argv", ["recovery", "--expected-port", "55321"])
    monkeypatch.setattr(supabase, "create_client", lambda *a, **kw: object())

    def preview(self, name, **params):
        assert name == "list_upload_recovery_candidates"
        return [{"kind": "contract", "file_id": str(uuid4())}]

    monkeypatch.setattr(ReviewRepository, "rpc", preview)
    monkeypatch.setattr(cli, "UploadRecovery", lambda *a: pytest.fail("No mutations"))
    assert cli.main() == 0
    assert "candidates=1" in capsys.readouterr().out


def test_cli_safe_error_does_not_echo_configuration_or_raw_exception(local_env, monkeypatch, capsys):
    import supabase

    monkeypatch.setattr("sys.argv", ["recovery", "--expected-port", "55321"])

    def fail(*a, **kw):
        raise RuntimeError("private-error-containing-fake-key")

    monkeypatch.setattr(supabase, "create_client", fail)
    assert cli.main() == 1
    output = capsys.readouterr().out
    assert "private-error" not in output and "fake-local-only" not in output
