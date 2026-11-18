"""Static contract of migration 0020, its rollback and smoke. Reads files only; behaviour runs in the disposable stack."""

import re
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
NAME = "0020_admin_listing_version_image"
SQL = (MIGRATIONS / f"{NAME}.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
ROLLBACK = (MIGRATIONS / "rollbacks" / f"{NAME}_rollback.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
SMOKE = (MIGRATIONS / "tests" / f"{NAME}_smoke.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
SIGNATURE = "public.get_admin_listing_version_image(uuid,uuid,uuid)"


def squash(text):
    return re.sub(r"\s+", "", text)


def code(sql):
    return re.sub(r"--[^\n]*", "", sql)


def test_function_is_stable_security_definer_with_empty_search_path():
    header = SQL[SQL.index("CREATE FUNCTION public.get_admin_listing_version_image"):]
    header = header[:header.index("AS $$")]
    assert "LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=''" in header
    assert "RETURNS jsonb" in header


def test_admin_check_comes_first_then_one_scoped_query():
    body = code(SQL)
    require = body.index("PERFORM safenest_private.require_app_role(p_actor_id,'admin')")
    assert require < body.index("FROM public.")
    flat = squash(body)
    for needed in ("v.status<>'draft'", "i.listing_version_id=v.id", "m.listing_id=v.listing_id",
                   "upload_status='ready'", "m.storage_path=i.storage_path", "v.id=p_version_id", "i.id=p_image_id",
                   "ERRCODE='P0002'", "RETURNsafenest_private.listing_file_projection(file_row)"):
        assert needed in flat


def test_service_role_only_execute():
    assert f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC,anon,authenticated,service_role;" in SQL
    assert f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO service_role;" in SQL


def test_no_dynamic_sql_policies_or_table_changes_and_one_transaction():
    body = code(SQL)
    for banned in ("EXECUTE format", "EXECUTE '", "CREATE POLICY", "ALTER TABLE", "DROP ",
                   "GRANT SELECT", "GRANT INSERT", "GRANT UPDATE", "GRANT DELETE"):
        assert banned not in body
    assert "\nBEGIN;\n" in SQL and SQL.rstrip().endswith("COMMIT;") and "SET LOCAL lock_timeout" in SQL


def test_rollback_drops_only_this_function():
    body = code(ROLLBACK)
    assert f"DROP FUNCTION {SIGNATURE};" in body
    assert len(re.findall(r"\bDROP\b", body)) == 1 and "CASCADE" not in body


def test_smoke_runs_only_in_a_disposable_database_and_rolls_back():
    assert "safenest.test_environment" in SMOKE and "'disposable_local'" in SMOKE
    assert "^safenest_mvp_validation_[0-9a-f]{32}$" in SMOKE
    assert SMOKE.rstrip().endswith("ROLLBACK;") or "\nROLLBACK;\n" in SMOKE
