"""Opt-in B3: real Auth/PostgREST/Storage + synthetic B1/B2/v3 orchestration.

Not a production worker, real OCR/LLM, legal policy or B4/B5 acceptance.
"""

import argparse
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
from postgrest.exceptions import APIError
from supabase import ClientOptions, create_client

from scripts.local_citation_stack import B3StackError, LocalCitationStack
from scripts.test_local_mvp_http import application_environment, demo_pdf

OWNER = "a2a00000-0000-4000-8000-000000000001"
MANIFEST = "b2b00000-0000-4000-8000-000000000004"
POLICY = "b2b00000-0000-4000-8000-000000000005"
SOURCE = "b2b00000-0000-4000-8000-000000000001"


class SyntheticB3Adapter:
    """Fake candidate/extraction only; NO OCR, model or provider invocation."""

    def __init__(self, stage):
        self.stage = stage

    def analyze(self, context, *, regeneration=False):
        import fitz

        from app.integrations.ai.adapter import PipelineOutput
        from app.integrations.ai.provenance import ComponentMetadata, operation
        from app.tests.test_legal_resolver_worker import legal_candidate
        from app.tests.test_review_models import evidence

        with operation(
            ComponentMetadata(
                stage="pdf_extraction",
                provider="pymupdf",
                pipeline_version="synthetic-b3-extract-v1",
                corpus_version=context.corpus_version,
            )
        ):
            with fitz.open(stream=context.source_bytes, filetype="pdf") as pdf:
                pages = {i + 1: page.get_text() for i, page in enumerate(pdf)}
        data = deepcopy(legal_candidate())
        data["findings"][0]["quote_candidate_text"] = (
            "[DEMO] Synthetic rental agreement for local integration only."
        )
        with operation(
            ComponentMetadata(
                stage=self.stage,
                provider="mock" if self.stage == "mock" else "synthetic",
                requested_model=None if self.stage == "mock" else "synthetic-b3-not-a-provider",
                prompt_version=None if self.stage == "mock" else "synthetic-v1",
                pipeline_version="synthetic-b3-v1",
                corpus_version=context.corpus_version,
            )
        ):
            return PipelineOutput(data, evidence(pages=pages))


class FaultAcknowledgements:
    """Simulate lost/malformed response AFTER real DB event persistence."""

    def __init__(self, validation, mode):
        self.validation, self.mode = validation, mode

    def rpc(self, name, **args):
        acknowledged = self.validation.rpc(name, **args)
        event = args["p_event"]
        if (event.get("metadata") or {}).get("stage") == "backend_validation" or (
            event["kind"] == "finish" and event.get("artifact_digest")
        ):
            return False if self.mode == "lost" else {"accepted": acknowledged}
        return acknowledged


class B3Validation:
    def __init__(self, stack):
        self.stack = stack
        self.stage = "setup"
        self.passed = []
        self.tasks = []
        self.contracts = []
        self.deletion_requested = set()

    def check(self, name, condition):
        self.stage = name
        if not condition:
            raise B3StackError(name)
        self.passed.append(name)
        print("PASS " + name, flush=True)

    def rpc(self, name, **args):
        return self.sdk.rpc(name, args).execute().data

    def deny(self, callback, name):
        try:
            callback()
        except APIError as exc:
            self.check(name, exc.code in {"42501", "PGRST301", "PGRST302", "PGRST202"})
        else:
            self.check(name, False)

    @contextmanager
    def api(self):
        import uvicorn

        from app.main import create_app

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        self.api_url = "http://127.0.0.1:" + str(listener.getsockname()[1])
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(), log_level="critical", access_log=False, proxy_headers=False
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if time.monotonic() > deadline or not thread.is_alive():
                    raise B3StackError("api_not_ready")
                time.sleep(0.05)
            with httpx.Client(base_url=self.api_url, timeout=30, trust_env=False) as self.http:
                yield
        finally:
            server.should_exit = True
            thread.join(timeout=35)
            listener.close()
            if thread.is_alive():
                raise B3StackError("api_cleanup_incomplete")

    def request(self, method, path, status, *, actor="owner", **kwargs):
        headers = kwargs.pop("headers", {})
        if actor:
            headers = headers | {"Authorization": "Bearer " + self.tokens[actor]}
        response = self.http.request(method, "/api/v1" + path, headers=headers, **kwargs)
        self.check(
            "http_" + method.lower() + "_" + str(len(self.passed)), response.status_code == status
        )
        return response

    def new_task(self):
        pdf = demo_pdf()
        uploaded = self.request(
            "POST", "/contracts", 201, files={"file": ("[DEMO] B3.pdf", pdf, "application/pdf")}
        ).json()
        cid = uploaded["contract_id"]
        self.contracts.append(cid)
        review = self.request(
            "POST",
            "/contracts/" + cid + "/reviews",
            202,
            headers={"Idempotency-Key": str(uuid4())},
            json={},
        ).json()
        host, execution = uuid4(), uuid4()
        task = self.rpc(
            "claim_review_job_v3",
            p_worker_id=str(host),
            p_lease_seconds=180,
            p_policy_id=POLICY,
            p_manifest_id=MANIFEST,
        )
        self.check(
            "claim_bound_to_uploaded_contract_" + str(len(self.tasks)),
            task["contract_id"] == cid and task["review_id"] == review["review_id"],
        )
        self.check(
            "activate_" + str(len(self.tasks)),
            self.rpc(
                "activate_review_execution",
                p_execution_id=str(execution),
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_host_id=str(host),
            )
            is True,
        )
        task.update(execution_id=str(execution), host_id=str(host))
        self.tasks.append(task)
        return task, pdf

    def release(self, task):
        self.check(
            "release_" + str(len(self.passed)),
            self.rpc(
                "release_review_execution",
                p_execution_id=task["execution_id"],
                p_lease_token=task["lease_token"],
                p_host_id=task["host_id"],
                p_job_id=task["job_id"],
                p_contract_id=task["contract_id"],
            )
            is True,
        )

    def load(self, task):
        from app.repositories.legal_registry import LegalRegistryRepository
        from app.schemas.legal_registry import RegistryScope
        from app.services.legal_registry import TrustedRegistryLoader

        scope = RegistryScope.model_validate({key: task[key] for key in RegistryScope.model_fields})
        return TrustedRegistryLoader(LegalRegistryRepository(self.sdk)).load(scope)

    def assemble(self, task, *, stage="llm_generation", ack=None):
        self.stage = "assemble_" + stage
        from app.integrations.ai.adapter import AnalysisContext
        from app.integrations.ai.provenance import tracing
        from app.repositories.reviews import ReviewRepository
        from app.services.review_citations import generate_citation_review
        from app.workers.provenance import ProvenanceRecorder

        loaded = self.load(task)
        source = self.sdk.storage.from_("contracts").download(
            OWNER + "/" + task["contract_id"] + "/source.pdf"
        )
        context = AnalysisContext(
            UUID(task["review_id"]),
            UUID(task["contract_id"]),
            task["corpus_version"],
            source,
            "application/pdf",
            30,
            run_id=UUID(task["run_id"]),
        )
        adapter = SyntheticB3Adapter(stage)
        recorder = ProvenanceRecorder(
            ack or ReviewRepository(self.sdk),
            SimpleNamespace(
                **{
                    k: UUID(v) if k.endswith("_id") or k == "lease_token" else v
                    for k, v in task.items()
                    if k
                    in {
                        "job_id",
                        "lease_token",
                        "review_id",
                        "run_id",
                        "contract_id",
                        "corpus_version",
                    }
                }
            ),
            citation_context=loaded.identity.context,
        )
        with tracing(recorder):
            result = generate_citation_review(adapter, context, loaded.identity, loaded.snapshot)
        return result, loaded

    def setup(self):
        options = ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            postgrest_client_timeout=20,
            storage_client_timeout=20,
        )
        self.sdk = create_client(self.stack.url, self.stack.service, options=options)
        self.tokens, self.users = {}, {}
        for actor in ("owner", "other"):
            password, email = (
                secrets.token_urlsafe(32),
                "demo-b3-" + uuid4().hex + "@example.invalid",
            )
            attributes = {"email": email, "password": password, "email_confirm": True}
            if actor == "owner":
                attributes["id"] = OWNER
            created = self.sdk.auth.admin.create_user(attributes)
            self.users[actor] = str(created.user.id)
            auth = create_client(self.stack.url, self.stack.anon, options=options)
            self.tokens[actor] = auth.auth.sign_in_with_password(
                {"email": email, "password": password}
            ).session.access_token
        self.check("gotrue_created_expected_synthetic_owner", self.users["owner"] == OWNER)
        self.sdk.storage.create_bucket("contracts", options={"public": False})
        self.stack.sql(
            (self.stack.backend / "migrations/drafts/tests/phase2b_registry_fixture.sql").read_text(
                encoding="utf-8"
            )
        )
        self.stack.sql(
            (self.stack.backend / "migrations/drafts/tests/phase2b_b3_smoke.sql").read_text(
                encoding="utf-8"
            )
        )
        self.check("sql_catalog_rpc_acl_rls_smoke", True)
        env = application_environment(
            self.stack, self.stack.url, self.stack.anon, self.stack.service
        )
        env["REVIEW_CORPUS_VERSION"] = "demo-corpus-v1"
        os.environ.update(env)

    def schema_cache(self):
        # No vendor DDL event trigger is installed here: explicit NOTIFY is tested.
        self.stack.sql(
            "CREATE FUNCTION public.b3_database_identity() RETURNS jsonb LANGUAGE sql SET search_path='' AS $$ SELECT jsonb_build_object('database',current_database(),'environment',current_setting('safenest.test_environment',true)) $$; REVOKE ALL ON FUNCTION public.b3_database_identity() FROM PUBLIC,anon,authenticated; GRANT EXECUTE ON FUNCTION public.b3_database_identity() TO service_role;"
        )
        self.deny(lambda: self.rpc("b3_database_identity"), "postgrest_cache_miss_is_not_empty")
        self.stack.sql("NOTIFY pgrst,'reload schema';")
        deadline = time.monotonic() + 15
        while True:
            try:
                result = self.rpc("b3_database_identity")
                break
            except APIError:
                if time.monotonic() > deadline:
                    raise B3StackError("schema_cache_not_refreshed") from None
                time.sleep(0.1)
        self.check(
            "postgrest_exact_named_database_and_guard",
            result == {"database": self.stack.database, "environment": "disposable_local"},
        )
        self.check(
            "gotrue_storage_rows_in_same_named_database",
            self.stack.sql(
                "SELECT (SELECT count(*) FROM auth.users)=2 AND EXISTS(SELECT 1 FROM storage.buckets WHERE id='contracts' AND NOT public);"
            )
            == "t",
        )
        self.check(
            "service_connections_only_named_database",
            self.stack.sql(
                "SELECT count(*) FROM pg_stat_activity WHERE usename IN ('supabase_auth_admin','supabase_storage_admin','authenticator') AND datname<>current_database();"
            )
            == "0",
        )
        self.check(
            "postgres_database_not_used_for_service_tables",
            self.stack.sql(
                "SELECT to_regclass('auth.users') IS NULL AND to_regclass('storage.objects') IS NULL AND to_regclass('public.contracts') IS NULL;",
                database="postgres",
            )
            == "t",
        )

    def scenarios(self):
        from app.integrations.ai.provenance import ProvenanceError
        from app.repositories.citation_ledger import CitationLedgerRepository
        from app.repositories.legal_registry import RegistryReadError
        from app.services.citation_evidence import CitationEvidenceError

        ledger = CitationLedgerRepository(self.sdk)
        self.request("GET", "/contracts", 401, actor=None)
        self.tokens["invalid"] = "not-a-valid-jwt"
        self.request("GET", "/contracts", 401, actor="invalid")
        task, pdf = self.new_task()
        for path in ("/contracts/" + task["contract_id"], "/reviews/" + task["review_id"]):
            self.request("GET", path, 404, actor="other")
        object_name = OWNER + "/" + task["contract_id"] + "/source.pdf"
        self.check(
            "storage_real_pdf_roundtrip",
            self.sdk.storage.from_("contracts").download(object_name) == pdf,
        )
        self.check(
            "metadata_owner_and_server_generated_path",
            self.stack.sql(
                "SELECT owner_id='"
                + OWNER
                + "'::uuid AND storage_path='"
                + object_name
                + "' AND upload_status='ready' FROM public.contracts WHERE id='"
                + task["contract_id"]
                + "';"
            )
            == "t",
        )
        with httpx.Client(trust_env=False, timeout=20) as http:
            response = http.get(
                self.stack.url + "/storage/v1/object/public/contracts/" + object_name
            )
            self.check("anonymous_private_storage_denied", response.status_code != 200)
        user_sdk = create_client(
            self.stack.url,
            self.stack.anon,
            options=ClientOptions(auto_refresh_token=False, persist_session=False),
        )
        user_sdk.postgrest.auth(self.tokens["owner"])
        for name, args in [
            (
                "claim_review_job_v3",
                {
                    "p_worker_id": str(uuid4()),
                    "p_lease_seconds": 60,
                    "p_policy_id": POLICY,
                    "p_manifest_id": MANIFEST,
                },
            ),
            (
                "read_trusted_registry_b2",
                {
                    "p_job_id": task["job_id"],
                    "p_lease_token": task["lease_token"],
                    "p_execution_id": task["execution_id"],
                },
            ),
            (
                "record_citation_validation",
                {
                    "p_job_id": task["job_id"],
                    "p_lease_token": task["lease_token"],
                    "p_validation_call_id": str(uuid4()),
                    "p_report_digest": "a" * 64,
                    "p_evidence_digest": "b" * 64,
                },
            ),
            (
                "finish_review_job_v3",
                {
                    "p_job_id": task["job_id"],
                    "p_lease_token": task["lease_token"],
                    "p_status": "completed",
                    "p_error_code": None,
                    "p_report": {},
                    "p_bundle": {},
                },
            ),
        ]:
            self.deny(
                lambda n=name, a=args: user_sdk.rpc(n, a).execute(), "user_jwt_denied_" + name
            )
        self.deny(
            lambda: self.sdk.table("legal_documents").select("id").execute(),
            "service_direct_corpus_select_denied",
        )
        with httpx.Client(trust_env=False, timeout=20) as http:
            response = http.get(
                self.stack.url + "/rest/v1/legal_policy_releases",
                headers={
                    "apikey": self.stack.service,
                    "Authorization": "Bearer " + self.stack.service,
                    "Accept-Profile": "safenest_private",
                },
            )
            self.check(
                "private_registry_schema_not_exposed", response.status_code in {400, 404, 406}
            )
        for field in ("job_id", "lease_token", "execution_id"):
            try:
                self.load(task | {field: str(uuid4())})
            except RegistryReadError:
                self.check("registry_wrong_" + field + "_denied", True)
            else:
                self.check("registry_wrong_" + field + "_denied", False)
        for field in ("run_id", "review_id", "contract_id", "corpus_version"):
            try:
                self.load(
                    task | {field: "demo-wrong" if field == "corpus_version" else str(uuid4())}
                )
            except RegistryReadError:
                self.check("frozen_" + field + "_assertion", True)
            else:
                self.check("frozen_" + field + "_assertion", False)
        result, loaded = self.assemble(task)
        self.check(
            "b1_same_snapshot_evidence_and_report",
            result.bundle.context == loaded.identity.context
            and len(result.bundle.findings[0].references[0].chunks) == 2
            and result.report.schema_version == "1.0",
        )
        self.check(
            "real_parent_validation_ack_identity",
            self.stack.sql(
                "SELECT count(*) FROM public.review_component_calls WHERE id='"
                + str(result.validation.call_id)
                + "' AND stage='backend_validation' AND outcome='succeeded';"
            )
            == "1",
        )
        try:
            ledger.acknowledge(
                UUID(task["job_id"]),
                UUID(task["lease_token"]),
                replace(result.validation, call_id=uuid4()),
                result.report,
                result.bundle,
            )
        except (CitationEvidenceError, TypeError):
            self.check("forged_parent_receipt_rejected", True)
        else:
            self.check("forged_parent_receipt_rejected", False)
        try:
            self.rpc(
                "record_citation_validation",
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_validation_call_id=str(uuid4()),
                p_report_digest=result.bundle.report_digest,
                p_evidence_digest=result.digest,
            )
        except APIError as exc:
            # Phase 2A explicitly raises 23514 for an unknown validation-call ID.
            self.check("database_rejects_forged_validation_call_id", exc.code == "23514")
        else:
            self.check("database_rejects_forged_validation_call_id", False)
        try:
            self.rpc(
                "finish_review_job",
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_status="completed",
                p_error_code=None,
                p_report=result.report.model_dump(mode="json"),
            )
        except APIError as exc:
            # Exact SQLSTATE declared by the existing Phase 2A wrapper.
            self.check("legacy_finish_cannot_bypass_citation_ledger", exc.code == "23514")
        else:
            self.check("legacy_finish_cannot_bypass_citation_ledger", False)
        ledger.acknowledge(
            UUID(task["job_id"]),
            UUID(task["lease_token"]),
            result.validation,
            result.report,
            result.bundle,
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(
                    ledger.finish,
                    UUID(task["job_id"]),
                    UUID(task["lease_token"]),
                    result.report,
                    result.bundle,
                )
                for _ in range(2)
            ]
            outcomes = sorted(f.result(timeout=40).outcome for f in futures)
        self.check("v3_concurrent_atomic_accept_and_replay", outcomes == ["accepted", "replayed"])
        self.check(
            "report_provenance_evidence_consistent",
            self.stack.sql(
                "SELECT (SELECT count(*) FROM public.review_report_provenance WHERE review_id='"
                + task["review_id"]
                + "')=1 AND (SELECT count(*) FROM public.review_citation_attestations WHERE review_id='"
                + task["review_id"]
                + "')=1 AND (SELECT count(*) FROM public.review_citation_evidence WHERE review_id='"
                + task["review_id"]
                + "')=1;"
            )
            == "t",
        )
        self.check(
            "exact_replay_not_duplicate",
            ledger.finish(
                UUID(task["job_id"]), UUID(task["lease_token"]), result.report, result.bundle
            ).outcome
            == "replayed",
        )
        conflict = result.report.model_dump(mode="json")
        conflict["document_summary"] = "[DEMO] Changed after acceptance"
        try:
            self.rpc(
                "finish_review_job_v3",
                p_job_id=task["job_id"],
                p_lease_token=task["lease_token"],
                p_status="completed",
                p_error_code=None,
                p_report=conflict,
                p_bundle=result.bundle.model_dump(mode="json"),
            )
        except APIError as exc:
            self.check("conflicting_replay_rejected", exc.code == "23514")
        else:
            self.check("conflicting_replay_rejected", False)
        accepted_result = result
        self.request("GET", "/reviews/" + task["review_id"], 200)
        self.release(task)
        for mode in ("lost", "malformed", "mock"):
            other, _ = self.new_task()
            try:
                self.assemble(
                    other,
                    stage="mock" if mode == "mock" else "llm_generation",
                    ack=None if mode == "mock" else FaultAcknowledgements(self, mode),
                )
            except (CitationEvidenceError, ProvenanceError):
                self.check(
                    mode + "_ack_or_mock_cannot_persist",
                    self.stack.sql(
                        "SELECT result_json IS NULL FROM public.contract_reviews WHERE id='"
                        + other["review_id"]
                        + "';"
                    )
                    == "t",
                )
            else:
                self.check(mode + "_ack_or_mock_cannot_persist", False)
            outcome = self.rpc(
                "finish_review_job_v3",
                p_job_id=other["job_id"],
                p_lease_token=other["lease_token"],
                p_status="failed",
                p_error_code="PIPELINE_ERROR",
                p_report=None,
                p_bundle=None,
            )
            self.check(mode + "_failed_null_report_finish", outcome["outcome"] == "accepted")
            self.release(other)
        self.failures()
        final, _ = self.new_task()
        result, _ = self.assemble(final)
        ledger.acknowledge(
            UUID(final["job_id"]),
            UUID(final["lease_token"]),
            result.validation,
            result.report,
            result.bundle,
        )
        self.stack.sql(
            "UPDATE public.legal_documents SET legal_status='unverified' WHERE id='" + SOURCE + "';"
        )
        self.check(
            "withdrawal_before_finalization_rejected",
            ledger.finish(
                UUID(final["job_id"]), UUID(final["lease_token"]), result.report, result.bundle
            ).outcome
            == "source_changed",
        )
        try:
            self.load(final)
        except RegistryReadError as exc:
            self.check("b2_withdrawn_source_fail_closed", exc.reason == "source_changed")
        else:
            self.check("b2_withdrawn_source_fail_closed", False)
        self.stack.sql(
            "UPDATE public.legal_documents SET legal_status='verified_active' WHERE id='"
            + SOURCE
            + "';"
        )
        try:
            self.load(final)
        except RegistryReadError as exc:
            self.check("b2_source_aba_fail_closed", exc.reason == "epoch_changed")
        else:
            self.check("b2_source_aba_fail_closed", False)
        self.stack.sql(
            "UPDATE safenest_private.legal_policy_releases SET approved=false WHERE id='"
            + POLICY
            + "';"
        )
        try:
            self.load(final)
        except RegistryReadError as exc:
            self.check("b2_policy_withdrawal_fail_closed", exc.reason == "release_withdrawn")
        else:
            self.check("b2_policy_withdrawal_fail_closed", False)
        self.check(
            "rejected_finalize_no_partial_report_or_attestation",
            self.stack.sql(
                "SELECT result_json IS NULL AND NOT EXISTS(SELECT 1 FROM public.review_citation_attestations WHERE review_id='"
                + final["review_id"]
                + "') FROM public.contract_reviews WHERE id='"
                + final["review_id"]
                + "';"
            )
            == "t",
        )
        terminal = self.rpc(
            "finish_review_job_v3",
            p_job_id=final["job_id"],
            p_lease_token=final["lease_token"],
            p_status="failed",
            p_error_code="PIPELINE_ERROR",
            p_report=None,
            p_bundle=None,
        )
        self.check("withdrawn_source_job_closed_without_report", terminal["outcome"] == "accepted")
        self.release(final)
        self.deletions(task, accepted_result)

    def failures(self):
        from app.repositories.legal_registry import LegalRegistryRepository, RegistryReadError
        from app.schemas.legal_registry import RegistryScope
        from app.services.legal_registry import TrustedRegistryLoader

        task, _ = self.new_task()
        parallel, _ = self.new_task()
        try:
            self.load(
                task
                | {"lease_token": parallel["lease_token"], "execution_id": parallel["execution_id"]}
            )
        except RegistryReadError as exc:
            self.check("valid_handles_from_other_job_rejected", exc.reason == "stale")
        else:
            self.check("valid_handles_from_other_job_rejected", False)
        closed = self.rpc(
            "finish_review_job_v3",
            p_job_id=parallel["job_id"],
            p_lease_token=parallel["lease_token"],
            p_status="failed",
            p_error_code="PIPELINE_ERROR",
            p_report=None,
            p_bundle=None,
        )
        self.check("cross_context_fixture_closed_without_report", closed["outcome"] == "accepted")
        self.release(parallel)
        scope = RegistryScope.model_validate({key: task[key] for key in RegistryScope.model_fields})
        validation = self

        class CorruptResponse:
            supabase_url = validation.stack.url

            def __init__(self, mode):
                self.mode = mode

            def rpc(self, name, args):
                def execute():
                    raw = validation.sdk.rpc(name, args).execute().data
                    if self.mode == "missing":
                        raw["payload"]["chunks"].pop()
                    elif self.mode == "partial":
                        del raw["identity"]["context"]["manifest_epoch"]
                    else:
                        raw = ["malformed-after-real-http"]
                    return SimpleNamespace(data=raw)

                return SimpleNamespace(execute=execute)

        for mode in ("missing", "partial", "malformed"):
            try:
                TrustedRegistryLoader(LegalRegistryRepository(CorruptResponse(mode))).load(scope)
            except RegistryReadError:
                self.check("injected_" + mode + "_real_response_rejected", True)
            else:
                self.check("injected_" + mode + "_real_response_rejected", False)
        # A real PostgreSQL row lock causes the draft's 5s lock_timeout; no fake DB error.
        process = subprocess.Popen(
            [
                "docker",
                "--context",
                "desktop-linux",
                "exec",
                "-i",
                self.stack.containers["db"],
                "psql",
                "-h",
                "/tmp",
                "-X",
                "-q",
                "-At",
                "-U",
                "postgres",
                "-d",
                self.stack.database,
                "-v",
                "ON_ERROR_STOP=1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.stack.env,
        )
        try:
            process.stdin.write(
                "BEGIN;SELECT id FROM public.legal_documents WHERE id='"
                + SOURCE
                + "' FOR UPDATE;\n\\echo LOCKED\n"
            )
            process.stdin.flush()

            def locked():
                while True:
                    line = process.stdout.readline()
                    if line.strip() == "LOCKED":
                        return
                    if not line:
                        raise B3StackError("lock_holder_exited")

            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(locked).result(timeout=15)
            try:
                self.load(task)
            except RegistryReadError as exc:
                self.check(
                    "real_postgresql_lock_timeout_not_empty", exc.reason == "database_failure"
                )
            else:
                self.check("real_postgresql_lock_timeout_not_empty", False)
        finally:
            if process.poll() is None:
                process.stdin.write("ROLLBACK;\n\\q\n")
                process.stdin.flush()
                process.wait(timeout=15)
            process.stdin.close()
            process.stdout.close()
            process.stderr.close()
        # Actually stop one owned service, then restart the same verified container.
        self.stack.inspect_container("rest")
        self.stack.docker("stop", "-t", "2", self.stack.containers["rest"])
        try:
            try:
                self.load(task)
            except RegistryReadError:
                self.check("real_postgrest_outage_not_empty", True)
            else:
                self.check("real_postgrest_outage_not_empty", False)
        finally:
            self.stack.inspect_container("rest")
            self.stack.docker("start", self.stack.containers["rest"])
            self.stack.wait("/rest/v1/")
        self.check("postgrest_restart_reloads_registry", self.load(task).snapshot is not None)
        self.sdk.storage.from_("contracts").remove(
            [OWNER + "/" + task["contract_id"] + "/source.pdf"]
        )
        from storage3.exceptions import StorageApiError

        try:
            self.assemble(task)
        except StorageApiError:
            self.check("missing_storage_object_blocks_assembly", True)
        else:
            self.check("missing_storage_object_blocks_assembly", False)
        self.stack.sql(
            "UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id='"
            + task["job_id"]
            + "';"
        )
        try:
            self.load(task)
        except RegistryReadError as exc:
            self.check("expired_lease_not_snapshot", exc.reason == "stale")
        else:
            self.check("expired_lease_not_snapshot", False)
        self.check(
            "failure_scenarios_no_report",
            self.stack.sql(
                "SELECT result_json IS NULL FROM public.contract_reviews WHERE id='"
                + task["review_id"]
                + "';"
            )
            == "t",
        )
        self.request("DELETE", "/contracts/" + task["contract_id"], 202)
        self.deletion_requested.add(task["contract_id"])
        try:
            self.load(task)
        except RegistryReadError as exc:
            self.check("accepted_deletion_blocks_registry", exc.reason == "deleted")
        else:
            self.check("accepted_deletion_blocks_registry", False)
        self.release(task)

    def deletions(self, finished, last_result):
        for cid in self.contracts:
            if cid not in self.deletion_requested:
                self.request("DELETE", "/contracts/" + cid, 202)
        self.request("GET", "/reviews/" + finished["review_id"], 404)
        while True:
            task = self.rpc("claim_contract_deletion", p_lease_seconds=60)
            if task is None:
                break
            self.sdk.storage.from_("contracts").remove(task["storage_paths"])
            self.check(
                "deletion_purge_" + str(len(self.passed)),
                self.rpc(
                    "finish_contract_deletion",
                    p_deletion_id=task["deletion_request_id"],
                    p_lease_token=task["lease_token"],
                    p_success=True,
                )
                is True,
            )
        self.check(
            "all_contracts_reports_provenance_evidence_purged",
            self.stack.sql(
                "SELECT "
                + "+".join(
                    "(SELECT count(*) FROM " + table + ")"
                    for table in (
                        "public.contracts",
                        "public.contract_reviews",
                        "public.review_runs",
                        "public.review_component_calls",
                        "public.review_report_provenance",
                        "public.review_citation_attestations",
                        "public.review_citation_evidence",
                        "public.review_citation_evidence_chunks",
                        "safenest_private.review_citation_receipts",
                        "safenest_private.review_citation_contexts",
                    )
                )
                + ";"
            )
            == "0",
        )
        self.check(
            "deletion_tombstones_retained",
            self.stack.sql(
                "SELECT count(*) FROM public.data_deletion_requests WHERE status='completed';"
            )
            == str(len(self.contracts)),
        )
        self.check(
            "no_objects_after_purge",
            self.stack.sql("SELECT count(*) FROM storage.objects WHERE bucket_id='contracts';")
            == "0",
        )
        late = self.rpc(
            "finish_review_job_v3",
            p_job_id=finished["job_id"],
            p_lease_token=finished["lease_token"],
            p_status="completed",
            p_error_code=None,
            p_report=last_result.report.model_dump(mode="json"),
            p_bundle=last_result.bundle.model_dump(mode="json"),
        )
        # The existing v3 RPC returns deleted BEFORE looking up a missing/purged run.
        self.check("late_finish_cannot_resurrect_deleted_data", late["outcome"] == "deleted")
        self.check(
            "late_finish_leaves_database_empty",
            self.stack.sql(
                "SELECT (SELECT count(*) FROM public.contracts)+(SELECT count(*) FROM public.review_runs)+(SELECT count(*) FROM public.review_citation_attestations);"
            )
            == "0",
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args(argv)
    if not args.run:
        parser.print_help()
        return 0
    stack = LocalCitationStack(Path(__file__).resolve().parents[1])
    validation = B3Validation(stack)
    result = 1
    try:
        stack.start()
        print(
            "B3_LOCAL_RUNTIME "
            + stack.sql(
                "SELECT jsonb_build_object('postgres',current_setting('server_version'),'pgvector',(SELECT extversion FROM pg_extension WHERE extname='vector'));"
            ),
            flush=True,
        )
        validation.setup()
        validation.schema_cache()
        with validation.api():
            validation.scenarios()
        result = 0
    except Exception as exc:
        print(
            "FAIL phase=" + validation.stage + " exception_type=" + type(exc).__name__, flush=True
        )
        if isinstance(exc, APIError) and re.fullmatch(r"[A-Z0-9_]{1,30}", str(exc.code)):
            print("safe_database_error_code=" + str(exc.code), flush=True)
    finally:
        try:
            stack.close()
            print("PASS owned_b3_services_network_and_local_directory_removed", flush=True)
        except Exception as exc:
            print("FAIL cleanup exception_type=" + type(exc).__name__, flush=True)
            result = 1
    if result == 0:
        print("PASS b3_checks=" + str(len(validation.passed)), flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
