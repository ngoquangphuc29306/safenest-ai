"""Phase III-H5-A: the Cloud preflight SQL pack is read-only by construction and its expectations are well formed.

Static reads only. The pack itself was executed once against the disposable LOCAL stack (exit 0, 14/14 function bodies MATCH);
it has NOT been run against any hosted project.
"""

import re
from pathlib import Path

PACK = (Path(__file__).resolve().parents[2] / "migrations/drafts/tests/h5a_cloud_readonly_preflight.sql").read_text(
    encoding="utf-8").replace("\r\n", "\n")
CODE = "\n".join(line for line in PACK.splitlines() if not line.lstrip().startswith("--"))


def test_the_pack_runs_in_a_read_only_transaction_that_always_rolls_back():
    assert CODE.strip().startswith("BEGIN READ ONLY;") and CODE.strip().endswith("ROLLBACK;")
    assert "COMMIT" not in CODE and "SET LOCAL statement_timeout='5s'" in CODE and "SET LOCAL lock_timeout='2s'" in CODE


def test_the_pack_contains_no_write_ddl_probe_or_benchmark_statement():
    forbidden = (r"INSERT", r"UPDATE", r"DELETE", r"TRUNCATE", r"CREATE", r"ALTER", r"DROP", r"GRANT", r"REVOKE", r"COPY",
                 r"CALL", r"DO", r"NOTIFY", r"LISTEN", r"VACUUM", r"ANALYZE", r"EXPLAIN", r"pg_sleep", r"set_config",
                 r"pg_terminate_backend", r"pg_cancel_backend", r"lo_import", r"dblink", r"supabase_vault", r"vault\.")
    statements = re.sub(r"'[^']*'", "''", CODE)  # literals such as has_table_privilege(..., 'INSERT') are arguments, not statements
    for word in forbidden:
        assert not re.search(r"\b" + word + r"\b", statements, re.I), word


def test_the_pack_reads_metadata_and_counts_only_never_row_contents_or_secrets():
    selects = re.findall(r"\bFROM\s+([\w.]+)", CODE, re.I)
    contents = {"auth.users", "storage.objects", "public.contracts", "public.listings", "public.profiles"}
    # auth/storage appear only through pg_stat_all_tables estimates in the WHERE clause, never as a FROM source.
    assert not contents & {s.lower() for s in selects}
    assert "n_live_tup" in CODE and "SELECT *" not in CODE.upper()
    assert "source_text" not in CODE and "payload," not in CODE and "prosrc" in CODE and "md5(p.prosrc)" in CODE
    assert not re.search(r"(?i)service_role_key|jwt|password|secret|postgres(ql)?://", CODE)


def test_the_expected_function_fingerprints_are_complete_and_well_formed():
    rows = re.findall(r"\('(\w+)','([0-9a-f]{32})'\)", PACK)
    names = [name for name, _ in rows]
    assert len(names) == len(set(names)) == 14
    assert {"legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup", "legal_rag_storage_info",
            "record_review_component_event", "claim_review_job_v2", "finish_review_job"} <= set(names)


def test_the_pack_states_that_it_must_not_be_run_before_the_owner_names_a_test_project():
    header = "\n".join(PACK.splitlines()[:8])
    assert "NOT RUN against any hosted project" in header and "Never run against production" in header
    assert "owner" in header and "TEST/STAGING" in header


def test_the_access_gate_probe_is_a_single_table_free_select_with_explicit_pass_criteria():
    probe = (Path(__file__).resolve().parents[2] / "migrations/drafts/tests/h5a1_readonly_access_gate_probe.sql").read_text(
        encoding="utf-8")
    statements = [s for s in re.sub(r"--[^\n]*", "", probe).split(";") if s.strip()]
    assert len(statements) == 1 and statements[0].strip().upper().startswith("SELECT")
    body = statements[0].lower()
    assert "transaction_read_only" in body and "from pg_roles" in body
    assert not re.search(r"\b(insert|update|delete|create|alter|drop|grant|revoke|pg_sleep|set_config)\b", body)
    assert "BLOCKED_READ_ONLY_ACCESS" in probe and "supabase_read_only_user" in probe
