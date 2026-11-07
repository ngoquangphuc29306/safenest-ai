"""Logical APP-schema restore + selected synthetic Storage bytes in an owned local stack.

No hosted connection, filesystem dump, Auth credential backup or existing database mutation.
The caller must keep the restored database quarantined until fresh tombstones are replayed.
"""

import json
import re
from uuid import UUID, uuid4

from scripts.local_mvp_stack import LocalStackError


def app_only_dump(text):
    """Exclude platform-admin defaults for FUTURE objects, retain every current object ACL.

    Supabase postgres cannot ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin. That
    platform role is outside this app-only restore drill; do not grant membership to pass.
    Match only pg_dump DEFAULT ACL sections, never function bodies or COPY data.
    """
    platform_defaults = False
    output = []
    for line in text.splitlines(keepends=True):
        if line.startswith("-- Name:"):
            # --no-owner renders Owner: -, so match the section type and exact FOR ROLE below.
            platform_defaults = "; Type: DEFAULT ACL; Schema: public;" in line
        if platform_defaults and re.fullmatch(
            r"ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public (?:GRANT|REVOKE) [^\r\n]+;\s*",
            line,
        ):
            continue
        output.append(line)
    return "".join(output)


class LocalRestoreDrill:
    def __init__(self, stack, sdk, auth_ids, objects):
        if (
            not stack.started
            or stack.db_container != "supabase_db_" + stack.project
            or not re.fullmatch(r"safenest-mvp-http-[0-9a-f]{12}", stack.project)
        ):
            raise LocalStackError("restore_requires_owned_local_stack")
        self.stack, self.sdk = stack, sdk
        self.auth_ids = [UUID(str(value)) for value in auth_ids]
        self.objects = objects
        self.database = "safenest_mvp_validation_restore_" + uuid4().hex
        self.bucket = "demo-restore-" + uuid4().hex[:12]
        self.dump = None
        self.bytes = None
        self.created_database = self.created_bucket = False

    def capture(self):
        # Refuse an unexpected Auth dataset; only the synthetic users supplied by this harness.
        actual = json.loads(self.stack.sql("SELECT coalesce(json_agg(id),'[]') FROM auth.users;"))
        if {UUID(value) for value in actual} != set(self.auth_ids):
            raise LocalStackError("restore_requires_synthetic_auth_dataset")
        self.dump = self.stack.docker(
            "exec",
            self.stack.db_container,
            "pg_dump",
            "-U",
            "postgres",
            "--dbname",
            "postgres",
            "--schema",
            "public",
            "--schema",
            "safenest_private",
            "--no-owner",
        )
        # App schema/data only: auth passwords, sessions, JWTs and Storage schemas are excluded.
        self.bytes = [
            (path, self.sdk.storage.from_("contracts").download(path)) for path in self.objects
        ]

    def sql(self, statement):
        if not self.created_database:
            raise LocalStackError("restore_database_not_created")
        return self.stack.docker(
            "exec",
            "-i",
            self.stack.db_container,
            "psql",
            "-X",
            "-q",
            "-At",
            "-U",
            "postgres",
            "--dbname",
            self.database,
            "--set",
            "ON_ERROR_STOP=1",
            "--set",
            "VERBOSITY=sqlstate",
            "--file",
            "-",
            input=statement,
        )

    def restore(self):
        if self.dump is None or self.bytes is None or self.created_database:
            raise LocalStackError("restore_requires_snapshot")
        self.stack.docker(
            "exec",
            self.stack.db_container,
            "createdb",
            "-U",
            "postgres",
            "--template",
            "template0",
            self.database,
        )
        self.created_database = True
        self.sql(
            "SET safenest.test_environment='disposable_local';\n"
            + (self.stack.backend / "migrations/tests/bootstrap_minimal_supabase.sql").read_text(
                encoding="utf-8"
            )
        )
        values = ",".join("('" + str(value) + "')" for value in self.auth_ids)
        self.sql(
            ("INSERT INTO auth.users(id) VALUES " + values + "; " if values else "")
            + "DROP SCHEMA public;"
        )
        # Original pg_dump ordering recreates schema/data/FKs/ACL; no manual constraint disable.
        restore_sql = app_only_dump(self.dump)
        try:
            self.sql(restore_sql)
        except LocalStackError as exc:
            # Operational diagnosis only, never echo SQL/data from the in-memory backup.
            detail = ""
            failed_line = re.search(r"_line_([0-9]+)$", str(exc))
            if failed_line:
                line = restore_sql.splitlines()[int(failed_line.group(1)) - 1]
                if line.startswith("ALTER DEFAULT PRIVILEGES"):
                    role = re.search(r"FOR ROLE ([a-z_]+) ", line)
                    name = (
                        role.group(1)
                        if role
                        and role.group(1)
                        in {
                            "postgres",
                            "supabase_admin",
                            "supabase_auth_admin",
                            "supabase_storage_admin",
                        }
                        else "other"
                    )
                    detail = "_default_acl_" + name
                elif line.startswith("GRANT "):
                    detail = "_grant"
                elif line.startswith("REVOKE "):
                    detail = "_revoke"
            raise LocalStackError("app_restore_" + str(exc) + detail) from None
        self.sdk.storage.create_bucket(self.bucket, options={"public": False})
        self.created_bucket = True
        for path, data in self.bytes:
            self.sdk.storage.from_(self.bucket).upload(
                path, data, file_options={"content-type": "application/octet-stream"}
            )

    def replay_and_check(self, owner, contract, review, source_deletion_id):
        owner, contract, review = (UUID(str(value)) for value in (owner, contract, review))
        source_deletion_id = UUID(str(source_deletion_id))
        if (
            self.stack.sql(
                f"SELECT count(*) FROM public.data_deletion_requests WHERE id='{source_deletion_id}' AND requester_id='{owner}' AND resource_id='{contract}' AND status='completed';"
            ).strip()
            != "1"
        ):
            raise LocalStackError("fresh_source_tombstone_required")
        # No HTTP server is attached to this DB. Demonstrate the stale snapshot would expose
        # the contract if someone opened traffic before replay; never serve this state.
        before = json.loads(
            self.sql(
                f"SET ROLE service_role; SELECT public.get_my_contract('{owner}','{contract}');"
            )
        )
        if before["contract_id"] != str(contract):
            raise LocalStackError("restore_snapshot_incorrect")
        deletion = self.sql(
            f"SET ROLE service_role; SELECT public.request_contract_deletion('{owner}','{contract}');"
        ).strip()
        deletion = UUID(deletion)
        # Fresh external tombstone is supplied after restore, through normal backend RPCs.
        # A new local request UUID is mapped to the original tombstone by the test caller.
        self.sql(f"""SET ROLE service_role;
            DO $$ BEGIN
                BEGIN PERFORM public.get_my_contract('{owner}','{contract}'); RAISE EXCEPTION 'Read exposed';
                EXCEPTION WHEN no_data_found THEN NULL; END;
                BEGIN PERFORM public.get_my_review('{owner}','{review}'); RAISE EXCEPTION 'Review exposed';
                EXCEPTION WHEN no_data_found THEN NULL; END;
                BEGIN PERFORM public.create_contract_review('{owner}','{contract}',repeat('7',64),repeat('8',64),'demo',3);
                    RAISE EXCEPTION 'New work accepted'; EXCEPTION WHEN no_data_found THEN NULL; END;
            END $$;""")
        claim = json.loads(
            self.sql("SET ROLE service_role; SELECT public.claim_contract_deletion(180);")
        )
        if claim["deletion_request_id"] != str(deletion) or set(claim["storage_paths"]) != set(
            self.objects
        ):
            raise LocalStackError("restore_deletion_manifest_mismatch")
        for path in claim["storage_paths"]:
            self.sdk.storage.from_(self.bucket).remove([path])
        token = UUID(claim["lease_token"])
        result = self.sql(
            f"SET ROLE service_role; SELECT public.finish_contract_deletion('{deletion}','{token}',true);"
        ).strip()
        if result != "t":
            raise LocalStackError("restore_deletion_not_completed")
        # Replaying the external tombstone remains idempotent even after content is purged.
        replay = self.sql(
            f"SET ROLE service_role; SELECT public.request_contract_deletion('{owner}','{contract}');"
        ).strip()
        remaining = self.sql(
            f"SELECT (SELECT count(*) FROM public.contracts WHERE id='{contract}') + (SELECT count(*) FROM public.contract_extractions WHERE contract_id='{contract}') + (SELECT count(*) FROM public.contract_reviews WHERE contract_id='{contract}') + (SELECT count(*) FROM public.review_runs WHERE contract_id='{contract}');"
        ).strip()
        if replay != str(deletion) or remaining != "0":
            raise LocalStackError("restore_tombstone_replay_failed")
        for path in self.objects:
            if self.sdk.storage.from_(self.bucket).list(path.rsplit("/", 1)[0]):
                raise LocalStackError("restore_bytes_remain")
        self.sql("""DO $$ BEGIN
            IF has_table_privilege('anon','public.contracts','SELECT') OR has_table_privilege('authenticated','public.contract_reviews','SELECT')
                OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.contract_reviews'::regclass)
            THEN RAISE EXCEPTION 'Restored ACL or RLS incorrect'; END IF;
        END $$;""")
        self.sql("""DO $$ DECLARE n text; BEGIN
            FOREACH n IN ARRAY ARRAY['review_runs','review_component_calls','review_report_provenance'] LOOP
                IF has_table_privilege('authenticated','public.'||n,'SELECT')
                    OR has_any_column_privilege('anon','public.'||n,'SELECT')
                    OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('public.'||n)::regclass)
                THEN RAISE EXCEPTION 'Restored provenance ACL or RLS incorrect'; END IF;
            END LOOP;
        END $$;""")
        return deletion

    def close(self):
        if not re.fullmatch(
            r"safenest_mvp_validation_restore_[0-9a-f]{32}", self.database
        ) or not re.fullmatch(r"demo-restore-[0-9a-f]{12}", self.bucket):
            raise LocalStackError("unsafe_restore_cleanup_target")
        try:
            if self.created_bucket:
                for path in self.objects:
                    self.sdk.storage.from_(self.bucket).remove([path])
                self.sdk.storage.delete_bucket(self.bucket)
                self.created_bucket = False
        finally:
            if self.created_database:
                self.stack.docker(
                    "exec", self.stack.db_container, "dropdb", "-U", "postgres", self.database
                )
                self.created_database = False
            self.dump = self.bytes = None
