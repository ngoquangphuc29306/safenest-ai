"""CLI safety gates: SDK/worker are mocked, no login, cloud reads or writes."""

from types import SimpleNamespace

from app.core.review_config import ReviewSettings
from scripts import run_contract_worker


def test_disabled_worker_never_constructs_sdk(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["worker", "--allow-demo"])
    monkeypatch.setattr(run_contract_worker.ReviewSettings, "from_env", lambda: ReviewSettings())

    def forbidden(*args, **kwargs):
        raise AssertionError("SDK must not be created")

    monkeypatch.setattr(run_contract_worker, "create_client", forbidden)
    assert run_contract_worker.main() == 2
    assert "disabled" in capsys.readouterr().out


def test_invalid_factory_has_safe_error_without_importing_outside_namespace(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["worker", "--allow-real-ai"])
    monkeypatch.setenv("AI_ADAPTER_FACTORY", "os:private-provider-error")
    assert run_contract_worker.main() == 1
    assert "private-provider-error" not in capsys.readouterr().out


def test_explicit_mock_worker_can_loop_and_stop_without_remote_io(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(tmp_path / "safenest-ai-workspaces"))
    monkeypatch.setattr("sys.argv", ["worker", "--allow-demo", "--loop", "--poll-seconds", "1"])
    monkeypatch.setenv("APP_ENV", "development")
    settings = ReviewSettings(
        enabled=True,
        corpus_version="demo",
        ip_requests=1,
        ip_window_seconds=60,
        user_requests=1,
        user_window_seconds=60,
    )
    monkeypatch.setattr(run_contract_worker.ReviewSettings, "from_env", lambda: settings)
    monkeypatch.setattr(
        run_contract_worker,
        "get_supabase_settings",
        lambda: SimpleNamespace(
            is_configured=True,
            url="http://127.0.0.1:54321",
            service_role_key="fake-service-key",
        ),
    )
    monkeypatch.setattr(run_contract_worker, "create_client", lambda *args, **kwargs: object())
    calls = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            pass

        def review_once(self):
            calls.append("review")
            if calls.count("review") == 2:
                raise KeyboardInterrupt
            return False

        def deletion_once(self):
            calls.append("deletion")
            return False

    class FakeIdle:
        def wait(self, interval):
            assert interval == 1
            calls.append("wait")

    monkeypatch.setattr(run_contract_worker, "ContractWorker", FakeWorker)
    monkeypatch.setattr(run_contract_worker, "Event", FakeIdle)
    assert run_contract_worker.main() == 0
    assert calls == ["review", "deletion", "wait", "review"]
    assert "leases" in capsys.readouterr().out


def test_mock_worker_refuses_cloud_target_before_sdk(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["worker", "--allow-demo"])
    monkeypatch.setenv("APP_ENV", "development")
    settings = ReviewSettings(
        enabled=True,
        corpus_version="demo",
        ip_requests=1,
        ip_window_seconds=60,
        user_requests=1,
        user_window_seconds=60,
    )
    monkeypatch.setattr(run_contract_worker.ReviewSettings, "from_env", lambda: settings)
    monkeypatch.setattr(
        run_contract_worker,
        "get_supabase_settings",
        lambda: SimpleNamespace(
            is_configured=True,
            url="https://example.supabase.co",
            service_role_key="fake-service-key",
        ),
    )

    def forbidden(*a, **kw):
        raise AssertionError("No SDK or cloud call permitted")

    monkeypatch.setattr(run_contract_worker, "create_client", forbidden)
    assert run_contract_worker.main() == 2
    assert "loopback" in capsys.readouterr().out


def test_worker_error_reports_safe_classification_without_private_path(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["worker", "--allow-demo"])

    def fail():
        raise PermissionError("private-sensitive-path")

    monkeypatch.setattr(run_contract_worker.ReviewSettings, "from_env", fail)
    assert run_contract_worker.main() == 1
    output = capsys.readouterr().out
    assert "exception_type=PermissionError" in output and "phase=configuration" in output
    assert "private-sensitive-path" not in output
