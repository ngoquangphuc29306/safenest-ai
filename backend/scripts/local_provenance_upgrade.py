"""0014 forward upgrade on owned disposable local databases; no remote target option."""

import re
from uuid import uuid4

from scripts.local_amenities_upgrade import sql, validation_database
from scripts.local_mvp_stack import ENDPOINT, LocalStackError


def history_snapshot(stack, database):
    return sql(
        stack,
        database,
        """SELECT md5(jsonb_build_object(
        'contracts',(SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM public.contracts c),
        'reviews',(SELECT jsonb_agg(to_jsonb(r) ORDER BY id) FROM public.contract_reviews r),
        'jobs',(SELECT jsonb_agg(to_jsonb(j) ORDER BY id) FROM public.review_jobs j),
        'executions',(SELECT jsonb_agg(to_jsonb(e) ORDER BY id) FROM public.review_executions e)
        )::text);""",
    )


def run_provenance_upgrade_checks(stack, previous_migrations):
    if (
        not stack.started
        or not re.fullmatch(r"safenest-mvp-http-[0-9a-f]{12}", stack.project)
        or stack.db_container != "supabase_db_" + stack.project
        or stack.run(
            [
                "docker",
                "context",
                "inspect",
                "desktop-linux",
                "--format",
                "{{.Endpoints.docker.Host}}",
            ]
        ).strip()
        != ENDPOINT
    ):
        raise ValueError("Owned local stack required")
    owned = []
    migration = stack.backend / "migrations/0014_review_provenance.sql"
    try:
        database = validation_database("safenest_mvp_validation_" + uuid4().hex)
        stack.docker(
            "exec",
            stack.db_container,
            "createdb",
            "-U",
            "postgres",
            "--template",
            "template0",
            database,
        )
        owned.append(database)
        stack._validate_sql_file(
            database, stack.backend / "migrations/tests/bootstrap_minimal_supabase.sql"
        )
        for name in previous_migrations:
            stack._validate_sql_file(database, stack.backend / "migrations" / name)
        # Seed historical pre-ledger report using the original worker protocol, not
        # disabled constraints or direct insertion into a terminal review.
        sql(
            stack,
            database,
            """INSERT INTO auth.users(id) VALUES('a14b0000-0000-4000-8000-000000000001');
            INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
            VALUES('a14b0000-0000-4000-8000-000000000002','a14b0000-0000-4000-8000-000000000001',
            'a14b0000-0000-4000-8000-000000000001/a14b0000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
            UPDATE public.contracts SET upload_status='ready';
            SET ROLE service_role;
            DO $$ DECLARE t jsonb; e uuid:=gen_random_uuid(); host uuid:=gen_random_uuid(); BEGIN
                PERFORM public.create_contract_review('a14b0000-0000-4000-8000-000000000001',
                    'a14b0000-0000-4000-8000-000000000002',repeat('a',64),repeat('b',64),'demo',3);
                t:=public.claim_review_job_v2(gen_random_uuid(),180);
                PERFORM public.activate_review_execution(e,(t->>'job_id')::uuid,(t->>'lease_token')::uuid,host);
                IF NOT public.finish_review_job((t->>'job_id')::uuid,(t->>'lease_token')::uuid,'completed',NULL,
                    '{"schema_version":"1.0","corpus_version":"demo","input_quality":"acceptable","findings":[]}'::jsonb) THEN
                    RAISE EXCEPTION 'Historical fixture finish failed'; END IF;
                PERFORM public.release_review_execution(e,(t->>'lease_token')::uuid,host,(t->>'job_id')::uuid,'a14b0000-0000-4000-8000-000000000002');
            END $$;""",
        )
        active = validation_database("safenest_mvp_validation_" + uuid4().hex)
        stack.docker(
            "exec", stack.db_container, "createdb", "-U", "postgres", "--template", database, active
        )
        owned.append(active)
        before = history_snapshot(stack, database)
        stack._validate_sql_file(database, migration)
        if (
            history_snapshot(stack, database) != before
            or sql(
                stack,
                database,
                """SELECT
            (SELECT count(*) FROM public.review_runs)+(SELECT count(*) FROM public.review_component_calls)
            +(SELECT count(*) FROM public.review_report_provenance);""",
            )
            != "0"
        ):
            raise LocalStackError("provenance_upgrade_rewrote_history")
        print("PASS provenance_upgrade_history_unchanged_without_fake_backfill", flush=True)
        sql(
            stack,
            active,
            """SET ROLE service_role;
            DO $$ DECLARE t jsonb; BEGIN
                PERFORM public.create_contract_review('a14b0000-0000-4000-8000-000000000001',
                    'a14b0000-0000-4000-8000-000000000002',repeat('c',64),repeat('d',64),'demo',3);
                t:=public.claim_review_job_v2(gen_random_uuid(),180);
                PERFORM public.activate_review_execution(gen_random_uuid(),(t->>'job_id')::uuid,(t->>'lease_token')::uuid,gen_random_uuid());
            END $$;""",
        )
        before = history_snapshot(stack, active)
        try:
            stack._validate_sql_file(active, migration)
        except LocalStackError as exc:
            if not re.fullmatch(r"local_command_failed_sqlstate_55000(?:_line_\d+)?", str(exc)):
                raise
        else:
            raise LocalStackError("provenance_upgrade_accepted_active_workers")
        if (
            history_snapshot(stack, active) != before
            or sql(stack, active, "SELECT to_regclass('public.review_runs') IS NULL;") != "t"
        ):
            raise LocalStackError("provenance_upgrade_failure_not_atomic")
        print("PASS provenance_upgrade_requires_drain_and_failure_rolls_back", flush=True)
    finally:
        for database in reversed(owned):
            stack.docker(
                "exec",
                stack.db_container,
                "dropdb",
                "-U",
                "postgres",
                validation_database(database),
            )
        if owned:
            print("PASS owned_provenance_upgrade_databases_removed", flush=True)
