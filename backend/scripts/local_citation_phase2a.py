"""Isolated Phase 2A prototype verification. No cloud/URL/target CLI argument.

Creates a new no-network, no-mount PostgreSQL container from an EXISTING image;
never attaches to the user's scratch project or reads dotenv/credentials.
"""

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from scripts.local_mvp_stack import CONTEXT, ENDPOINT, MIGRATIONS, clean_environment

IMAGE = "public.ecr.aws/supabase/postgres:17.11.0.006"
ROOT = Path(__file__).resolve().parents[1]
DRAFT = ROOT / "migrations/drafts/phase2a_citation_ledger.sql"
FIXTURE = ROOT / "migrations/drafts/tests/phase2a_fixture.sql"


class LocalCitationError(RuntimeError):
    """Safe phase identifier only; never dump SQL or transport output."""


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


class DisposableCitationDatabase:
    def __init__(self):
        self.identity = "safenest-citation-" + uuid4().hex
        self.database = "safenest_mvp_validation_" + uuid4().hex
        self.env = clean_environment()
        self.created = False
        self.checks = 0

    def command(self, *args, input=None, timeout=120, check=True):
        result = subprocess.run(args, input=input, text=True, encoding="utf-8", errors="replace",
                                capture_output=True, env=self.env, timeout=timeout, check=False)
        if check and result.returncode:
            state = re.search(r"ERROR:\s+([0-9A-Z]{5})", result.stderr)
            contexts = re.findall(r"PL/pgSQL function ([a-z0-9_.(), ]+) line ([0-9]+)", result.stderr)
            identifier = re.search(r'column reference "([a-z_]+)" is ambiguous', result.stderr)
            suffix = "_" + state[1] if state else ""
            suffix += "_" + identifier[1] if identifier else ""
            suffix += "_" + str(contexts) if contexts else ""
            raise LocalCitationError("local_command_failed" + suffix)
        return result

    def docker(self, *args, **kwargs):
        return self.command("docker", "--context", CONTEXT, *args, **kwargs)

    def start(self):
        endpoint = self.command("docker", "context", "inspect", CONTEXT, "--format", "{{.Endpoints.docker.Host}}").stdout.strip()
        if endpoint != ENDPOINT:
            raise LocalCitationError("nonlocal_docker_context")
        self.docker("image", "inspect", IMAGE)  # never download/install an image
        self.docker("run", "--detach", "--pull", "never", "--network", "none", "--user", "postgres",
                    "--name", self.identity, "--label", "safenest.phase2a=" + self.identity,
                    "--entrypoint", "/bin/sh", IMAGE, "-c",
                    "initdb -D /tmp/citation-data -U postgres --auth=trust >/tmp/init.log 2>&1 && "
                    "exec postgres -D /tmp/citation-data -k /tmp -c listen_addresses=''", timeout=60)
        self.created = True
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.docker("exec", self.identity, "pg_isready", "-h", "/tmp", "-U", "postgres", check=False).returncode == 0:
                break
            time.sleep(0.1)
        else:
            raise LocalCitationError("postgres_start_timeout")
        self.docker("exec", self.identity, "createdb", "-h", "/tmp", "-U", "postgres", self.database)
        self.sql("CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;")
        self.sql((ROOT / "migrations/tests/bootstrap_minimal_supabase.sql").read_text(encoding="utf-8"))
        for name in MIGRATIONS:
            self.sql((ROOT / "migrations" / name).read_text(encoding="utf-8"))
        self.sql((ROOT / "migrations/drafts/0003_legal_vector_corpus.sql").read_text(encoding="utf-8"))
        upgrade_checks(self)
        self.sql(FIXTURE.read_text(encoding="utf-8"))
        self.pass_check("fresh_0001_0014_vector_and_phase2a_draft")

    def sql(self, statement, *, app="phase2a", check=True):
        if not re.fullmatch(r"safenest_mvp_validation_[0-9a-f]{32}", self.database):
            raise LocalCitationError("unsafe_database")
        result = self.docker("exec", "-i", self.identity, "psql", "-h", "/tmp", "-X", "-q", "-At",
                             "-U", "postgres", "-d", self.database, "-v", "ON_ERROR_STOP=1",
                             "-v", "VERBOSITY=verbose", "-f", "-",
                             input="SET safenest.test_environment='disposable_local';SET application_name=" + literal(app) + ";" + statement,
                             check=check)
        return result.stdout.strip() if check else result

    def fixture(self, configured=True, with_reference=True):
        return json.loads(self.sql(f"SELECT safenest_private.phase2a_fixture({str(configured).lower()},{str(with_reference).lower()});"))

    def finish_sql(self, task, bundle=None):
        args = (literal(task["job_id"]), literal(task["lease_token"]), "'completed'", "NULL",
                literal(json.dumps(task["report"], ensure_ascii=False)) + "::jsonb",
                literal(json.dumps(task["bundle"] if bundle is None else bundle, ensure_ascii=False)) + "::jsonb")
        return "SELECT public.finish_review_job_v3(" + ",".join(args) + ");"

    def finish(self, task):
        return json.loads(self.sql("SET ROLE service_role;" + self.finish_sql(task)))["outcome"]

    def pass_check(self, label):
        self.checks += 1
        print("PASS " + label, flush=True)

    @contextmanager
    def scenario(self):
        """Clone only our own empty-fixture DB; no existing/scratch DB is touched."""
        base = self.database
        name = "safenest_mvp_validation_" + uuid4().hex
        self.docker("exec", self.identity, "createdb", "-h", "/tmp", "-U", "postgres", "-T", base, name)
        self.database = name
        try:
            yield
        finally:
            self.database = base
            self.docker("exec", self.identity, "dropdb", "-h", "/tmp", "-U", "postgres", name)

    def close(self):
        if self.created:
            metadata = json.loads(self.docker("inspect", self.identity).stdout)[0]
            if (metadata["Name"] != "/" + self.identity
                    or metadata["Config"]["Labels"].get("safenest.phase2a") != self.identity
                    or metadata["HostConfig"]["NetworkMode"] != "none"
                    or metadata["Mounts"]):
                raise LocalCitationError("unsafe_container_cleanup")
            self.docker("rm", "-f", self.identity)
            self.created = False
            self.pass_check("owned_disposable_container_removed")


def wait_for_lock(db, app):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if db.sql("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE application_name=" + literal(app) + " AND wait_event_type='Lock');") == "t":
            return
        time.sleep(0.02)
    raise LocalCitationError("expected_lock_wait_not_observed")


def concurrency_checks(db):
    # Interactive owner transaction holds a real row lock; release only after a
    # second backend is observed waiting in pg_stat_activity, not a timing guess.
    def held(statement):
        process = subprocess.Popen(["docker", "--context", CONTEXT, "exec", "-i", db.identity,
                                    "psql", "-h", "/tmp", "-X", "-q", "-At", "-U", "postgres",
                                    "-d", db.database, "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=sqlstate"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", env=db.env)
        process.stdin.write("BEGIN;SET application_name='phase2a-held';" + statement + "\n\\echo LOCKED\n")
        process.stdin.flush()
        while True:
            line = process.stdout.readline()
            if line.strip() == "LOCKED":
                break
            if not line:
                process.wait(timeout=15)
                raise LocalCitationError("lock_holder_failed")
        return process

    source = "'a2a00000-0000-4000-8000-000000000002'"
    def release(process):
        process.stdin.write("COMMIT;\n\\q\n")
        process.stdin.flush()
        process.wait(timeout=15)
        if process.returncode:
            raise LocalCitationError("lock_holder_commit_failed")

    def abort(process):
        if process.poll() is None:
            process.stdin.write("ROLLBACK;\n\\q\n")
            process.stdin.flush()
            process.wait(timeout=15)

    with ThreadPoolExecutor(max_workers=3) as pool:
        with db.scenario():
            task = db.fixture()
            lock = held("UPDATE public.legal_documents SET legal_status='unverified' WHERE id=" + source + ";")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task), app="withdraw-first")
                wait_for_lock(db, "withdraw-first")
                release(lock)
                assert json.loads(future.result(timeout=30))["outcome"] == "source_changed"
            finally:
                abort(lock)
            db.pass_check("withdrawal_before_finish_lock_rejected")
            db.sql("UPDATE public.legal_documents SET legal_status='verified_active' WHERE id=" + source + ";")
            assert db.finish(task) == "source_changed"
            db.pass_check("active_withdrawn_active_epoch_aba_rejected")
        with db.scenario():
            task = db.fixture()
            finish = db.finish_sql(task).removeprefix("SELECT ").removesuffix(";")
            lock = held("SET LOCAL ROLE service_role;DO $$ BEGIN IF (" + finish + ")->>'outcome'<>'accepted' THEN RAISE EXCEPTION 'Finish failed'; END IF; END $$;")
            try:
                future = pool.submit(db.sql, "UPDATE public.legal_documents SET legal_status='unverified' WHERE id=" + source + ";", app="finish-first")
                wait_for_lock(db, "finish-first")
                release(lock)
                future.result(timeout=30)
                assert db.finish(task) == "replayed"  # historical acceptance, not current freshness
            finally:
                abort(lock)
            db.pass_check("finish_before_withdrawal_serializes_and_replay_is_historical")
        with db.scenario():
            task = db.fixture()
            futures = [pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task)) for _ in range(2)]
            assert sorted(json.loads(f.result(timeout=30))["outcome"] for f in futures) == ["accepted", "replayed"]
            assert db.sql("SELECT count(*) FROM public.review_citation_attestations;") == "1"
            db.pass_check("concurrent_finish_single_accept_and_exact_replay")
        with db.scenario():
            task = db.fixture()
            lock = held("DO $$ BEGIN PERFORM 1 FROM public.contracts WHERE id=" + literal(task["contract_id"]) + " FOR UPDATE; END $$;")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task), app="lease-wait")
                wait_for_lock(db, "lease-wait")
                lock.stdin.write("UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=" + literal(task["job_id"]) + ";\n")
                lock.stdin.flush()
                release(lock)
                assert json.loads(future.result(timeout=30))["outcome"] == "stale"
            finally:
                abort(lock)
            db.pass_check("lease_expired_during_parent_lock_wait_rejected")
        with db.scenario():
            task = db.fixture()
            # Deliberate short synthetic lease; wait for observed server clock, not
            # a guessed scheduling delay, while finish is blocked on the source.
            until = db.sql("UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()+interval '3 seconds' WHERE id=" + literal(task["job_id"]) + " RETURNING lease_expires_at;")
            lock = held("DO $$ BEGIN PERFORM 1 FROM public.legal_documents WHERE id=" + source + " FOR UPDATE; END $$;")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task), app="source-lease-wait")
                wait_for_lock(db, "source-lease-wait")
                deadline = time.monotonic() + 10
                while db.sql("SELECT clock_timestamp()>" + literal(until) + "::timestamptz;") != "t":
                    if time.monotonic() >= deadline:
                        raise LocalCitationError("server_clock_deadline")
                    time.sleep(0.02)
                release(lock)
                assert json.loads(future.result(timeout=30))["outcome"] == "stale"
            finally:
                abort(lock)
            db.pass_check("lease_rechecked_after_source_lock_wait")
        with db.scenario():
            task = db.fixture()
            finish = db.finish_sql(task).removeprefix("SELECT ").removesuffix(";")
            lock = held("SET LOCAL ROLE service_role;DO $$ BEGIN PERFORM " + finish + "; END $$;")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;SELECT public.request_contract_deletion('a2a00000-0000-4000-8000-000000000001'," + literal(task["contract_id"]) + ");", app="delete-wait")
                wait_for_lock(db, "delete-wait")
                release(lock)
                future.result(timeout=30)
                assert db.finish(task) == "deleted"
                assert db.sql("SELECT result_json IS NULL FROM public.contract_reviews WHERE id=" + literal(task["review_id"]) + ";") == "t"
            finally:
                abort(lock)
            db.pass_check("finish_and_deletion_parent_lock_order_no_resurrection")
        with db.scenario():
            task = db.fixture()
            lock = held("UPDATE safenest_private.legal_manifest_releases SET approved=false;")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task), app="registry-wait")
                wait_for_lock(db, "registry-wait")
                release(lock)
                assert json.loads(future.result(timeout=30))["outcome"] == "source_changed"
            finally:
                abort(lock)
            db.pass_check("registry_withdrawal_wait_rechecks_epoch_and_approval")
        with db.scenario():
            task = db.fixture()
            finish = db.finish_sql(task).removeprefix("SELECT ").removesuffix(";")
            lock = held("SET LOCAL ROLE service_role;DO $$ BEGIN PERFORM " + finish + "; END $$;")
            try:
                future = pool.submit(db.sql, "DELETE FROM public.legal_chunks WHERE id='a2a00000-0000-4000-8000-000000000003';",
                                     app="child-guard-wait", check=False)
                wait_for_lock(db, "child-guard-wait")
                release(lock)
                response = future.result(timeout=30)
                assert response.returncode != 0 and "23514" in response.stderr
                assert db.sql("SELECT count(*) FROM public.review_citation_evidence_chunks;") == "1"
            finally:
                abort(lock)
            db.pass_check("corpus_child_trigger_parent_lock_conflicts_and_rejects_mutation")
        with db.scenario():
            task = db.fixture()
            finish = db.finish_sql(task).removeprefix("SELECT ").removesuffix(";")
            lock = held("SET LOCAL ROLE service_role;DO $$ BEGIN PERFORM " + finish + "; END $$;")
            assert db.sql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name='phase2a-held' AND datname=current_database();") == "t"
            # An idle psql reads stdin, not its server socket. Send a query so it
            # observes PostgreSQL's FATAL disconnect, rather than waiting on EOF.
            lock.stdin.write("SELECT 1;\n")
            lock.stdin.flush()
            lock.wait(timeout=15)
            assert lock.returncode != 0
            assert db.sql("SELECT count(*) FROM public.review_citation_attestations;") == "0"
            assert db.sql("SELECT count(*) FROM public.review_report_provenance;") == "0"
            assert db.finish(task) == "accepted"
            db.pass_check("terminated_finalizer_backend_rolls_back_then_retries")
        with db.scenario():
            task = multi_source_fixture(db)
            assert db.finish(task) == "accepted"
            assert db.sql("SELECT count(*) FROM public.review_citation_evidence_chunks;") == "2"
            task = json.loads(db.sql("SELECT safenest_private.phase2a_fixture(true,true,false,'a2a00000-0000-4000-8000-000000000008','a2a00000-0000-4000-8000-000000000009');"))
            lock = held("UPDATE public.legal_documents SET legal_status='unverified' WHERE id=" + source + ";")
            try:
                future = pool.submit(db.sql, "SET ROLE service_role;" + db.finish_sql(task), app="multi-source-wait")
                wait_for_lock(db, "multi-source-wait")
                # Report lists source 2 FIRST. The finalizer must lock source 1
                # first, otherwise this second curation UPDATE would deadlock.
                lock.stdin.write("SET LOCAL lock_timeout='5s';UPDATE public.legal_documents SET legal_status='unverified' WHERE id='a2a00000-0000-4000-8000-000000000006';\n")
                lock.stdin.flush()
                release(lock)
                assert json.loads(future.result(timeout=30))["outcome"] == "source_changed"
            finally:
                abort(lock)
            db.pass_check("multi_document_sorted_locks_despite_reversed_reference_order")


def multi_source_fixture(db):
    db.sql("""
    INSERT INTO public.legal_documents(id,document_number,title,issuing_authority,official_source_url,source_sha256,corpus_version,effective_from)
    VALUES('a2a00000-0000-4000-8000-000000000006','[DEMO] 2','[DEMO] Second synthetic source','[DEMO] Test curator',
        'https://example.invalid/demo/2',repeat('c',64),'demo-corpus-v1','2020-01-01');
    INSERT INTO public.legal_chunks(id,legal_document_id,corpus_version,chunk_index,article_number,chunk_text,content_sha256)
    VALUES('a2a00000-0000-4000-8000-000000000007','a2a00000-0000-4000-8000-000000000006','demo-corpus-v1',0,'1','[DEMO] Second complete context',repeat('0',64));
    INSERT INTO public.legal_chunk_embeddings(legal_chunk_id,corpus_version,chunk_sha256,embedding,embedding_model,model_revision,
        preprocessing_version,segmenter_id,segmenter_version,input_token_count)
    SELECT c.id,c.corpus_version,c.content_sha256,e.embedding,e.embedding_model,e.model_revision,e.preprocessing_version,e.segmenter_id,e.segmenter_version,e.input_token_count
        FROM public.legal_chunks c CROSS JOIN public.legal_chunk_embeddings e WHERE c.id='a2a00000-0000-4000-8000-000000000007';
    UPDATE public.legal_documents SET legal_status='verified_active',verified_by='a2a00000-0000-4000-8000-000000000001',verified_at=clock_timestamp()
        WHERE id='a2a00000-0000-4000-8000-000000000006';
    INSERT INTO safenest_private.legal_manifest_releases(id,corpus_version,artifact,approved)
    SELECT 'a2a00000-0000-4000-8000-000000000008',m.corpus_version,jsonb_set(m.artifact,'{citations}',jsonb_build_array(
        jsonb_build_object('context_complete',true,'legal_document_id',d.id,'source_sha256',d.source_sha256,'approval_epoch',a.approval_epoch,
            'article_number','1','clause_number',NULL,'reference',jsonb_build_object('legal_document_id',d.id,'document_number',d.document_number,
                'article_number','1','clause_number',NULL,'source_url',d.official_source_url,'corpus_version',d.corpus_version),
            'chunks',jsonb_build_array(jsonb_build_object('legal_chunk_id',c.id,'content_sha256',c.content_sha256,'chunk_index',0,'article_number','1','clause_number',NULL))),
        m.artifact->'citations'->0)),true
    FROM safenest_private.legal_manifest_releases m CROSS JOIN public.legal_documents d JOIN public.legal_chunks c ON c.legal_document_id=d.id
        JOIN safenest_private.legal_source_approvals a ON a.legal_document_id=d.id
    WHERE m.id='a2a00000-0000-4000-8000-000000000004' AND d.id='a2a00000-0000-4000-8000-000000000006';
    INSERT INTO safenest_private.legal_policy_releases(id,corpus_version,artifact,approved)
    SELECT 'a2a00000-0000-4000-8000-000000000009',corpus_version,jsonb_build_object('kind','synthetic-reviewed-allowlist-v1','manifest_digest',digest),true
        FROM safenest_private.legal_manifest_releases WHERE id='a2a00000-0000-4000-8000-000000000008';
    """)
    return json.loads(db.sql("SELECT safenest_private.phase2a_fixture(true,true,false,'a2a00000-0000-4000-8000-000000000008','a2a00000-0000-4000-8000-000000000009');"))


def restore_checks(db):
    """App-only synthetic dump; quarantine has no network or running workers.

    Reconciliation uses externally captured newer tombstones/negative source state.
    This is a fixture algorithm, NOT an approved production restore procedure.
    """
    with db.scenario():
        task = db.fixture()
        assert db.finish(task) == "accepted"
        base = db.database
        if db.sql("SELECT EXISTS(SELECT 1 FROM pg_namespace n,LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='public' AND a.grantee=0 AND a.privilege_type='USAGE');") != "t":
            raise LocalCitationError("unexpected_source_public_schema_acl")
        dumped = db.docker("exec", db.identity, "pg_dump", "-h", "/tmp", "-U", "postgres",
                           "--no-owner", "--schema=public", "--schema=safenest_private",
                           "--schema=auth", base).stdout
        db.sql("SELECT public.release_review_execution(" + ",".join(literal(task[k]) for k in
               ("execution_id", "lease_token", "host_id", "job_id", "contract_id")) + ");")
        tombstone = db.sql("SELECT public.request_contract_deletion('a2a00000-0000-4000-8000-000000000001'," + literal(task["contract_id"]) + ");")
        db.sql("UPDATE public.legal_documents SET legal_status='unverified';")
        newest_epoch = db.sql("SELECT approval_epoch FROM safenest_private.legal_source_approvals;")
        restored = "safenest_mvp_validation_" + uuid4().hex
        db.docker("exec", db.identity, "createdb", "-h", "/tmp", "-U", "postgres", "-T", "template0", restored)
        db.database = restored
        try:
            # Application-schema dumps do not carry extension definitions. Install
            # the exact local prerequisite before restoring vector-typed objects.
            db.sql("DROP SCHEMA public;CREATE SCHEMA extensions;CREATE EXTENSION vector WITH SCHEMA extensions;"
                   "GRANT USAGE ON SCHEMA extensions TO anon,authenticated,service_role;" + dumped)
            # pg_dump omits the database's initprivs for public. Recreate the
            # observed baseline USAGE, never table/column/curation privileges.
            db.sql("GRANT USAGE ON SCHEMA public TO PUBLIC;")
            assert db.sql("SELECT count(*) FROM public.review_citation_evidence_chunks;") == "1"
            db.pass_check("synthetic_dump_restore_keeps_registry_and_evidence")
            # BEFORE any traffic/worker, replay negative state from outside backup.
            db.sql("SELECT public.request_contract_deletion('a2a00000-0000-4000-8000-000000000001'," + literal(task["contract_id"]) + ");")
            db.sql("UPDATE public.legal_documents SET legal_status='unverified';")
            assert db.finish(task) == "deleted"
            assert db.sql("SELECT count(*) FROM public.legal_retrieval_embeddings;") == "0"
            assert db.sql("SELECT approval_epoch>=" + newest_epoch + " FROM safenest_private.legal_source_approvals;") == "t"
            assert db.sql("SELECT count(*) FROM public.data_deletion_requests WHERE resource_id=" + literal(task["contract_id"]) + ";") == "1"
            assert tombstone  # original opaque tombstone retained outside the dump
            db.pass_check("quarantined_restore_replays_newer_deletion_and_withdrawal")
        finally:
            db.database = base
            db.docker("exec", db.identity, "dropdb", "-h", "/tmp", "-U", "postgres", restored)


def upgrade_checks(db):
    """Install over real pre-draft history, never forge a historical attestation."""
    db.sql("""
    INSERT INTO auth.users(id) VALUES('a2b00000-0000-4000-8000-000000000001');
    INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
    VALUES('a2b00000-0000-4000-8000-000000000002','a2b00000-0000-4000-8000-000000000001',
    'a2b00000-0000-4000-8000-000000000001/a2b00000-0000-4000-8000-000000000002/source.jpg','[DEMO].jpg','image/jpeg',3);
    UPDATE public.contracts SET upload_status='ready';
    DO $$ DECLARE t jsonb; event jsonb; candidate uuid:=gen_random_uuid(); validation uuid:=gen_random_uuid();
        host uuid:=gen_random_uuid(); execution uuid:=gen_random_uuid(); job uuid; token uuid; artifact jsonb;
    BEGIN
        PERFORM public.create_contract_review('a2b00000-0000-4000-8000-000000000001','a2b00000-0000-4000-8000-000000000002',
            repeat('a',64),repeat('b',64),'demo-corpus-v1',3);
        t:=public.claim_review_job_v2(host,180); job:=(t->>'job_id')::uuid;token:=(t->>'lease_token')::uuid;
        PERFORM public.activate_review_execution(execution,job,token,host);
        artifact:='{"schema_version":"1.0","corpus_version":"demo-corpus-v1","input_quality":"acceptable","findings":[]}';
        event:=jsonb_build_object('kind','start','call_id',candidate,'operation_id',candidate,'provider_attempt',1,'generation_index',0,
            'metadata',jsonb_build_object('stage','mock','provider','mock','pipeline_version','historical-test'));
        PERFORM public.record_review_component_event(job,token,event);
        PERFORM public.record_review_component_event(job,token,event-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded','revision_status','not_applicable'));
        event:=jsonb_build_object('kind','start','call_id',validation,'operation_id',validation,'provider_attempt',1,'generation_index',0,
            'candidate_call_id',candidate,'metadata',jsonb_build_object('stage','backend_validation','provider','backend','pipeline_version','historical-test'));
        PERFORM public.record_review_component_event(job,token,event);
        PERFORM public.record_review_component_event(job,token,event-'metadata'||jsonb_build_object('kind','finish','outcome','succeeded',
            'revision_status','not_applicable','artifact_digest',encode(sha256(convert_to(safenest_private.canonical_review_json(artifact),'UTF8')),'hex')));
        IF NOT public.finish_review_job(job,token,'completed',NULL,artifact) THEN RAISE EXCEPTION 'History fixture failed'; END IF;
        PERFORM public.release_review_execution(execution,token,host,job,'a2b00000-0000-4000-8000-000000000002');
    END $$;
    """)
    snapshot = """SELECT md5(jsonb_build_object(
        'reviews',(SELECT jsonb_agg(to_jsonb(t) ORDER BY id) FROM public.contract_reviews t),
        'runs',(SELECT jsonb_agg(to_jsonb(t) ORDER BY id) FROM public.review_runs t),
        'provenance',(SELECT jsonb_agg(to_jsonb(t) ORDER BY review_id) FROM public.review_report_provenance t)
        )::text);"""
    before = db.sql(snapshot)
    with db.scenario():
        db.sql("""SELECT public.create_contract_review('a2b00000-0000-4000-8000-000000000001',
        'a2b00000-0000-4000-8000-000000000002',repeat('c',64),repeat('d',64),'demo-corpus-v1',3);
        SELECT public.claim_review_job_v2(gen_random_uuid(),180);""")
        result = db.sql(DRAFT.read_text(encoding="utf-8"), check=False)
        assert result.returncode != 0 and "55000" in result.stderr
        assert db.sql("SELECT to_regclass('public.review_citation_attestations') IS NULL;") == "t"
        db.pass_check("upgrade_refuses_active_jobs_and_rolls_back_ddl")
    db.sql(DRAFT.read_text(encoding="utf-8"))
    assert db.sql(snapshot) == before
    assert db.sql("SELECT count(*) FROM public.review_citation_attestations;") == "0"
    db.pass_check("historical_report_and_provenance_unchanged_no_evidence_backfill")
    db.sql("""SELECT public.request_contract_deletion('a2b00000-0000-4000-8000-000000000001','a2b00000-0000-4000-8000-000000000002');
    UPDATE public.review_jobs SET quiescence_until=clock_timestamp()-interval '1 second';
    DO $$ DECLARE d jsonb; BEGIN d:=public.claim_contract_deletion(180);
        IF NOT public.finish_contract_deletion((d->>'deletion_request_id')::uuid,(d->>'lease_token')::uuid,true) THEN
            RAISE EXCEPTION 'Historical contract purge failed'; END IF;
    END $$;""")


def protocol_checks(db):
    from app.schemas.citation_evidence import CitationEvidenceBundle
    from app.schemas.reviews import ContractReviewReport
    from app.services.citation_evidence import evidence_digest, validate_report_binding

    with db.scenario():
        task = db.fixture()
        bundle = CitationEvidenceBundle.model_validate(task["bundle"])
        validate_report_binding(ContractReviewReport.model_validate(task["report"]), bundle)
        assert db.sql("SELECT safenest_private.citation_digest(" + literal(json.dumps(task["bundle"])) + "::jsonb);") == evidence_digest(bundle)
        db.pass_check("python_sql_canonical_evidence_and_report_binding_agree")
        assert db.finish(task) == "accepted"
        # Whole transaction lost before COMMIT must leave no report/ledger.
        # Exact replay after a committed but lost ACK is covered by smoke/concurrency.
    with db.scenario():
        task = db.fixture()
        before = db.sql("SELECT count(*) FROM public.review_citation_attestations;")
        db.sql("BEGIN;SET LOCAL ROLE service_role;" + db.finish_sql(task) + "ROLLBACK;")
        assert db.sql("SELECT count(*) FROM public.review_citation_attestations;") == before
        assert db.sql("SELECT outcome FROM public.review_runs WHERE id=" + literal(task["run_id"]) + ";") == "running"
        assert db.finish(task) == "accepted"
        db.pass_check("uncommitted_crash_rollback_then_same_run_retry")


def main():
    db = DisposableCitationDatabase()
    try:
        db.start()
        smoke = ROOT / "migrations/drafts/tests/phase2a_citation_smoke.sql"
        db.sql(smoke.read_text(encoding="utf-8"))
        db.pass_check("transactional_sql_smoke_and_rollback_postcheck")
        protocol_checks(db)
        concurrency_checks(db)
        restore_checks(db)
        print(f"PASS phase2a_checks_before_cleanup={db.checks}", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
