"""Synthetic sentinels; actual isolated children, never real credentials/providers."""

import multiprocessing
import os
import subprocess
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter
from app.workers.ai_child_entrypoint import child_environment, isolate_process
from app.workers.bounded_ai import BoundedAdapter
from app.workers.review_deadlines import ReviewDeadline

SECRET_NAMES = (
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_URL",
    "DATABASE_URL",
    "JWT_SECRET",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "AZURE_CLIENT_SECRET",
    "CUSTOM_SECRET_SENTINEL",
    "HTTP_PROXY",
    "PYTHONPATH",
)
# Evaluated during fresh app import, before analyze() and its workspace setup.
IMPORTED_SECRET_NAMES = tuple(name for name in SECRET_NAMES if name in os.environ)
IMPORTED_DOTENV_DISABLED = os.environ.get("PYTHON_DOTENV_DISABLED")


class InspectEnvironmentAdapter(MockAIAdapter):
    def analyze(self, context, *, regeneration=False):
        assert IMPORTED_SECRET_NAMES == ()
        assert IMPORTED_DOTENV_DISABLED == "1"
        assert not any(name in os.environ for name in SECRET_NAMES)
        import dotenv

        def unexpected_read(*args, **kwargs):
            raise AssertionError("dotenv tried to read a file")

        dotenv.main.find_dotenv = unexpected_read
        dotenv.main.DotEnv.dict = unexpected_read
        assert dotenv.load_dotenv() is False
        return super().analyze(context, regeneration=regeneration)


def context():
    return AnalysisContext(uuid4(), uuid4(), "demo", b"[DEMO]", "image/jpeg", 15)


def test_child_has_no_ambient_secrets_at_import_and_never_loads_dotenv(
    monkeypatch, tmp_path, capfd
):
    for name in SECRET_NAMES:
        monkeypatch.setenv(name, "B4_B1_SYNTHETIC_SENTINEL")
    # Parent setting cannot re-enable child dotenv, user-site imports or proxy lookup.
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    result = BoundedAdapter(InspectEnvironmentAdapter(), workspace_root=tmp_path / "owned").analyze(
        context()
    )
    assert result.candidate["findings"] == []
    assert "B4_B1_SYNTHETIC_SENTINEL" not in "".join(capfd.readouterr())
    assert all(os.environ[name] == "B4_B1_SYNTHETIC_SENTINEL" for name in SECRET_NAMES)


def test_environment_is_allowlisted_not_a_blacklist(monkeypatch, tmp_path):
    monkeypatch.setenv("NEVER_HEARD_OF_SECRET", "synthetic-only")
    env = child_environment(tmp_path)
    assert "NEVER_HEARD_OF_SECRET" not in env
    assert env["PYTHON_DOTENV_DISABLED"] == "1"
    assert not any(name in env for name in SECRET_NAMES)
    assert env["TMP"] == str(tmp_path)


def test_process_creation_failure_does_not_leave_a_child_or_workspace(monkeypatch, tmp_path):
    import app.workers.ai_child_entrypoint as bootstrap

    before = {p.pid for p in multiprocessing.active_children()}
    original = bootstrap.subprocess.Popen

    def fail_ai_only(args, **kwargs):
        if any(str(part).endswith("ai_child_entrypoint.py") for part in args):
            assert kwargs["env"]["PYTHON_DOTENV_DISABLED"] == "1"
            raise OSError("synthetic bootstrap failure")
        return original(args, **kwargs)

    monkeypatch.setattr(bootstrap.subprocess, "Popen", fail_ai_only)
    with pytest.raises(OSError):
        BoundedAdapter(MockAIAdapter(), workspace_root=tmp_path / "owned").analyze(context())
    assert {p.pid for p in multiprocessing.active_children()} == before
    assert not [p for p in (tmp_path / "owned").iterdir() if p.is_dir()]


def test_child_arguments_contain_only_bootstrap_and_os_handles(monkeypatch, tmp_path):
    import app.workers.ai_child_entrypoint as bootstrap

    original = subprocess.Popen
    observed = []

    def capture(args, **kwargs):
        if any(str(part).endswith("ai_child_entrypoint.py") for part in args):
            observed.append((tuple(args), dict(kwargs["env"])))
            assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        return original(args, **kwargs)

    monkeypatch.setattr(bootstrap.subprocess, "Popen", capture)
    BoundedAdapter(MockAIAdapter(), workspace_root=tmp_path / "owned").analyze(context())
    assert len(observed) == 1
    args, env = observed[0]
    assert "-I" in args and "-B" in args and len(args) == 5
    assert not any("SENTINEL" in part for part in args)
    assert not any(name in env for name in SECRET_NAMES)


def test_non_spawn_process_fails_closed(tmp_path):
    with pytest.raises(ValueError):
        isolate_process(Mock(_start_method="fork"), tmp_path, 1)


def test_expired_bootstrap_budget_refuses_process_creation(monkeypatch, tmp_path):
    import app.workers.ai_child_entrypoint as bootstrap

    clock = [0.0]
    monkeypatch.setattr(bootstrap.time, "monotonic", lambda: clock[0])
    process = multiprocessing.get_context("spawn").Process(target=context)
    isolate_process(process, tmp_path, 2)
    assert process._startup_deadline == 2
    clock[0] = 3  # time spent preparing/serializing must not restart the startup budget
    create = Mock(side_effect=AssertionError("expired bootstrap must not start a process"))
    monkeypatch.setattr(bootstrap.subprocess, "Popen", create)
    with pytest.raises(TimeoutError, match="bootstrap deadline"):
        process.start()
    create.assert_not_called()
    assert process.pid is None


def test_shared_session_deadline_cannot_restart_for_regeneration(tmp_path):
    clock = [0.0]
    deadline = ReviewDeadline.start(
        180, finalization_reserve=10, cleanup_reserve=15, safety_margin=5, clock=lambda: clock[0]
    )
    bounded = BoundedAdapter(MockAIAdapter(), workspace_root=tmp_path / "owned")
    with bounded.session(context(), deadline=deadline) as session:
        assert session.deadline is deadline
        clock[0] = 150
        with pytest.raises(TimeoutError):
            session.analyze(session.context, regeneration=True)
    assert not [p for p in (tmp_path / "owned").iterdir() if p.is_dir()]
