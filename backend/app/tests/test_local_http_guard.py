"""Only harness validation, no Docker/CLI/network calls in default pytest."""

import json
import tomllib
from types import SimpleNamespace

import pytest

from scripts.local_amenities_upgrade import run_upgrade_checks, sql
from scripts.local_mvp_stack import (
    ENDPOINT,
    LocalMvpStack,
    LocalStackError,
    clean_environment,
    configure_local_project,
)

PROJECT = "safenest-mvp-http-0123456789ab"
TEMPLATE = 'project_id="old"\n' + "".join(
    f"[{name}]\n" + body + "\n"
    for name, body in {
        "api": "port=1",
        "db": "port=2\nshadow_port=3",
        "studio": "enabled=true\nport=4",
        "local_smtp": "enabled=true\nport=5",
        "db.pooler": "enabled=true\nport=6",
        "analytics": "enabled=true\nport=7",
        "edge_runtime": "enabled=true",
        "realtime": "enabled=true",
        "db.seed": "enabled=true",
    }.items()
)


def test_configuration_is_new_local_project_with_separate_ports():
    result = tomllib.loads(configure_local_project(TEMPLATE, PROJECT))
    assert (
        result["project_id"] == PROJECT
        and result["api"]["port"] == 55321
        and result["db"]["port"] == 55322
    )
    assert result["db"]["seed"]["enabled"] is False and result["analytics"]["enabled"] is False


@pytest.mark.parametrize(
    "project", ["safenest-vector-scratch", "../project", "production", "safenest-mvp-http-evil"]
)
def test_existing_or_uncontrolled_project_is_rejected(project):
    with pytest.raises(LocalStackError):
        configure_local_project(TEMPLATE, project)


def test_missing_config_section_stops_instead_of_using_default_ports():
    with pytest.raises(LocalStackError):
        configure_local_project('project_id="old"', PROJECT)


def test_parent_cloud_config_not_inherited(monkeypatch):
    for key in (
        "SUPABASE_URL",
        "SUPABASE_ACCESS_TOKEN",
        "GEMINI_API_KEY",
        "AI_ADAPTER_FACTORY",
        "AI_WORKSPACE_ROOT",
    ):
        monkeypatch.setenv(key, "fake-parent-setting")
    result = clean_environment()
    assert all(
        key not in result
        for key in (
            "SUPABASE_URL",
            "SUPABASE_ACCESS_TOKEN",
            "GEMINI_API_KEY",
            "AI_ADAPTER_FACTORY",
            "AI_WORKSPACE_ROOT",
        )
    )
    assert result["DOCKER_HOST"] == ENDPOINT and result["PYTHON_DOTENV_DISABLED"] == "1"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.supabase.co",
        "http://127.0.0.1:54321",
        "http://user:password@127.0.0.1:55321",
        "http://remote.example:55321",
    ],
)
def test_status_cannot_redirect_http_validation_to_cloud_or_other_project(
    monkeypatch, tmp_path, url
):
    stack = LocalMvpStack(tmp_path)
    monkeypatch.setattr(
        stack,
        "run",
        lambda *a, **kw: json.dumps(
            {"API_URL": url, "ANON_KEY": "fake-anon", "SERVICE_ROLE_KEY": "fake-service"}
        ),
    )
    with pytest.raises(LocalStackError):
        stack.credentials()


def test_external_cleanup_path_is_refused_without_deletion(tmp_path):
    stack = LocalMvpStack(tmp_path / "backend")
    stack.root = tmp_path / "unrelated"
    stack.root.mkdir()
    (stack.root / "keep.txt").write_text("[DEMO]", encoding="utf-8")
    with pytest.raises(LocalStackError):
        stack.close()
    assert (stack.root / "keep.txt").exists()


def test_missing_engine_fails_before_creating_any_project_directory(tmp_path, monkeypatch):
    stack = LocalMvpStack(tmp_path)
    monkeypatch.setattr(stack, "run", lambda *args, **kw: ENDPOINT)
    def unavailable(*args, **kw):
        raise LocalStackError("local_command_failed")
    monkeypatch.setattr(stack, "docker", unavailable)
    with pytest.raises(LocalStackError, match="local_engine_unavailable"):
        stack.start()
    assert not stack.root.exists() and not stack.started


@pytest.mark.parametrize("database", [
    "postgres", "production", "safenest-vector-scratch", "safenest_mvp_validation_existing",
    "https://example.supabase.co", "safenest_mvp_validation_bad';DROP DATABASE postgres;--",
])
def test_amenities_upgrade_refuses_foreign_database_before_docker(database):
    calls = []

    def unexpected(*args, **kwargs):
        calls.append(args)
        raise AssertionError("Docker must not run for a rejected database name")

    stack = SimpleNamespace(docker=unexpected, db_container="unused")
    with pytest.raises(ValueError):
        sql(stack, database, "SELECT 1")
    assert not calls


def test_amenities_upgrade_requires_started_owned_stack_before_ddl():
    with pytest.raises(ValueError, match="owned running local stack"):
        run_upgrade_checks(SimpleNamespace(started=False), [])
