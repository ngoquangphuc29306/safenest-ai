"""Phase III-H5-B.1a: the pinned snapshot runner, the catalog snapshot SQL and the local HTTP verifier are local-only and read-only.

Offline: string/JSON logic and static reads; nothing here starts Docker, connects to a database or reaches a network.
"""

import re
from pathlib import Path

import pytest

from scripts import h5b1_run_snapshot as runner
from scripts import h5b1a_local_http_verification as http_check
from scripts.h43_postgrest_timeout_experiment import NotLocal

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
SNAPSHOT = (MIGRATIONS / "drafts/tests/h5b1a_catalog_snapshot_readonly.sql").read_text(encoding="utf-8")
INVARIANTS = (MIGRATIONS / "drafts/tests/h5b0_corpus_invariants_readonly.sql").read_text(encoding="utf-8")


def test_the_runner_pins_a_read_only_role_and_the_search_path_before_any_snapshot_sql():
    text = runner.build_input("SELECT 1;")
    assert text.startswith("SET ROLE supabase_read_only_user;") and 'SET search_path TO "$user", public;' in text
    assert "SET default_transaction_read_only = on;" in text and text.index("SHOW search_path;") < text.index("SELECT 1;")


def test_a_result_is_refused_unless_the_server_confirms_the_pinned_search_path():
    assert runner.parse_output('"$user", public\n{"a": 1}\n') == {"a": 1}
    for bad in ('"$user", public, auth, extensions\n{"a": 1}', "public\n{}", '"$user", public\n', '"$user", public\nnot json'):
        with pytest.raises(runner.SnapshotError):
            runner.parse_output(bad)


def test_the_runner_only_talks_to_the_restore_container(tmp_path):
    sql = tmp_path / "s.sql"
    sql.write_text("SELECT 1;", encoding="utf-8")
    for container in ("supabase_db_safenest-db-local-test", "prod-db", "h5b1-restore-db; rm -rf /"):
        with pytest.raises(runner.SnapshotError):
            runner.run(sql, container)
    assert runner.main([]) == 2 and runner.main([str(sql), "--container", "x"]) == 2


def test_the_catalog_snapshot_is_one_select_that_reads_metadata_and_hashes_only():
    body = re.sub(r"--[^\n]*", "", SNAPSHOT)
    statements = [s for s in body.split(";") if s.strip()]
    assert len(statements) == 1 and statements[0].strip().upper().startswith("SELECT")
    assert not re.search(r"\b(insert|update|delete|create|alter|drop|grant|revoke|truncate|pg_sleep|set_config|copy)\b",
                         re.sub(r"'[^']*'", "''", body), re.I)
    # No raw vectors or chunk text are selected: every payload/embedding reference sits inside md5(string_agg(...)).
    for column in ("embedding::text", "payload::text"):
        for use in re.finditer(re.escape(column), body):
            assert "md5(" in body[max(0, use.start() - 200):use.start()]
    # Covers what the task asks to compare before and after.
    for key in ("legal_read_rpc_proconfig", "functions_structure_fp", "tables_fp", "indexes_fp", "constraints_fp", "roles_fp",
                "migration_history_fp", "vector_fp", "corpus_counts", "default_acl_fp", "legal_read_rpc_access"):
        assert f"'{key}'" in SNAPSHOT, key


def test_the_invariants_script_is_unchanged_in_meaning_and_still_a_single_read_only_select():
    assert INVARIANTS.count("SELECT jsonb_build_object(") == 1 and "INSERT" not in INVARIANTS.upper()


def test_the_http_verifier_expects_3_seconds_only_after_0018_and_8_seconds_otherwise():
    assert http_check.EXPECTED_CANCEL == {"pre": 8.0, "rolled_back": 8.0, "applied": 3.0}
    assert http_check.CONTAINER == "h5b1-restore-db" and http_check.main([]) == 2 and http_check.main(["post"]) == 2


def test_the_http_verifier_refuses_anything_that_is_not_the_restored_corpus(monkeypatch):
    for answer in ("100,0,1", "5548,2,1", "5548,0,0"):
        monkeypatch.setattr(http_check, "psql", lambda sql, answer=answer: answer)
        with pytest.raises(NotLocal):
            http_check.require_restore()
    monkeypatch.setattr(http_check, "psql", lambda sql: "5548,0,1")
    http_check.require_restore()


def test_percentiles_use_the_nearest_rank_method():
    assert http_check.percentile([5, 1, 3, 2, 4], 95) == 5 and http_check.percentile(list(range(1, 101)), 95) == 95
