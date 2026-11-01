"""B4-B1 read-only admission, no production flag and no v3 claim/finish wiring.

Only accepts the already-created concrete owned B3 stack, not URL/APP_ENV/user JSON.
The SQL readiness fixture is installed explicitly by local tests, never by this gate.
"""

import json
from urllib.parse import urlsplit

from app.integrations.supabase.review_ack import _admitted_target
from scripts.local_citation_stack import LocalCitationStack


def admit_worker_security(stack, nonce):
    if type(stack) is not LocalCitationStack or not nonce:
        raise ValueError("Owned local stack required")
    endpoint = (
        stack.command(
            [
                "docker",
                "context",
                "inspect",
                "desktop-linux",
                "--format",
                "{{.Endpoints.docker.Host}}",
            ]
        )
        .decode()
        .strip()
    )
    if endpoint != "npipe:////./pipe/dockerDesktopLinuxEngine":
        raise ValueError("Local Docker engine required")
    network = stack.inspect_network()
    if set(network["Containers"]) != set(stack.containers.values()):
        raise ValueError("Unexpected local network member")
    for suffix in ("db", "auth", "rest", "storage"):
        meta = stack.inspect_container(suffix)
        if not meta["State"]["Running"]:
            raise ValueError("Local service unavailable")
        if suffix != "db":
            variables = dict(v.split("=", 1) for v in meta["Config"]["Env"] if "=" in v)
            setting = {
                "auth": "GOTRUE_DB_DATABASE_URL",
                "rest": "PGRST_DB_URI",
                "storage": "DATABASE_URL",
            }[suffix]
            db = urlsplit(variables.get(setting, ""))
            if db.hostname != "db" or db.port != 5432 or db.path != "/" + stack.database:
                raise ValueError("Local service database mismatch")
    if (
        stack.server is None
        or stack.server.server_address[0] != "127.0.0.1"
        or stack.url != "http://127.0.0.1:" + str(stack.server.server_port)
    ):
        raise ValueError("Owned loopback gateway required")
    status, _, body = stack.relay(
        "POST",
        "/rest/v1/rpc/worker_security_readiness",
        {
            "Authorization": "Bearer " + stack.service,
            "apikey": stack.service,
            "Content-Type": "application/json",
        },
        b"{}",
    )
    if status != 200:
        raise ValueError("Local readiness unavailable")
    data = json.loads(body)
    if (
        set(data) != {"database", "environment", "nonce", "statement_timeout_ms"}
        or data["database"] != stack.database
        or data["environment"] != "disposable_local"
        or data["nonce"] != nonce
    ):
        raise ValueError("Local readiness identity mismatch")
    # Read through actual PostgREST session, not owner SHOW or assumed SET ROLE settings.
    return _admitted_target(stack.url, stack.service, stack.database, data["statement_timeout_ms"])


def run_local_checks(stack):
    """Metadata-only v2 run. No worker v3, provider, citation ACK or report finish."""
    import subprocess
    import time
    from uuid import uuid4

    import httpx

    from app.integrations.ai.provenance import ComponentMetadata, MetadataEvent
    from app.integrations.supabase.review_ack import BoundedMetadataRepository, UnknownAckOutcome
    from app.workers.review_deadlines import ReviewDeadline
    from scripts.test_citation_fullstack import B3Validation

    checks = []

    def check(name, value):
        if not value:
            raise RuntimeError("Worker security assertion failed")
        checks.append(name)
        print("PASS " + name, flush=True)

    nonce = str(uuid4())
    # Administrative bootstrap only on the newly owned DB; no draft/RPC ACK edits.
    stack.sql("ALTER DATABASE " + stack.database + " SET statement_timeout='1s';")
    stack.sql(
        """CREATE FUNCTION public.worker_security_readiness() RETURNS jsonb
        LANGUAGE sql SET search_path='' AS $$ SELECT jsonb_build_object(
        'database',current_database(),'environment',current_setting('safenest.test_environment',true),
        'nonce','"""
        + nonce
        + """','statement_timeout_ms',
        (SELECT setting::integer FROM pg_catalog.pg_settings WHERE name='statement_timeout')) $$;
        REVOKE ALL ON FUNCTION public.worker_security_readiness() FROM PUBLIC,anon,authenticated,service_role;
        GRANT EXECUTE ON FUNCTION public.worker_security_readiness() TO service_role;
        NOTIFY pgrst,'reload schema';"""
    )
    stack.inspect_container("rest")
    stack.docker("stop", "-t", "2", stack.containers["rest"])
    stack.docker("start", stack.containers["rest"])
    stack.wait("/rest/v1/")
    target = admit_worker_security(stack, nonce)
    check("gate_before_application_mutations", target.database == stack.database)
    check("actual_postgrest_sql_statement_timeout_1000ms", target.statement_timeout_ms == 1000)
    validation = B3Validation(stack)
    validation.setup()  # synthetic Auth/Storage/corpus fixtures AFTER admission
    with validation.api():
        from scripts.test_local_mvp_http import demo_pdf

        uploaded = validation.request(
            "POST",
            "/contracts",
            201,
            files={"file": ("[DEMO] ACK.pdf", demo_pdf(), "application/pdf")},
        ).json()
        cid = uploaded["contract_id"]
        validation.request(
            "POST",
            "/contracts/" + cid + "/reviews",
            202,
            headers={"Idempotency-Key": str(uuid4())},
            json={},
        )
        budget = ReviewDeadline.start(
            180, finalization_reserve=10, cleanup_reserve=15, safety_margin=5
        )
        task = validation.rpc("claim_review_job_v2", p_worker_id=str(uuid4()), p_lease_seconds=180)
        check("v2_only_claim_bound_to_fixture", task["contract_id"] == cid)
        execution, host = uuid4(), uuid4()
        check(
            "activation",
            validation.rpc(
                "activate_review_execution",
                p_execution_id=str(execution),
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_host_id=str(host),
            )
            is True,
        )
        repo = BoundedMetadataRepository(target, budget, request_seconds=5)
        item = MetadataEvent(
            call_id=uuid4(),
            operation_id=uuid4(),
            kind="start",
            generation_index=0,
            metadata=ComponentMetadata(
                stage="mock", provider="mock", pipeline_version="worker-security-synthetic-v1"
            ),
        )
        args = dict(
            p_job_id=task["job_id"],
            p_lease_token=task["lease_token"],
            p_event=item.model_dump(mode="json"),
        )
        check("real_http_ack", repo.rpc("record_review_component_event", **args) is True)
        check("real_exact_event_replay", repo.rpc("record_review_component_event", **args) is True)
        count_sql = (
            "SELECT count(*) FROM public.review_component_calls WHERE id='"
            + str(item.call_id)
            + "';"
        )
        check("replay_one_row", stack.sql(count_sql) == "1")
        finish = MetadataEvent(
            call_id=item.call_id,
            operation_id=item.operation_id,
            kind="finish",
            generation_index=0,
            outcome="succeeded",
            revision_status="not_applicable",
        )
        repo.rpc(
            "record_review_component_event", **(args | {"p_event": finish.model_dump(mode="json")})
        )

        # A REAL row lock and measured server timeout: no background DB writer thread.
        stack.inspect_container("db")
        holder = subprocess.Popen(
            [
                "docker",
                "--context",
                "desktop-linux",
                "exec",
                "-i",
                stack.containers["db"],
                "psql",
                "-h",
                "/tmp",
                "-X",
                "-q",
                "-At",
                "-U",
                "postgres",
                "-d",
                stack.database,
                "-v",
                "ON_ERROR_STOP=1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=stack.env,
        )
        blocked = MetadataEvent(
            call_id=uuid4(),
            operation_id=uuid4(),
            kind="start",
            generation_index=0,
            metadata=ComponentMetadata(
                stage="pdf_extraction", provider="synthetic", pipeline_version="worker-security-v1"
            ),
        )
        blocked_args = args | {"p_event": blocked.model_dump(mode="json")}
        try:
            holder.stdin.write(
                "BEGIN;SELECT id FROM public.contracts WHERE id='"
                + cid
                + "' FOR UPDATE;\n\\echo LOCKED\n"
            )
            holder.stdin.flush()
            # Pipe readiness uses the same bounded receive implementation as B3.
            ready = []

            def read_lock():
                while True:
                    line = holder.stdout.readline()
                    if line.strip() == "LOCKED":
                        ready.append(True)
                        return
                    if not line:
                        return

            import threading

            reader = threading.Thread(target=read_lock, daemon=True)
            reader.start()
            reader.join(10)
            check("row_lock_ready", ready == [True])
            started = time.monotonic()
            try:
                repo.rpc("record_review_component_event", **blocked_args)
            except UnknownAckOutcome:
                check("server_timeout_is_unknown_not_success", True)
            else:
                check("server_timeout_is_unknown_not_success", False)
            elapsed = time.monotonic() - started
            check("server_timeout_returned_within_io_cap", elapsed < 5)
            print("OBSERVED sql_timeout_roundtrip_seconds=" + str(round(elapsed, 3)), flush=True)
        finally:
            if holder.poll() is None:
                holder.stdin.write("ROLLBACK;\n\\q\n")
                holder.stdin.flush()
                holder.wait(timeout=10)
            holder.stdin.close()
            holder.stdout.close()
            holder.stderr.close()
        blocked_sql = (
            "SELECT count(*) FROM public.review_component_calls WHERE id='"
            + str(blocked.call_id)
            + "';"
        )
        check("sql_timeout_rolled_back_event", stack.sql(blocked_sql) == "0")
        check(
            "explicit_reconcile_same_event_after_rollback",
            repo.reconcile(blocked.call_id, "start") is True,
        )
        check("reconciled_event_single_row", stack.sql(blocked_sql) == "1")
        blocked_finish = MetadataEvent(
            call_id=blocked.call_id,
            operation_id=blocked.operation_id,
            kind="finish",
            generation_index=0,
            outcome="unknown",
            revision_status="not_applicable",
        )
        repo.rpc(
            "record_review_component_event",
            **(args | {"p_event": blocked_finish.model_dump(mode="json")}),
        )

        lost = [True]

        async def lose_response(request):
            async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
                response = await client.send(
                    client.build_request(
                        "POST",
                        str(request.url),
                        content=request.content,
                        headers=dict(request.headers),
                    )
                )
            if lost[0]:
                lost[0] = False
                raise httpx.ReadTimeout("synthetic lost response after real HTTP")
            return response

        loss_repo = BoundedMetadataRepository(
            target, budget, request_seconds=5, transport=httpx.MockTransport(lose_response)
        )
        validation_event = MetadataEvent(
            call_id=uuid4(),
            operation_id=uuid4(),
            kind="start",
            generation_index=0,
            metadata=ComponentMetadata(
                stage="backend_validation",
                provider="backend",
                pipeline_version="worker-security-v1",
                corpus_version=task["corpus_version"],
            ),
            candidate_call_id=item.call_id,
        )
        lost_args = args | {"p_event": validation_event.model_dump(mode="json")}
        try:
            loss_repo.rpc("record_review_component_event", **lost_args)
        except UnknownAckOutcome:
            check("lost_real_commit_ack_unknown", True)
        else:
            check("lost_real_commit_ack_unknown", False)
        check(
            "lost_commit_reconciled_exactly",
            loss_repo.reconcile(validation_event.call_id, "start") is True,
        )
        check(
            "lost_commit_one_metadata_row",
            stack.sql(
                "SELECT count(*) FROM public.review_component_calls WHERE id='"
                + str(validation_event.call_id)
                + "';"
            )
            == "1",
        )
        # Close the metadata-only test without inventing an accepted report or receipt.
        check(
            "failed_null_report_v2_finish",
            validation.rpc(
                "finish_review_job",
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_status="failed",
                p_error_code="PIPELINE_ERROR",
                p_report=None,
            )
            is True,
        )
        check(
            "execution_release",
            validation.rpc(
                "release_review_execution",
                p_execution_id=str(execution),
                p_lease_token=task["lease_token"],
                p_host_id=str(host),
                p_job_id=task["job_id"],
                p_contract_id=cid,
            )
            is True,
        )
        check(
            "no_report_or_accepted_provenance",
            stack.sql(
                "SELECT result_json IS NULL AND NOT EXISTS(SELECT 1 FROM public.review_report_provenance WHERE review_id='"
                + task["review_id"]
                + "') FROM public.contract_reviews WHERE id='"
                + task["review_id"]
                + "';"
            )
            == "t",
        )
    return checks


def main(argv=None):
    import argparse
    import os
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args(argv)
    if not args.run:
        parser.print_help()
        return 0
    if os.getenv("PYTHON_DOTENV_DISABLED") != "1":
        print("FAIL isolated test terminal required", flush=True)
        return 1
    stack = LocalCitationStack(Path(__file__).resolve().parents[1])
    result = 1
    try:
        stack.start()
        checks = run_local_checks(stack)
        print("PASS worker_security_checks=" + str(len(checks)), flush=True)
        result = 0
    except Exception as exc:
        print("FAIL worker_security exception_type=" + type(exc).__name__, flush=True)
    finally:
        try:
            stack.close()
            print("PASS owned_worker_security_cleanup", flush=True)
        except Exception as exc:
            print("FAIL worker_security_cleanup exception_type=" + type(exc).__name__, flush=True)
            result = 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
