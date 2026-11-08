"""Phase III-H4.4: contracts of migration 0018 (Legal RAG read timeout), its rollback, its smoke and the HTTP verifier.

Static reads of SQL files and the verifier's guards only; nothing here executes SQL or reaches a database or PostgREST.
The real effect (cancellation at 3 s with SQLSTATE 57014 over HTTP, rollback restoring the exact catalog) was measured on a
disposable LOCAL stack and is recorded in docs/backend/AI_INTEGRATION_PHASE3H4_4_FINAL_LOCAL_SAFETY_GATE.md.
"""

import re
from pathlib import Path

import pytest

from app.integrations.ai.legal_rag_parent import LegalRagDatabaseSettings, LegalRagRetrievalSettings
from scripts import h44_real_rpc_timeout_verification as verifier
from scripts.h43_postgrest_timeout_experiment import NotLocal

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


def text(path):
    return (MIGRATIONS / path).read_text(encoding="utf-8").replace("\r\n", "\n")


UP = text("0018_legal_rag_read_statement_timeout.sql")
DOWN = text("rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql")
SMOKE = text("tests/0018_legal_rag_read_statement_timeout_smoke.sql")
CREATE_SQL = text("0015_legal_rag_storage.sql") + text("0016_legal_rag_lexical_search.sql")
FUNCTIONS = ("legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup")


def declared_types(function):
    body = re.search(r"CREATE FUNCTION public\." + function + r"\((.*?)\)\s*RETURNS", CREATE_SQL, re.S).group(1)
    params = re.split(r",\s*(?=p_)", body)
    return [re.sub(r"\s+", " ", re.sub(r"\s+DEFAULT.*$", "", re.sub(r"^\s*p_\w+\s+", "", p), flags=re.S)).strip()
            for p in params]


def code(sql):
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def test_0018_sets_a_3_second_timeout_on_exactly_the_three_read_rpcs_with_their_real_signatures():
    altered = re.findall(r"ALTER FUNCTION public\.(\w+)\(([^)]*)\)\s*SET statement_timeout='(\d+)s'", UP)
    assert [name for name, _, _ in altered] == list(FUNCTIONS) and {seconds for _, _, seconds in altered} == {"3"}
    for name, arguments, _ in altered:
        assert [a.strip() for a in arguments.split(",")] == declared_types(name), name


def test_0018_changes_nothing_but_those_settings_and_checks_it_inside_its_own_transaction():
    sql = code(UP)
    assert sql.strip().startswith("BEGIN;") and sql.strip().endswith("COMMIT;") and "SET LOCAL lock_timeout='5s'" in sql
    assert not re.search(r"\b(ALTER\s+(ROLE|DATABASE|SYSTEM)|CREATE\s+(OR\s+REPLACE\s+)?FUNCTION|DROP|GRANT|REVOKE|INSERT|UPDATE|DELETE|TRUNCATE)\b",
                         sql.replace("CREATE TEMP TABLE", "").replace("ON COMMIT DROP", ""))
    assert sql.count("ALTER FUNCTION") == 3
    # In-transaction guard: bodies, ACL and SECURITY mode are compared before/after, and search_path must survive.
    for needle in ("md5(p.prosrc)", "p.proacl::text", "p.prosecdef", "search_path", "0018 changed more than"):
        assert needle in sql, needle


def test_the_rollback_only_resets_the_timeout_and_restores_the_pre_0018_configuration():
    sql = code(DOWN)
    resets = re.findall(r"ALTER FUNCTION public\.(\w+)\(([^)]*)\)\s*RESET statement_timeout", sql)
    assert [name for name, _ in resets] == list(FUNCTIONS)
    for name, arguments in resets:
        assert [a.strip() for a in arguments.split(",")] == declared_types(name)
    assert sql.count("ALTER FUNCTION") == 3 and sql.strip().startswith("BEGIN;") and sql.strip().endswith("COMMIT;")
    assert not re.search(r"\b(DROP|CREATE|GRANT|REVOKE|INSERT|UPDATE|DELETE|TRUNCATE|ALTER\s+(ROLE|DATABASE))\b", sql)
    assert "search_path" in sql  # the other setting must still be present afterwards


def test_the_smoke_is_read_only_and_covers_other_functions_acl_and_hook_independence():
    sql = code(SMOKE)
    assert not re.search(r"\b(ALTER|CREATE|DROP|INSERT|UPDATE|DELETE|GRANT|REVOKE|TRUNCATE)\b", sql)
    for needle in ("statement_timeout=3s", "other Legal RAG function", "has_function_privilege('anon'", "ACL mismatch",
                   "pgrst.db_pre_request", "SECURITY INVOKER"):
        assert needle in sql, needle


def test_the_chain_is_still_contiguous_with_0018_and_does_not_edit_0014_to_0017():
    numbers = sorted(int(p.name[:4]) for p in MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    assert numbers == list(range(1, numbers[-1] + 1)) and 18 in numbers  # later migrations (0019+) may follow
    assert "legal_rag_" not in text("0017_review_provenance_gemini_identity.sql").split("record_review_component_event")[0]


def test_3_seconds_sits_below_the_client_read_timeout_and_two_attempts_below_the_retrieval_timeout():
    database, retrieval = LegalRagDatabaseSettings(), LegalRagRetrievalSettings()
    assert 3 < database.read_timeout_seconds and 2 * 3 < retrieval.retrieval_timeout_seconds
    assert database.max_attempts * 3 < database.max_total_seconds


# --- the HTTP verifier's guards ----------------------------------------------------------------------------------
def test_the_verifier_only_accepts_a_local_supabase_database_container(monkeypatch):
    monkeypatch.setattr(verifier, "CONTAINER", "prod-db; rm -rf /")
    with pytest.raises(NotLocal):
        verifier.psql("select 1")
    monkeypatch.setattr(verifier, "CONTAINER", "supabase_db_other-project")
    assert re.fullmatch(r"supabase_db_[a-z0-9_-]+", verifier.CONTAINER)


def test_the_verifier_refuses_a_database_with_users_or_storage_objects_or_without_its_fixtures(monkeypatch):
    for answer in ("1,0,1", "0,3,1", "0,0,0"):
        monkeypatch.setattr(verifier, "psql", lambda sql, answer=answer: answer)
        with pytest.raises(NotLocal):
            verifier.require_disposable_local_database()
    monkeypatch.setattr(verifier, "psql", lambda sql: "0,0,1")
    verifier.require_disposable_local_database()


def test_the_verifier_needs_an_explicit_mode_and_builds_requests_for_the_three_rpcs_only():
    assert verifier.main([]) == 2 and verifier.main(["both"]) == 2
    requests = verifier.bodies({"model_id": "synthetic"})
    assert tuple(requests) == verifier.THREE and requests["legal_rag_search"]["p_approximate"] is False
    assert len(requests["legal_rag_search"]["p_query"]) == 768
    summary = verifier._summary({"http": 500, "code": "57014", "ms": 3010, "body": None})
    assert summary == {"http": 500, "code": "57014", "ms": 3010}


def test_the_h44_fixture_teardown_deletes_only_its_own_synthetic_rows():
    teardown = text("drafts/tests/h44_legal_fixture_teardown.sql")
    for statement in re.findall(r"delete from [\w.]+ where [^;]+;", teardown):
        assert ("H44-DOC" in statement or "synthetic" in statement) and "repeat('a', 64)" in statement, statement
    assert "truncate" not in teardown.lower() and "H44-DOC" in text("drafts/tests/h44_legal_fixture_setup.sql")
