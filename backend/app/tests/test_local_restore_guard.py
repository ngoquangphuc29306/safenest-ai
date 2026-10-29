"""Restore tool safety gates only: no Docker/database/Storage in default pytest."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts.local_mvp_stack import LocalStackError
from scripts.local_restore_drill import LocalRestoreDrill, app_only_dump


def owned_stack(**overrides):
    values = dict(
        started=True,
        project="safenest-mvp-http-0123456789ab",
        db_container="supabase_db_safenest-mvp-http-0123456789ab",
        backend=Path("unused"),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    "changes",
    [{"started": False}, {"project": "safenest-vector-scratch"}, {"db_container": "unrelated"}],
)
def test_restore_refuses_unowned_stack(changes):
    with pytest.raises(LocalStackError):
        LocalRestoreDrill(owned_stack(**changes), object(), [], [])


def test_restore_refuses_non_synthetic_auth_dataset_before_dump():
    stack = owned_stack(sql=lambda _: '["00000000-0000-4000-8000-000000000001"]')
    with pytest.raises(LocalStackError, match="synthetic_auth"):
        LocalRestoreDrill(stack, object(), [uuid4()], []).capture()


def test_restore_needs_capture_and_does_not_touch_existing_database():
    drill = LocalRestoreDrill(owned_stack(), object(), [], [])
    with pytest.raises(LocalStackError, match="requires_snapshot"):
        drill.restore()


def test_restore_cleanup_refuses_foreign_target_even_without_any_resources():
    drill = LocalRestoreDrill(owned_stack(), object(), [], [])
    drill.database = "postgres"
    with pytest.raises(LocalStackError, match="unsafe_restore_cleanup"):
        drill.close()


def test_restore_replay_requires_actual_newer_source_tombstone():
    drill = LocalRestoreDrill(owned_stack(sql=lambda _: "0"), object(), [], [])
    with pytest.raises(LocalStackError, match="fresh_source_tombstone"):
        drill.replay_and_check(uuid4(), uuid4(), uuid4(), uuid4())


def test_app_restore_excludes_only_platform_future_defaults_not_existing_acls():
    default = "ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public GRANT ALL ON TABLES TO anon;\n"
    acl = "REVOKE ALL ON TABLE public.contracts FROM anon;\n"
    source = "-- Name: function; Type: FUNCTION; Schema: public; Owner: postgres\n" + default
    source += "-- Name: public; Type: DEFAULT ACL; Schema: public; Owner: -\n" + default
    source += "-- Name: contracts; Type: ACL; Schema: public; Owner: postgres\n" + acl
    assert app_only_dump(source).count(default) == 1
    assert acl in app_only_dump(source)
