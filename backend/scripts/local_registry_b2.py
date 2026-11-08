"""Opt-in B2 PostgreSQL checks in a NEW owned network-none container only.

No URLs, scratch names, cloud keys, model calls or image downloads. Reuses the
Phase 2A local isolation/cleanup guards without modifying that runner or drafts.
"""

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from app.repositories.legal_registry import LegalRegistryRepository, RegistryReadError
from app.schemas.legal_registry import RegistryOutcome, RegistryScope
from app.services.legal_registry import TrustedRegistryLoader
from scripts.local_citation_phase2a import DisposableCitationDatabase, literal, wait_for_lock

ROOT = Path(__file__).resolve().parents[1]
DRAFT = ROOT / "migrations/drafts/phase2b_registry_loader.sql"
FIXTURE = ROOT / "migrations/drafts/tests/phase2b_registry_fixture.sql"
SMOKE = ROOT / "migrations/drafts/tests/phase2b_registry_smoke.sql"


def read_sql(task):
    return (
        "SET ROLE service_role;SELECT public.read_trusted_registry_b2("
        + ",".join(literal(task[name]) for name in ("job_id", "lease_token", "execution_id"))
        + ");"
    )


class LocalRegistryClient:
    """Direct PostgreSQL fixture transport, NOT a PostgREST/services integration."""

    supabase_url = "http://127.0.0.1"

    def __init__(self, db):
        self.db = db
        self.calls = 0

    def rpc(self, name, params):
        if name != "read_trusted_registry_b2" or set(params) != {
            "p_job_id",
            "p_lease_token",
            "p_execution_id",
        }:
            raise RuntimeError("unexpected_local_rpc")
        self.calls += 1
        task = {key: params["p_" + key] for key in ("job_id", "lease_token", "execution_id")}
        return SimpleNamespace(
            execute=lambda: SimpleNamespace(data=json.loads(self.db.sql(read_sql(task))))
        )


def fixture(db, configured=True):
    return json.loads(
        db.sql("SELECT safenest_private.registry_b2_fixture(" + str(configured).lower() + ");")
    )


def mapping_checks(db):
    with db.scenario():
        task = fixture(db)
        scope = RegistryScope.model_validate({key: task[key] for key in RegistryScope.model_fields})
        client = LocalRegistryClient(db)
        loaded = TrustedRegistryLoader(LegalRegistryRepository(client)).load(scope)
        (citation,) = loaded.snapshot.policy.citations
        assert len(citation.chunks) == 2 and citation.clause_number is None
        assert citation.chunks[1].clause_number == "ngoại lệ" and client.calls == 1
        resolved = loaded.snapshot.policy
        from app.schemas.legal_resolution import RetrievalRequest
        from app.services.legal_resolver import TrustedLegalResolver

        core = TrustedLegalResolver(None, loaded.snapshot.pipeline, resolved)
        for _ in range(30):
            result = core.resolve_snapshot(
                RetrievalRequest(
                    corpus_version=scope.corpus_version, search_hints=("tiền đặt cọc",)
                ),
                loaded.snapshot.chunks,
            )
            assert len(result.references) == 1 and len(result.reviewed_citations[0].chunks) == 2
        assert client.calls == 1
        # A second loader read observes withdrawal; it does not reuse cached approval.
        db.sql(
            "UPDATE safenest_private.legal_policy_releases SET approved=false WHERE id='b2b00000-0000-4000-8000-000000000005';"
        )
        try:
            TrustedRegistryLoader(LegalRegistryRepository(client)).load(scope)
        except RegistryReadError as exc:
            assert exc.reason == "release_withdrawn"
        else:
            raise AssertionError("withdrawn_policy_was_cached")
        assert client.calls == 2
        db.pass_check("b2_real_rpc_python_mapping_complete_exception_context_no_per_finding_reads")


def concurrency_checks(db):
    # Synchronize on actual pg_stat_activity lock waits, not guessed sleeps.
    import subprocess

    from scripts.local_mvp_stack import CONTEXT

    for phase in ("policy", "source", "lease"):
        with db.scenario():
            task = fixture(db)
            if phase == "policy":
                statement = "UPDATE safenest_private.legal_policy_releases SET approved=false WHERE id='b2b00000-0000-4000-8000-000000000005';"
            elif phase == "source":
                statement = "UPDATE public.legal_documents SET legal_status='unverified' WHERE id='b2b00000-0000-4000-8000-000000000001';"
            else:
                until = db.sql(
                    "UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()+interval '3 seconds' WHERE id="
                    + literal(task["job_id"])
                    + " RETURNING lease_expires_at;"
                )
                statement = "SELECT id FROM public.legal_documents WHERE id='b2b00000-0000-4000-8000-000000000001' FOR UPDATE;"
            holder = subprocess.Popen(
                [
                    "docker",
                    "--context",
                    CONTEXT,
                    "exec",
                    "-i",
                    db.identity,
                    "psql",
                    "-h",
                    "/tmp",
                    "-X",
                    "-q",
                    "-At",
                    "-U",
                    "postgres",
                    "-d",
                    db.database,
                    "-v",
                    "ON_ERROR_STOP=1",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=db.env,
            )
            try:
                holder.stdin.write("BEGIN;" + statement + "\n\\echo LOCKED\n")
                holder.stdin.flush()
                while holder.stdout.readline().strip() != "LOCKED":
                    if holder.poll() is not None:
                        raise RuntimeError("local_lock_holder_failed")
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(db.sql, read_sql(task), app="b2-wait")
                    wait_for_lock(db, "b2-wait")
                    if phase == "lease":
                        deadline = time.monotonic() + 10
                        while (
                            db.sql("SELECT clock_timestamp()>" + literal(until) + "::timestamptz;")
                            != "t"
                        ):
                            if time.monotonic() >= deadline:
                                raise RuntimeError("local_server_clock_deadline")
                            time.sleep(0.02)
                    holder.stdin.write("COMMIT;\n\\q\n")
                    holder.stdin.flush()
                    holder.wait(timeout=15)
                    if holder.returncode:
                        raise RuntimeError("local_lock_holder_commit_failed")
                    expected = {
                        "policy": "release_withdrawn",
                        "source": "source_changed",
                        "lease": "stale",
                    }[phase]
                    assert json.loads(future.result(timeout=30))["outcome"] == expected
                db.pass_check("b2_after_" + phase + "_lock_wait_revalidation")
            finally:
                if holder.poll() is None:
                    holder.stdin.write("ROLLBACK;\n\\q\n")
                    holder.stdin.flush()
                    holder.wait(timeout=15)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="create/destroy one owned disposable local container"
    )
    args = parser.parse_args(argv)
    if not args.run:
        parser.print_help()
        return
    db = DisposableCitationDatabase()
    try:
        db.start()
        print(
            "B2_LOCAL_RUNTIME "
            + db.sql(
                "SELECT jsonb_build_object('postgres',current_setting('server_version'),"
                "'pgvector',(SELECT extversion FROM pg_extension WHERE extname='vector'));"
            ),
            flush=True,
        )
        db.sql(DRAFT.read_text(encoding="utf-8"))
        db.sql(FIXTURE.read_text(encoding="utf-8"))
        smoke_result = db.sql(SMOKE.read_text(encoding="utf-8"), check=False)
        if smoke_result.returncode:
            from typing import get_args

            match = re.search(
                r"Registry outcome ([a-z_]+), expected ([a-z_]+)", smoke_result.stderr
            )
            if match and all(value in get_args(RegistryOutcome) for value in match.groups()):
                raise RuntimeError("b2_smoke_outcome_" + match[1] + "_expected_" + match[2])
            state = re.search(r"ERROR:\s+([0-9A-Z]{5})", smoke_result.stderr)
            raise RuntimeError("b2_smoke_failed_" + (state[1] if state else "unknown"))
        db.pass_check("b2_sql_fences_registry_negatives_acl_rls_and_rollback")
        mapping_checks(db)
        # Concurrency is explicitly limited to this same disposable container.
        concurrency_checks(db)
        assert db.sql("SELECT count(*) FROM public.contracts;") == "0"
        db.pass_check("b2_no_contract_fixtures_remain")
    finally:
        db.close()


if __name__ == "__main__":
    main()
