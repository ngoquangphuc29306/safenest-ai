"""Static Python<->SQL parity for migration 0017. Reads files only: it does NOT execute SQL.

Behavioral SQL checks live in migrations/tests/0017_review_provenance_gemini_identity_smoke.sql and need a
disposable local PostgreSQL; passing here proves text/contract parity, not database behavior.
"""

import difflib
import re
from pathlib import Path

from app.integrations.ai.provenance import ComponentMetadata

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
SQL_0014 = (MIGRATIONS / "0014_review_provenance.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
SQL_0017 = (MIGRATIONS / "0017_review_provenance_gemini_identity.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
SIGNATURE = "public.record_review_component_event(p_job_id uuid,p_lease_token uuid,p_event jsonb) RETURNS boolean"


def function_body(sql, keyword):
    start = sql.index(keyword + " " + SIGNATURE)
    return sql[start : sql.index("END $$;", start) + len("END $$;")]


def test_replaces_the_exact_0014_signature_and_attributes():
    old, new = function_body(SQL_0014, "CREATE FUNCTION"), function_body(SQL_0017, "CREATE OR REPLACE FUNCTION")
    assert "LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$" in new
    assert new.splitlines()[1] == old.splitlines()[1]


def test_function_differs_from_0014_only_in_the_approved_lines():
    old = function_body(SQL_0014, "CREATE FUNCTION").splitlines()
    new = function_body(SQL_0017, "CREATE OR REPLACE FUNCTION").splitlines()
    removed = [line[1:] for line in difflib.ndiff(old, new) if line.startswith("- ")]
    assert len(removed) == 4
    allowed = ("CREATE FUNCTION", "'corpus_version','preprocessing_version'", "IF m->>'stage'='embedding' AND (m->>'dimension'",
               "IF m->>'embedding_model' IS NOT NULL AND (m->>'stage'<>'retrieval'")
    assert all(line.lstrip().startswith(allowed) for line in removed)
    # Every protection line of 0014 that is not replaced stays byte-identical.
    for needle in ("Unsafe provider identity", "Unsafe metadata identifier", "Wrong corpus", "octet_length(p_event::text)>8192",
                   "review_execution_is_current", "j.lease_expires_at<=clock_timestamp()", "Conflicting start receipt",
                   "Conflicting finish receipt", "Missing or mismatched start", "(sb_secret_|sk-)".replace("(sb_secret_|sk-)", "eyJ|sk-|sb_secret_|sb_publishable_")):
        assert needle in function_body(SQL_0017, "CREATE OR REPLACE FUNCTION"), needle


def test_metadata_whitelist_equals_the_python_component_metadata_fields():
    lists = re.findall(r"IF key<>ALL\(ARRAY\[([^\]]*)\]\) THEN\s+RAISE EXCEPTION 'Unexpected component field'", SQL_0017)
    assert len(lists) == 1
    sql_keys = set(re.findall(r"'([a-z_]+)'", lists[0]))
    assert sql_keys == set(ComponentMetadata.model_fields)


def test_namespace_format_and_dimension_rules_match_python():
    assert "!~ '^[0-9a-f]{64}$'" in SQL_0017
    assert "m->>'dimension' IS DISTINCT FROM '768'" in SQL_0017
    schema = ComponentMetadata.model_json_schema()["properties"]["embedding_namespace_id"]
    assert schema["anyOf"][0]["pattern"] == r"^[0-9a-f]{64}$"


def test_gemini_cannot_assert_revision_preprocessing_or_segmenter_in_sql():
    block = SQL_0017[SQL_0017.index("m->>'provider'='gemini' AND (m->>'stage'='embedding'") :]
    block = block[: block.index("RAISE EXCEPTION 'Incomplete embedding identity'")]
    for name in ("requested_revision", "embedding_revision", "preprocessing_version", "segmenter_id", "segmenter_version"):
        assert f"m->>'{name}' IS NOT NULL" in block


def test_legacy_rules_apply_only_to_non_gemini_providers_and_keep_bkai_literal():
    assert SQL_0017.count("m->>'provider' IS DISTINCT FROM 'gemini' AND") >= 2
    assert "bkai-foundation-models/vietnamese-bi-encoder" in SQL_0017  # legacy path preserved, not widened


def test_no_hard_coded_namespace_and_no_schema_or_data_change():
    assert not re.search(r"[0-9a-f]{64}", SQL_0017.replace("{64}", ""))
    outside = SQL_0017.replace(function_body(SQL_0017, "CREATE OR REPLACE FUNCTION"), "")
    assert not re.search(r"\b(CREATE\s+TABLE|ALTER\s|DROP\s|TRUNCATE|DELETE\s+FROM|INSERT\s+INTO|UPDATE\s)", outside)
    assert "legal_rag_" not in SQL_0017  # no dependency on the Legal RAG tables or RPCs


def test_privileges_are_reasserted_service_role_only():
    tail = SQL_0017[SQL_0017.rindex("REVOKE ALL ON FUNCTION") :]
    assert "FROM PUBLIC,anon,authenticated,service_role" in tail
    assert "GRANT EXECUTE ON FUNCTION public.record_review_component_event(uuid,uuid,jsonb) TO service_role;" in tail
    assert "anon;" not in tail and "TO PUBLIC" not in tail and "authenticated;" not in tail
    assert SQL_0017.rstrip().endswith("COMMIT;")


def test_prerequisite_guard_requires_0014_objects():
    assert "to_regclass('public.review_component_calls') IS NULL" in SQL_0017
    assert "to_regprocedure('public.record_review_component_event(uuid,uuid,jsonb)') IS NULL" in SQL_0017


def test_function_checks_the_finish_receipt_before_revision_coherence_and_the_smoke_expects_that_order():
    """Regression: the smoke once expected 22023 for a payload change on an ALREADY FINISHED call; the function answers
    23514 (receipt first). The coherence check (22023) must be exercised on a call that is still open."""
    finish = SQL_0017[SQL_0017.index("ELSIF kind='finish'"):]
    assert finish.index("Conflicting finish receipt") < finish.index("Invalid outcome or revision status")
    smoke = (MIGRATIONS / "tests/0017_review_provenance_gemini_identity_smoke.sql").read_text(encoding="utf-8")
    replay = re.search(r"fin\|\|'\{\"revision_status\":\"reported\"\}'\),'(\d{5})'\)", smoke)
    assert replay and replay.group(1) == "23514"
    assert re.search(r"\|\|'\{\"revision_status\":\"reported\"\}'\),'22023'\)", smoke)
