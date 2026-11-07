"""Offline: safe diagnostics, port preflight and orphan-cleanup guards of the local MVP stack. No Docker, no network."""

import json
import socket
import subprocess
from types import SimpleNamespace

import pytest

from scripts import local_mvp_stack as stack_module
from scripts.local_mvp_stack import LocalMvpStack, LocalStackError, busy_ports, redact

JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.c2lnbmF0dXJlLXZhbHVl"


def test_redact_removes_keys_tokens_urls_and_long_opaque_strings():
    text = (f"key {JWT} sb_secret_abcDEF123 AIzaSyA1234567890abcdefghijklmnop postgresql://postgres:pw@127.0.0.1:55322/postgres "
            "Authorization: Bearer abc.def password=hunter2 " + "x" * 60 + " port 55321 is already allocated")
    cleaned = redact(text)
    for secret in (JWT, "sb_secret_abcDEF123", "AIzaSy", "postgres:pw", "abc.def", "hunter2", "x" * 60):
        assert secret not in cleaned
    assert "port 55321 is already allocated" in cleaned  # the useful, harmless part survives


def test_a_failed_command_records_stage_exit_code_and_only_redacted_stderr(monkeypatch, tmp_path):
    stack = LocalMvpStack(tmp_path)
    stack.stage = "supabase_start"
    result = SimpleNamespace(returncode=1, stdout=f"ANON_KEY={JWT}", stderr=f"error: bind: address already in use\nSERVICE_ROLE_KEY: {JWT}")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: result)
    with pytest.raises(LocalStackError, match="local_command_failed"):
        stack.run(["supabase", "start", "--workdir", str(tmp_path)])
    failure = stack.last_failure
    assert failure["stage"] == "supabase_start" and failure["exit_code"] == 1 and failure["command"] == "supabase start"
    text = json.dumps(failure)
    assert JWT not in text and "ANON_KEY" not in text and "address already in use" in text


def test_busy_ports_sees_a_listener_and_ignores_free_ports():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert busy_ports((port,)) == [port]
    assert busy_ports((port,)) == []


def test_start_stops_before_creating_anything_when_the_ports_are_taken(monkeypatch, tmp_path):
    stack = LocalMvpStack(tmp_path)
    monkeypatch.setattr(stack, "run", lambda args, **kw: stack_module.ENDPOINT if "inspect" in args else "29")
    monkeypatch.setattr(stack, "docker", lambda *a, **k: "supabase_db_safenest-mvp-http-0123456789ab\n" if "ps" in a else "29")
    monkeypatch.setattr(stack_module, "busy_ports", lambda ports=stack_module.PORTS: [55321])
    with pytest.raises(LocalStackError, match="ports_in_use"):
        stack.start()
    assert stack.last_failure["busy_ports"] == [55321]
    assert stack.last_failure["earlier_stacks_of_this_runner"] == ["safenest-mvp-http-0123456789ab"]
    assert not stack.root.exists() and not stack.started


@pytest.mark.parametrize("project", ["safenest-db-local-test", "supabase", "safenest-mvp-http-XYZ", "../x", "safenest-mvp-http-0123456789ab"])
def test_orphan_cleanup_refuses_anything_that_is_not_provably_this_runners(tmp_path, project):
    stack = LocalMvpStack(tmp_path)  # no directory exists for any of these names
    with pytest.raises(LocalStackError, match="orphan_not_provably_ours"):
        stack.cleanup_orphan(project)


def test_orphan_cleanup_refuses_a_directory_whose_config_names_another_project(tmp_path):
    stack = LocalMvpStack(tmp_path)
    other = tmp_path / "tmp" / "safenest-mvp-http-0123456789ab" / "supabase"
    other.mkdir(parents=True)
    (other / "config.toml").write_text('project_id = "something-else"\n', encoding="utf-8")
    with pytest.raises(LocalStackError, match="orphan_not_provably_ours"):
        stack.cleanup_orphan("safenest-mvp-http-0123456789ab")
    assert other.exists()
