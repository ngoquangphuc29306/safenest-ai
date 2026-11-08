"""0012 upgrade probes in two NEW disposable databases inside our owned local stack.

No standalone remote connection option. All synthetic committed fixtures disappear
with their exact owned databases; these upgrade probes are not rollback-only smokes.
"""

import re
from uuid import uuid4


def validation_database(name: str) -> str:
    if not re.fullmatch(r"safenest_mvp_validation_[0-9a-f]{32}", name):
        raise ValueError("Only a newly named local validation database is supported")
    return name


def sql(stack, database: str, statement: str) -> str:
    return stack.docker(
        "exec", "-i", stack.db_container, "psql", "-X", "-qAt", "-U", "postgres",
        "--dbname", validation_database(database), "--set", "ON_ERROR_STOP=1",
        "--set", "VERBOSITY=sqlstate", "--command",
        "SET safenest.test_environment='disposable_local';", "--file", "-", input=statement,
    ).strip()


def snapshot(stack, database):
    # Hash full synthetic rows, including status/public pointers/timestamps, plus ACL/RLS.
    return sql(stack, database, """SELECT md5(jsonb_build_object(
        'auth',(SELECT jsonb_agg(to_jsonb(u) ORDER BY u.id) FROM auth.users u),
        'roles',(SELECT jsonb_agg(to_jsonb(r) ORDER BY r.user_id,r.role) FROM public.user_roles r),
        'listings',(SELECT jsonb_agg(to_jsonb(l) ORDER BY l.id) FROM public.listings l),
        'versions',(SELECT jsonb_agg(to_jsonb(v) ORDER BY v.id) FROM public.listing_versions v),
        'logs',(SELECT jsonb_agg(to_jsonb(l) ORDER BY l.id) FROM public.listing_moderation_logs l),
        'security',(SELECT jsonb_agg(jsonb_build_array(c.relname,c.relacl,c.relrowsecurity) ORDER BY c.relname)
            FROM pg_class c WHERE c.relnamespace='public'::regnamespace),
        'policies',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_policy p)
        )::text);"""
    )


def constraint_exists(stack, database):
    return sql(stack, database, """SELECT count(*) FROM pg_constraint
        WHERE conrelid='public.listing_versions'::regclass
        AND conname='listing_versions_amenities_max_20' AND convalidated;"""
    ) == "1"


def seed(stack, database, counts):
    if sql(stack, database, "SELECT (SELECT count(*) FROM auth.users)+(SELECT count(*) FROM public.listings);") != "0":
        raise ValueError("Fresh empty upgrade database required")
    if any(type(n) is not int or n not in {0,1,20,21} for n in counts):
        raise ValueError("Only synthetic boundary fixtures are supported")
    values = ",".join(str(n) for n in counts)
    sql(stack, database, """INSERT INTO auth.users(id) VALUES
        ('a1200000-0000-4000-8000-000000000001'),('a1200000-0000-4000-8000-000000000002');
        INSERT INTO public.user_roles(user_id,role) VALUES
        ('a1200000-0000-4000-8000-000000000001','landlord'),
        ('a1200000-0000-4000-8000-000000000002','admin');
        SET ROLE service_role;
        DO $$ DECLARE n integer; result jsonb; version_id uuid;
            actor uuid:='a1200000-0000-4000-8000-000000000001';
            payload jsonb:='{"title":"[DEMO] existing amenities","address_line":"[DEMO]",
                "province":"[DEMO]","rent_vnd":3000000,"area_m2":20.5,"availability":"available"}';
        BEGIN
        """ + f"FOREACH n IN ARRAY ARRAY[{values}] LOOP" + """
            result:=public.create_my_listing(actor,payload||jsonb_build_object('amenities',
                ARRAY(SELECT 'amenity '||i FROM generate_series(1,n) i)));
            version_id:=(result->'versions'->0->>'id')::uuid;
            IF n>=20 THEN
                PERFORM public.submit_my_listing_version(actor,(result->>'id')::uuid,version_id);
                PERFORM public.moderate_listing_version(version_id,'a1200000-0000-4000-8000-000000000002','approved');
                PERFORM public.set_my_listing_visibility(actor,(result->>'id')::uuid,true);
                -- Keep the first approved snapshot as history, with a valid current
                -- public replacement. Preflight must inspect history as well.
                PERFORM public.create_my_listing_version(actor,(result->>'id')::uuid,
                    payload||jsonb_build_object('amenities',
                        ARRAY(SELECT 'amenity '||i FROM generate_series(1,20) i)));
                SELECT id INTO STRICT version_id FROM public.listing_versions
                    WHERE listing_id=(result->>'id')::uuid AND version_number=2;
                PERFORM public.submit_my_listing_version(actor,(result->>'id')::uuid,version_id);
                PERFORM public.moderate_listing_version(version_id,'a1200000-0000-4000-8000-000000000002','approved');
            END IF;
        END LOOP;
        END $$;
        RESET ROLE;"""
    )


def expect_migration_error(stack, database, migration, state):
    from scripts.local_mvp_stack import LocalStackError

    try:
        stack._validate_sql_file(database, migration)
    except LocalStackError as exc:
        if not re.fullmatch(r"local_command_failed_sqlstate_" + state + r"(?:_line_\d+)?", str(exc)):
            raise
    else:
        raise RuntimeError("Expected migration failure did not occur")
    if constraint_exists(stack, database):
        raise RuntimeError("Failed migration left a validated constraint behind")
    if sql(stack, database, """SELECT count(*) FROM pg_constraint
        WHERE conrelid='public.listing_versions'::regclass
            AND conname='listing_versions_amenities_max_20';"""
    ) != "0":
        raise RuntimeError("Failed migration left an unvalidated constraint behind")


def run_upgrade_checks(stack, previous_migrations):
    if (
        not stack.started or not re.fullmatch(r"safenest-mvp-http-[0-9a-f]{12}", stack.project)
        or stack.db_container != "supabase_db_" + stack.project
        or stack.run(["docker", "context", "inspect", "desktop-linux", "--format", "{{.Endpoints.docker.Host}}"])
            .strip() != "npipe:////./pipe/dockerDesktopLinuxEngine"
    ):
        raise ValueError("An explicitly owned running local stack is required")
    migration = stack.backend / "migrations/0012_listing_amenities_limit.sql"
    owned = []
    try:
        valid = validation_database("safenest_mvp_validation_" + uuid4().hex)
        stack.docker("exec", stack.db_container, "createdb", "-U", "postgres", "--template", "template0", valid)
        owned.append(valid)
        stack._validate_sql_file(valid, stack.backend / "migrations/tests/bootstrap_minimal_supabase.sql")
        for name in previous_migrations:
            if name == "0011_owner_media_identifiers.sql":
                before = snapshot(stack, valid)
                expect_migration_error(stack, valid, migration, "55000")
                if snapshot(stack, valid) != before:
                    raise RuntimeError("Ordering failure changed existing data/security")
                print("PASS amenities_upgrade_requires_0011_and_rolls_back", flush=True)
            stack._validate_sql_file(valid, stack.backend / "migrations" / name)
        invalid = validation_database("safenest_mvp_validation_" + uuid4().hex)
        stack.docker("exec", stack.db_container, "createdb", "-U", "postgres", "--template", valid, invalid)
        owned.append(invalid)
        seed(stack, valid, [0,1,20])
        before = snapshot(stack, valid)
        stack._validate_sql_file(valid, migration)
        if not constraint_exists(stack, valid) or snapshot(stack, valid) != before:
            raise RuntimeError("Valid upgrade changed rows/security or left constraint unvalidated")
        print("PASS amenities_upgrade_existing_valid_and_approved_rows_unchanged", flush=True)
        seed(stack, invalid, [0,1,20,21])
        before = snapshot(stack, invalid)
        expect_migration_error(stack, invalid, migration, "23514")
        if snapshot(stack, invalid) != before:
            raise RuntimeError("Rejected upgrade changed an existing snapshot/security")
        print("PASS amenities_upgrade_rejects_legacy_21_without_rewrite_or_partial_ddl", flush=True)
    finally:
        for database in reversed(owned):
            stack.docker("exec", stack.db_container, "dropdb", "-U", "postgres", validation_database(database))
        if owned:
            print("PASS owned_amenities_upgrade_databases_removed", flush=True)
