"""T11: static contract of migration 0019, its rollback and smoke. Reads files only; behaviour runs in the disposable stack."""

import re
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
NAME = "0019_review_report_schema_v1_1"
SQL = (MIGRATIONS / f"{NAME}.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
ROLLBACK = (MIGRATIONS / "rollbacks" / f"{NAME}_rollback.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
SMOKE = (MIGRATIONS / "tests" / f"{NAME}_smoke.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
OLD = "public.create_contract_review(uuid,uuid,text,text,text,integer)"
NEW = "public.create_contract_review(uuid,uuid,text,text,text,integer,text)"


def top_level(sql):
    """Statements outside dollar-quoted bodies, without comments."""
    no_bodies = re.sub(r"\$\$.*?\$\$", "$$ $$", sql, flags=re.S)
    return re.sub(r"--[^\n]*", "", no_bodies)


def body(sql, header):
    start = sql.index(header)
    return sql[start:sql.index("$$;", start) + 3]


def test_one_transaction_with_a_lock_timeout_and_prerequisite_guards():
    assert SQL.lstrip().startswith("--") and "\nBEGIN;\n" in SQL and SQL.rstrip().endswith("COMMIT;")
    assert "SET LOCAL lock_timeout" in SQL
    for needed in ("public.contract_reviews", OLD, "public.claim_review_job_v2(uuid,integer)",
                   "safenest_private.claim_review_job_v2_pre_0014(uuid,integer)"):
        assert needed in SQL


def test_never_destructive():
    for text in (top_level(SQL), top_level(ROLLBACK)):
        assert not re.search(r"\bCASCADE\b|\bDROP\s+TABLE\b|\bDROP\s+COLUMN\b|\bTRUNCATE\b|\bDELETE\s+FROM\b|\bUPDATE\s+public\.",
                             text, re.I)


def test_old_signature_dropped_and_one_new_signature_with_a_default():
    assert f"DROP FUNCTION {OLD};" in SQL
    create = body(SQL, "CREATE FUNCTION public.create_contract_review(")
    assert "p_schema_version text DEFAULT '1.0'" in create
    assert "SECURITY DEFINER SET search_path=''" in create
    assert "p_schema_version NOT IN ('1.0','1.1')" in create and "ERRCODE='22023'" in create
    assert "VALUES (p_contract_id,p_actor_id,p_schema_version,p_corpus_version)" in create


def test_service_role_only_execute_is_reasserted():
    for signature in (NEW, "public.claim_review_job_v2(uuid,integer)"):
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC,anon,authenticated,service_role;" in SQL
        assert f"GRANT EXECUTE ON FUNCTION {signature} TO service_role;" in SQL


def test_claim_wrapper_keeps_its_0014_body_and_adds_the_review_schema_version():
    wrapper = body(SQL, "CREATE OR REPLACE FUNCTION public.claim_review_job_v2(")
    original = body((MIGRATIONS / "0014_review_provenance.sql").read_text(encoding="utf-8").replace("\r\n", "\n"),
                    "CREATE FUNCTION public.claim_review_job_v2(")
    expected = original.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION").replace(
        "RETURN task||jsonb_build_object('run_id',run_id);",
        "RETURN task||jsonb_build_object('run_id',run_id,'schema_version',\n"
        "        (SELECT r.schema_version FROM public.contract_reviews r WHERE r.id=(task->>'review_id')::uuid));")
    assert wrapper == expected


def test_constraints_widened_by_looked_up_name_and_coverage_required_for_1_1():
    assert "pg_constraint" in SQL and "contype='c'" in SQL
    assert "CHECK (schema_version IN ('1.0','1.1'))" in SQL
    # NULL-safe: a missing coverage key makes jsonb_typeof NULL, and a CHECK that evaluates to NULL passes.
    assert ("CHECK (schema_version='1.0' OR result_json IS NULL OR coalesce(jsonb_typeof(result_json->'coverage')='object',false))"
            in SQL)


def test_provenance_and_digest_are_untouched():
    for name in ("finish_review_job", "canonical_review_json", "record_review_component_event", "review_response"):
        assert not re.search(rf"(?:FUNCTION|ALTER\s+TABLE)\s+[\w.]*{name}\b", SQL)  # never redefined or altered


def test_rollback_refuses_while_v1_1_rows_exist_and_restores_the_0005_function():
    assert "schema_version='1.1'" in ROLLBACK and "ERRCODE='55000'" in ROLLBACK
    assert f"DROP FUNCTION {NEW};" in ROLLBACK
    original = body((MIGRATIONS / "0005_contract_review_lifecycle.sql").read_text(encoding="utf-8").replace("\r\n", "\n"),
                    "CREATE FUNCTION public.create_contract_review(")
    assert original in ROLLBACK
    assert f"GRANT EXECUTE ON FUNCTION {OLD} TO service_role;" in ROLLBACK


def test_smoke_runs_only_in_a_disposable_database_and_rolls_back():
    assert "safenest.test_environment" in SMOKE and "safenest_mvp_validation_" in SMOKE
    assert SMOKE.rstrip().endswith("ROLLBACK;")
