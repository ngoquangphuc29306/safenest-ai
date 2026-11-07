"""Coverage Ledger v1.1 on a NEW owned disposable local stack: upgrade, end to end, and rollback rehearsal. No Gemini, no Cloud.

    python -m scripts.verify_coverage_v1_1 [--out result.json]

Dev-only: the AI is a deterministic stub built from the test fixtures (synthetic Case B contract), wrapped in the same
``llm_generation`` provenance the real adapter records, so the real worker, recorder, database fences, digest check, API and
PostgREST paths run unchanged. Order: stack with migrations up to 0017 → a 1.0 review is created and finished → 0019 → the
1.0 row's digest and GET are re-checked → rollback rehearsal WITHOUT 1.1 rows (catalog must return to its pre-0019 state) →
0019 again → 1.1 reviews through a second API instance (REVIEW_SCHEMA_VERSION=1.1): Case B deposit rejection, a hostile
draft, a 1.0 review created after 0019 → rollback rehearsal WITH 1.1 rows (must refuse and change nothing) → stack removed.
Output: statuses, codes and counts only (no contract text, no keys).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import httpx

from scripts.local_mvp_stack import STACK_MIGRATIONS, LocalMvpStack, LocalStackError

MIGRATION_0019 = "0019_review_report_schema_v1_1.sql"
ROLLBACK_0019 = "rollbacks/0019_review_report_schema_v1_1_rollback.sql"
CORPUS = "coverage-v1-1-local"
CATALOG = """SELECT json_build_object(
  'functions', (SELECT json_agg(json_build_object('signature', p.oid::regprocedure::text, 'definition_md5', md5(pg_get_functiondef(p.oid)),
                 'acl', p.proacl::text, 'security_definer', p.prosecdef, 'config', p.proconfig) ORDER BY p.oid::regprocedure::text)
                FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.proname IN ('create_contract_review','claim_review_job_v2')),
  'checks', (SELECT json_agg(conname||': '||pg_get_constraintdef(oid) ORDER BY conname) FROM pg_constraint
             WHERE conrelid='public.contract_reviews'::regclass AND contype='c'))::text;"""


class VerificationError(RuntimeError):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    return parser


def summarize_coverage(report: dict | None) -> dict:
    """Counts and per-article states only; never quotes or any other text."""
    if not report:
        return {"schema_version": None}
    if report.get("schema_version") != "1.1":
        return {"schema_version": report.get("schema_version")}
    coverage = report["coverage"]
    return {"schema_version": "1.1", "summary": coverage["summary"],
            "articles": {str(item.get("article_number")): [item["outcome"], item["completion"], item["incomplete_reasons"]]
                         for item in coverage["items"]}}


class CoverageStub:
    """In-process stand-in for the AI child: real AI core + bridge + coverage builder over a fake model (dev-only)."""

    candidate_attempts = 1

    def __init__(self, root: Path):
        self.root, self.modes, self.calls = root, [], 0

    def analyze(self, context, *, regeneration=False):
        from app.integrations.ai.provenance import operation
        from app.integrations.ai.real_legal_rag_adapter import candidate_provenance
        from app.tests.test_coverage_assembly import output_of

        mode = self.modes.pop(0)
        self.calls += 1
        folder = self.root / f"run-{self.calls}"
        folder.mkdir()
        meta = candidate_provenance("deterministic-stub").model_copy(update={"corpus_version": context.corpus_version})
        with operation(meta):
            _, output = output_of(folder, context.schema_version,
                                  **({"paraphrase": ("deposit",)} if mode in ("rejected", "hostile") else {}))
        if mode == "hostile":
            draft = output.coverage_draft
            entry = draft.entries[0]
            span = entry.segments[0].model_copy(update={"page_end": 10**6, "block_end": 10**6})
            output = replace(output, coverage_draft=draft.model_copy(update={
                "entries": [entry.model_copy(update={"segments": [span]}), *draft.entries[1:]]}))
        return output


@contextlib.contextmanager
def api(env: dict):
    import uvicorn

    from app.main import create_app

    os.environ.pop("REVIEW_SCHEMA_VERSION", None)  # each API instance gets exactly the version it is given
    os.environ.update(env)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    server = uvicorn.Server(uvicorn.Config(create_app(), log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise VerificationError("api_startup_failed")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1"
    finally:
        server.should_exit = True
        thread.join(15)
        listener.close()


def digest_state(stack: LocalMvpStack, review_id: str) -> dict:
    rid = UUID(review_id)
    raw = stack.sql(
        "SELECT json_build_object('stored', encode(sha256(convert_to(safenest_private.canonical_review_json(r.result_json),'UTF8')),'hex'), "
        "'validated', (SELECT c.finish_payload->>'artifact_digest' FROM public.review_component_calls c JOIN public.review_runs rr "
        "ON rr.id=c.run_id WHERE rr.review_id=r.id AND c.stage='backend_validation' AND c.outcome='succeeded' "
        "ORDER BY c.call_seq DESC LIMIT 1), 'provenance_rows', (SELECT count(*) FROM public.review_report_provenance p "
        f"WHERE p.review_id=r.id), 'schema_version', r.schema_version) FROM public.contract_reviews r WHERE r.id='{rid}';").strip()
    state = json.loads(raw)
    state["digest_matches"] = state["stored"] is not None and state["stored"] == state["validated"]
    return state


def run_worker(client, stub: CoverageStub, mode: str, *, bounded: bool = False) -> None:
    from app.core.review_config import ReviewSettings
    from app.integrations.supabase.contract_storage import ContractStorage
    from app.repositories.reviews import ReviewRepository
    from app.workers.contracts import ContractWorker
    from app.workers.workspaces import recover_workspaces

    recover_workspaces(apply=True)
    stub.modes.append(mode)
    worker = ContractWorker(ReviewRepository(client), ContractStorage(client), stub, ReviewSettings.from_env(), bounded=bounded)
    if not worker.review_once():
        raise VerificationError("no_review_claimed")


def rollback(stack: LocalMvpStack) -> str:
    try:
        stack.sql((stack.backend / "migrations" / ROLLBACK_0019).read_text(encoding="utf-8"))
        return "applied"
    except LocalStackError as error:
        return "refused_55000" if "55000" in str(error) else f"failed:{error}"


def verify(backend: Path) -> dict:
    from supabase import ClientOptions, create_client

    from scripts.mvp_real_ai_e2e import job_state, render_contract, summarize_report
    from scripts.test_local_mvp_http import application_environment

    result: dict = {"checks": {}}
    checks = result["checks"]
    stack = LocalMvpStack(backend)
    try:
        stack.start()
        stack.apply_migrations(STACK_MIGRATIONS[:STACK_MIGRATIONS.index(MIGRATION_0019)])
        url, anon, service = stack.credentials()
        env = {**application_environment(stack, url, anon, service), "REVIEW_CORPUS_VERSION": CORPUS}
        env.pop("REVIEW_SCHEMA_VERSION", None)
        os.environ.update(env)
        os.environ.pop("REVIEW_SCHEMA_VERSION", None)
        options = ClientOptions(auto_refresh_token=False, persist_session=False, postgrest_client_timeout=10, storage_client_timeout=20)
        client = create_client(url, service, options=options)
        email, password = f"cov-{uuid4().hex[:8]}@example.test", secrets.token_urlsafe(18)
        client.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        token = create_client(url, anon, options=options).auth.sign_in_with_password(
            {"email": email, "password": password}).session.access_token
        client.storage.create_bucket("contracts", options={"public": False})
        headers = {"Authorization": "Bearer " + token}
        tmp = Path(tempfile.mkdtemp(prefix="coverage-v11-"))
        stub = CoverageStub(tmp)
        from app.tests.coverage_fixtures import CASES

        def review(http, contract_id):
            created = http.post(f"/contracts/{contract_id}/reviews", json={}, headers={"Idempotency-Key": str(uuid4())})
            if created.status_code not in (200, 202):
                raise VerificationError(f"review_create_http_{created.status_code}")
            return created.json()["review_id"]

        def summary(http, review_id):
            body = http.get(f"/reviews/{review_id}")
            if body.status_code != 200:
                raise VerificationError(f"get_http_{body.status_code}")
            data = body.json()
            return {**summarize_report(data), "coverage": summarize_coverage(data.get("report")), "job": job_state(stack, review_id)}

        # Phase A: before 0019 (1.0 only).
        with api(env) as base, httpx.Client(base_url=base, headers=headers, timeout=60) as http:
            upload = http.post("/contracts", files={"file": ("[DEMO]B.png", render_contract(CASES["B"][1]), "application/octet-stream")})
            if upload.status_code != 201:
                raise VerificationError(f"upload_http_{upload.status_code}")
            contract = upload.json()["contract_id"]
            legacy = review(http, contract)
            run_worker(client, stub, "normal")
            checks["v1_0_before_0019"] = {**summary(http, legacy), "digest": digest_state(stack, legacy)}
        before = stack.sql(CATALOG).strip()

        # 0019 applied over existing 1.0 data.
        stack.sql((backend / "migrations" / MIGRATION_0019).read_text(encoding="utf-8"))
        after_0019 = stack.sql(CATALOG).strip()
        checks["v1_0_after_0019"] = {"digest": digest_state(stack, legacy)}
        checks["v1_0_digest_unchanged_by_0019"] = (checks["v1_0_after_0019"]["digest"]["stored"]
                                                   == checks["v1_0_before_0019"]["digest"]["stored"])

        # Rollback rehearsal WITHOUT 1.1 rows, then 0019 again.
        checks["rollback_without_v1_1"] = rollback(stack)
        checks["rollback_restores_pre_0019_catalog"] = stack.sql(CATALOG).strip() == before
        stack.sql((backend / "migrations" / MIGRATION_0019).read_text(encoding="utf-8"))
        checks["reapply_0019_catalog_identical"] = stack.sql(CATALOG).strip() == after_0019

        # Phase B: 1.1 through a second API instance (PostgREST resolves the new named parameter).
        with api({**env, "REVIEW_SCHEMA_VERSION": "1.1"}) as base, httpx.Client(base_url=base, headers=headers, timeout=60) as http:
            rejected = review(http, contract)
            run_worker(client, stub, "rejected")
            checks["v1_1_case_b_deposit_rejected"] = {**summary(http, rejected), "digest": digest_state(stack, rejected)}
            hostile = review(http, contract)
            run_worker(client, stub, "hostile")
            checks["v1_1_hostile_draft"] = summary(http, hostile)
            # The same Case B through the REAL spawned child process (closed IPC protocol, bounded=True).
            (tmp / "spawned").mkdir()
            spawned = review(http, contract)
            run_worker(client, CoverageStub(tmp / "spawned"), "rejected", bounded=True)
            checks["v1_1_spawned_child_case_b"] = {**summary(http, spawned), "digest": digest_state(stack, spawned)}
            history = http.get(f"/contracts/{contract}/reviews?limit=20")
            checks["list_both_versions"] = sorted({(item["report"] or {}).get("schema_version") for item in history.json()["items"]}
                                                  - {None}) if history.status_code == 200 else f"http_{history.status_code}"
            checks["v1_0_get_after_upgrade"] = summary(http, legacy)["coverage"]
        with api(env) as base, httpx.Client(base_url=base, headers=headers, timeout=60) as http:
            late = review(http, contract)  # API still on 1.0 after 0019: stays 1.0 end to end
            run_worker(client, stub, "normal")
            checks["v1_0_created_after_0019"] = summary(http, late)

        # Rollback rehearsal WITH 1.1 rows: must refuse and change nothing.
        before_refusal = stack.sql(CATALOG).strip()
        checks["rollback_with_v1_1"] = rollback(stack)
        checks["refused_rollback_changed_nothing"] = stack.sql(CATALOG).strip() == before_refusal
        checks["v1_1_digest_after_refused_rollback"] = digest_state(stack, rejected)
        checks["v1_0_digest_at_end"] = digest_state(stack, legacy)
        checks["v1_0_created_after_0019_row"] = digest_state(stack, late)["schema_version"]
        result["expectations"] = expectations(checks)
        return result
    except (VerificationError, LocalStackError) as error:
        result.update(error=str(error), stage=stack.stage, diagnostics=stack.last_failure)
        return result
    finally:
        stack.close()


def expectations(checks: dict) -> dict:
    case_b = checks["v1_1_case_b_deposit_rejected"]
    return {
        "v1_0_digest_bound_before_0019": checks["v1_0_before_0019"]["digest"]["digest_matches"],
        "v1_0_digest_unchanged_by_0019_and_v1_1_use": checks["v1_0_digest_unchanged_by_0019"]
            and checks["v1_0_digest_at_end"]["stored"] == checks["v1_0_before_0019"]["digest"]["stored"],
        "rollback_without_v1_1_restores_catalog": checks["rollback_without_v1_1"] == "applied"
            and checks["rollback_restores_pre_0019_catalog"] and checks["reapply_0019_catalog_identical"],
        "case_b_v1_1_needs_attention_digest_bound": case_b["status"] == "needs_attention" and case_b["digest"]["digest_matches"]
            and case_b["digest"]["schema_version"] == "1.1" and case_b["digest"]["provenance_rows"] == 1,
        "case_b_article_2_rejected_incomplete": case_b["coverage"].get("articles", {}).get("2")
            == ["risk_rejected", "incomplete", ["items_rejected"]],
        "spawned_child_case_b_same_ledger_digest_bound": checks["v1_1_spawned_child_case_b"]["status"] == "needs_attention"
            and checks["v1_1_spawned_child_case_b"]["digest"]["digest_matches"]
            and checks["v1_1_spawned_child_case_b"]["digest"]["provenance_rows"] == 1
            and checks["v1_1_spawned_child_case_b"]["coverage"] == case_b["coverage"],
        "hostile_draft_failed_without_report": checks["v1_1_hostile_draft"]["status"] == "failed"
            and checks["v1_1_hostile_draft"]["coverage"] == {"schema_version": None},
        "list_returns_both_versions": checks["list_both_versions"] == ["1.0", "1.1"],
        "v1_0_get_after_upgrade": checks["v1_0_get_after_upgrade"] == {"schema_version": "1.0"},
        "v1_0_api_after_0019_stays_1_0": checks["v1_0_created_after_0019_row"] == "1.0"
            and checks["v1_0_created_after_0019"]["coverage"] == {"schema_version": "1.0"},
        "rollback_with_v1_1_refused_unchanged": checks["rollback_with_v1_1"] == "refused_55000"
            and checks["refused_rollback_changed_nothing"]
            and checks["v1_1_digest_after_refused_rollback"]["stored"] == case_b["digest"]["stored"],
    }


def main(argv=None) -> int:
    arguments = build_parser().parse_args(argv)
    result = verify(Path(__file__).resolve().parents[1])
    text = json.dumps(result, indent=1, ensure_ascii=False, default=str)
    print(text)
    if arguments.out:
        Path(arguments.out).write_text(text, encoding="utf-8")
    return 1 if "error" in result or not all(result.get("expectations", {}).values()) else 0


if __name__ == "__main__":
    sys.exit(main())
