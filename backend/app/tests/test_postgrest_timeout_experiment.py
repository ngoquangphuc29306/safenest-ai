"""Phase III-H4.3: the local PostgREST timeout experiment can only talk to loopback and its SQL touches nothing real.

Offline: httpx MockTransport and static reads of the SQL files; no database, no PostgREST, no network.
"""

import re
from pathlib import Path

import httpx
import pytest

from scripts import h43_postgrest_timeout_experiment as experiment

TESTS_SQL = Path(__file__).resolve().parents[2] / "migrations/drafts/tests"
SETUP = (TESTS_SQL / "h43_postgrest_timeout_setup.sql").read_text(encoding="utf-8")
TEARDOWN = (TESTS_SQL / "h43_postgrest_timeout_teardown.sql").read_text(encoding="utf-8")
FIXTURE = (TESTS_SQL / "h43_legal_fixture_setup.sql").read_text(encoding="utf-8")
FIXTURE_TEARDOWN = (TESTS_SQL / "h43_legal_fixture_teardown.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:54321/rest/v1", "http://localhost:54321/rest/v1/", "http://[::1]:54321/rest/v1"])
def test_loopback_urls_are_accepted(url):
    assert experiment.local_base_url(url).startswith("http://")


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:54321/rest/v1", "http://abcdefgh.supabase.co/rest/v1", "http://10.0.0.5:54321/rest/v1",
    "http://user:pw@127.0.0.1:54321/rest/v1", "http://127.0.0.1.evil.example/rest/v1", "ftp://localhost/x"])
def test_anything_that_is_not_plain_http_loopback_is_refused(url):
    with pytest.raises(experiment.NotLocal):
        experiment.local_base_url(url)


def test_the_environment_override_is_validated_too(monkeypatch):
    monkeypatch.setenv("H43_LOCAL_REST_URL", "http://project.supabase.co/rest/v1")
    with pytest.raises(experiment.NotLocal):
        experiment.local_base_url()


def test_no_token_means_nothing_is_run(monkeypatch):
    monkeypatch.delenv("H43_LOCAL_JWT", raising=False)
    with pytest.raises(SystemExit):
        experiment.make_client()
    assert experiment.main(["something-else"]) == 2


def test_a_server_side_cancel_and_a_client_side_timeout_are_reported_differently():
    def handler(request):
        if request.url.path.endswith("h43_sleep_fnset"):
            return httpx.Response(500, json={"code": "57014", "message": "canceling statement due to statement timeout"})
        raise httpx.ReadTimeout("slow")

    with httpx.Client(base_url="http://127.0.0.1:1", transport=httpx.MockTransport(handler),
                      headers={"Authorization": "Bearer SECRET-TOKEN"}) as client:
        server = experiment.call(client, "h43_sleep_fnset")
        client_side = experiment.call(client, "h43_sleep_plain")
    assert server["code"] == "57014" and server["http"] == 500 and "client_timeout" not in server
    assert client_side["client_timeout"] == "ReadTimeout" and "code" not in client_side and "http" not in client_side
    assert "SECRET-TOKEN" not in repr((server, client_side))


def test_the_setup_creates_only_synthetic_objects_and_never_touches_roles_or_real_legal_rag_functions():
    created = re.findall(r"create (?:function|schema|table) ([\w.]+)", SETUP)
    assert created and all(re.match(r"(public\.h43_|h43)", name) for name in created), created
    assert "alter role" not in SETUP.lower() and "alter function" not in SETUP.lower()
    # Path scoping: only named RPC routes get a timeout; every other path keeps the value it already had.
    assert "else current_setting('statement_timeout') end" in SETUP
    assert "set_config('statement_timeout'" in SETUP and ", true);" in SETUP  # transaction-local, never session-level
    assert set(re.findall(r"when '/rpc/(\w+)'", SETUP)) >= {
        "legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup"}


def test_the_teardowns_remove_only_what_the_experiments_created():
    assert "reset pgrst.db_pre_request" in TEARDOWN and "drop schema if exists h43 cascade" in TEARDOWN
    assert not re.search(r"drop (table|function|schema)\s+(if exists\s+)?(public\.)?legal_rag", TEARDOWN)
    assert "H43-DOC" in FIXTURE and "H43-DOC" in FIXTURE_TEARDOWN
    for statement in re.findall(r"delete from [\w.]+ where [^;]+;", FIXTURE_TEARDOWN):
        assert "repeat('a', 64)" in statement and ("H43-DOC" in statement or "synthetic" in statement), statement
    assert "truncate" not in (FIXTURE_TEARDOWN + TEARDOWN).lower()
