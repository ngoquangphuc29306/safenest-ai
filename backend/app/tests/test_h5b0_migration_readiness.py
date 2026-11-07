"""Phase III-H5-B.0: offline contract for the migration files and the read-only invariants script.

Static reads only. Nothing here touches a database; the Cloud values pinned below were OBSERVED through the read-only MCP on
2026-11-05 and a test pass does not prove the Cloud still matches.
"""

import hashlib
import re
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
INVARIANTS = MIGRATIONS / "drafts/tests/h5b0_corpus_invariants_readonly.sql"

SHA256 = {
    "0001_listing_foundation": "5b60bdada7a904868abff9f107ce54aba2a5b5768e58d7862c65d26b5d6cc543",
    "0002_contract_upload": "8fc272b0db90c7aefca08aa8e7ab9ed05f3f5bbe09fcd7ff247efd012d1917d4",
    "0003_contract_extractions": "47337a1caf6f1db79883253808b2f869c0da12e59dc1933d9e6e6bf7838157b0",
    "0004_account_listing_api": "48b28d8b1b6383a94e7e38ca455552bdae62f3f2fed59aa63e3364c591d5585d",
    "0005_contract_review_lifecycle": "cb4e3e7f1d829a9d524bb4b0776c6da27b780a7df7698e0fddc83cb357cbfc84",
    "0006_landlord_verification": "3a7068d2497c35b4f6d49d46e473e6994ff76d4987e7d36197a7f5e4a181e688",
    "0007_listing_media_archive": "d41800d52ce0ad1bd17696bdc7aa2b1697c7aacedf848f11bd4056ef65533645",
    "0008_bounded_listing_reads": "3698a4f7ea655723dbe343fdb4eba1a00f54e43cbbdd135850519814b81b46ad",
    "0009_upload_recovery": "4b481ab1cd0326427a114d31fc04eb9d8d0d860b9eaf73dae067edf5789c3f03",
    "0010_review_execution_barrier": "18f89833bd73a5fbc4e6f7070d8108f1930a8c108cab0c686e4802b516dd7f64",
    "0011_owner_media_identifiers": "3ad715d915ea2eb7dfcb0f93a1e35af28fbf3c4d1dfd824b5ae688aac90a06ec",
    "0012_listing_amenities_limit": "92156469a914e582f1601f207d73e3d7ac16771b9addcf73121bda23e2152a5b",
    "0013_listing_coordinate_validation": "ec92f08802b6cc917fab1850476cef5c8ed0b1f7911dfe23d97cf62d0378deb2",
    "0014_review_provenance": "270cde4c24f28f5da4615e26bd574c330100d306c6f15cea01e94bd64ce83052",
    "0015_legal_rag_storage": "190968344959981a6900216adbfa01417cd6ce130ae5fdfe812adc0dbf42c04c",
    "0016_legal_rag_lexical_search": "cba5dc6a42f4f750c74ff88c2e9fa38104ecd8de8e958c09510686c72036acf1",
    "0017_review_provenance_gemini_identity": "1001ae7bbb60ed0364c528ea2d5f0aa810ddb2cb63f4d003a685e6b26fbd3113",
    "0018_legal_rag_read_statement_timeout": "b3c256f0e7913f23317946eace255b12d6c7557c1690d54438aea051848798a4",
}
# md5 of supabase_migrations.schema_migrations.statements on Cloud = LF-normalised repo file + CRLF (observed, H5-B.0).
CLOUD_HISTORY_MD5 = {
    "0015_legal_rag_storage": "9770d01c3cf743cde1037ac0e2df1eb2",  # recorded there as 0004_legal_rag_storage
    "0016_legal_rag_lexical_search": "80751e9dc3c61038c65f758a4cb6e4e2",  # recorded there as 0005_legal_rag_lexical_search
}
READ_RPC_SIGNATURES = (
    "legal_rag_search(text,jsonb,double precision[],integer,text,text,boolean)",
    "legal_rag_lexical_search(text,jsonb,text,integer,text,text)",
    "legal_rag_exact_lookup(text,jsonb,text,text,text,text,integer)",
)


def _read(name: str) -> str:
    return (MIGRATIONS / f"{name}.sql").read_bytes().decode("utf-8").replace("\r\n", "\n")


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))


def test_every_migration_file_matches_its_pinned_sha256():
    for name, digest in SHA256.items():
        assert hashlib.sha256(_read(name).encode()).hexdigest() == digest, name


def test_cloud_history_for_0015_and_0016_is_the_same_sql_under_an_older_name():
    for name, digest in CLOUD_HISTORY_MD5.items():
        assert hashlib.md5((_read(name) + "\r\n").encode()).hexdigest() == digest, name


def test_legal_rag_0015_refuses_to_run_over_existing_objects_and_0016_0018_never_recreate_them():
    code = _code(_read("0015_legal_rag_storage"))
    assert "legal_rag objects already exist" in code and "pgvector >= 0.8.0 required" in code
    for name in ("0016_legal_rag_lexical_search", "0017_review_provenance_gemini_identity",
                 "0018_legal_rag_read_statement_timeout"):
        text = _code(_read(name)).replace("ON COMMIT DROP", "")  # 0018's TEMP snapshot table is session-local
        for word in ("DROP", "TRUNCATE", "DELETE", "CASCADE", "ALTER ROLE", "ALTER DATABASE", "CREATE TABLE"):
            assert not re.search(r"\b" + word + r"\b", text, re.I), (name, word)
    assert not re.search(r"\b(INSERT|UPDATE)\b(?![^$]*\$\$)", _code(_read("0018_legal_rag_read_statement_timeout")), re.I)


def test_0016_only_adds_indexes_and_two_read_functions_to_the_existing_corpus_tables():
    text = _code(_read("0016_legal_rag_lexical_search"))
    assert text.count("CREATE INDEX") == 3 and text.count("CREATE FUNCTION") == 2  # plain CREATE: a re-run fails closed
    assert not re.search(r"\b(INSERT|UPDATE|ALTER TABLE)\b", text, re.I)


def test_0017_needs_0014_and_replaces_exactly_one_function_without_table_changes():
    text = _code(_read("0017_review_provenance_gemini_identity"))
    assert "Apply 0014 before 0017" in text
    assert re.findall(r"CREATE OR REPLACE FUNCTION ([\w.]+)", text) == ["public.record_review_component_event"]
    assert not re.search(r"\b(ALTER TABLE|CREATE TABLE|CREATE INDEX|ADD CONSTRAINT)\b", text, re.I)


def test_0014_demands_0013_and_a_drained_review_queue_before_taking_its_exclusive_lock_work():
    text = _code(_read("0014_review_provenance"))
    assert "LOCK TABLE public.review_jobs IN ACCESS EXCLUSIVE MODE" in text and "lock_timeout='5s'" in text
    assert "listing_versions_validate_coordinates" in text and "status='running'" in text and "released_at IS NULL" in text


def test_0018_touches_exactly_the_three_read_rpcs_with_a_3s_limit_and_the_rollback_only_resets_it():
    up, down = _code(_read("0018_legal_rag_read_statement_timeout")), _code(
        (MIGRATIONS / "rollbacks/0018_legal_rag_read_statement_timeout_rollback.sql").read_bytes().decode().replace("\r\n", "\n"))
    assert re.findall(r"ALTER FUNCTION public\.(\w+\([^)]*\))\s+SET statement_timeout='3s'", up) == list(READ_RPC_SIGNATURES)
    assert re.findall(r"ALTER FUNCTION public\.(\w+\([^)]*\))\s+RESET statement_timeout", down) == list(READ_RPC_SIGNATURES)


def test_the_cloud_history_names_cannot_collide_in_version_with_repo_files():
    # Cloud history uses 14-digit timestamps; repo files use 4-digit numbers. A CLI that keys on the leading digits would
    # misread them, so H5-B.1 applies files with an explicit runner and never `db push` / `migration repair`.
    assert all(len(v) == 14 for v in ("20261030125815", "20261031131206"))
    assert all(re.fullmatch(r"\d{4}_\w+", n) for n in SHA256)


def test_the_invariants_script_is_a_single_read_only_select_with_the_observed_baseline():
    text = INVARIANTS.read_bytes().decode().replace("\r\n", "\n")
    code = re.sub(r"'[^']*'", "''", _code(text))
    assert code.strip().startswith("SELECT jsonb_build_object(") and code.strip().endswith(";") and code.count(";") == 1
    for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "CREATE", "ALTER", "DROP", "GRANT", "REVOKE", "COPY", "CALL",
                 "DO", "NOTIFY", "VACUUM", "ANALYZE", "EXPLAIN", "pg_sleep", "set_config"):
        assert not re.search(r"\b" + word + r"\b", code), word
    assert "source_text" not in code and "payload" not in code and "SELECT *" not in code.upper()
    for baseline in ("bb5c960d30a6ea3897319811ef73b877", "aa4d96ac164c15b969e88123ac0aa085",
                     "f1c36bb71d0a3b439add2f3a0c6e2b56", "chunks=5548", "emb=5548"):
        assert baseline in text
