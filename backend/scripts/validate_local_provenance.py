"""Opt-in owned LOCAL Supabase validation; synthetic providers only, no .env or cloud.

Runs all historical HTTP assertions, SQL smokes and a real DB/Storage + bounded-child
provenance scenario. Does not rewrite the checked-in HTTP examples.
"""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from scripts.local_mvp_stack import LocalMvpStack, LocalStackError
from scripts.test_local_mvp_http import Validation, png


class SyntheticProviderAdapter:
    """Identifiable fake transport. No OCR, embedding model or legal inference runs."""

    def __init__(self, model):
        self.model = model

    def analyze(self, context, *, regeneration=False):
        from app.integrations.ai.adapter import MockAIAdapter
        from app.integrations.ai.provenance import ComponentMetadata, operation

        with operation(
            ComponentMetadata(
                stage="llm_generation",
                provider="synthetic",
                requested_model=self.model,
                pipeline_version="synthetic-ledger-v1",
                prompt_version="synthetic-regeneration-v1"
                if regeneration
                else "synthetic-initial-v1",
                corpus_version=context.corpus_version,
            )
        ) as receipt:
            receipt.reported_model = self.model + "-resolved"
            output = MockAIAdapter()._analyze(context)
            if not regeneration:
                output.candidate["invalid-synthetic-field"] = "rejected"
            return output


def validate_admission_race(stack, validator, owner, contract):
    """Concurrent metadata intents only; no provider operation is executed here."""
    from postgrest.exceptions import APIError
    from supabase import ClientOptions, create_client

    from app.integrations.ai.provenance import ComponentMetadata, MetadataEvent

    sdk = validator.sdk
    sdk.rpc(
        "create_contract_review",
        {
            "p_actor_id": str(owner),
            "p_contract_id": str(contract),
            "p_key_hash": uuid4().hex * 2,
            "p_fingerprint": uuid4().hex * 2,
            "p_corpus_version": "synthetic-ledger",
            "p_max_attempts": 3,
        },
    ).execute()
    task = (
        sdk.rpc("claim_review_job_v2", {"p_worker_id": str(uuid4()), "p_lease_seconds": 180})
        .execute()
        .data
    )
    if task is None:
        raise LocalStackError("metadata_race_job_missing")
    execution, host = uuid4(), uuid4()
    sdk.rpc(
        "activate_review_execution",
        {
            "p_execution_id": str(execution),
            "p_job_id": task["job_id"],
            "p_lease_token": task["lease_token"],
            "p_host_id": str(host),
        },
    ).execute()

    def new_event():
        identifier = uuid4()
        return MetadataEvent(
            kind="start",
            call_id=identifier,
            operation_id=identifier,
            generation_index=0,
            metadata=ComponentMetadata(
                stage="llm_generation",
                provider="synthetic",
                requested_model="not-invoked",
                prompt_version="synthetic-intent-v1",
                pipeline_version="synthetic-intent-v1",
            ),
        ).model_dump(mode="json")

    payload = new_event()
    parameters = {
        "p_job_id": task["job_id"],
        "p_lease_token": task["lease_token"],
        "p_event": payload,
    }
    url, anon, _ = stack.credentials()
    public = create_client(
        url,
        anon,
        options=ClientOptions(
            auto_refresh_token=False, persist_session=False, postgrest_client_timeout=10
        ),
    )
    public.postgrest.auth(validator.tokens["owner"])
    denied = False
    try:
        public.rpc("record_review_component_event", parameters).execute()
    except APIError as exc:
        denied = exc.code == "42501"
    validator.check("authenticated_owner_cannot_forge_provenance", denied)

    def record(value):
        return (
            sdk.rpc("record_review_component_event", {**parameters, "p_event": value})
            .execute()
            .data
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(record, [payload] * 8))
    validator.check(
        "concurrent_duplicate_receipts_single_row",
        all(value is True for value in replies)
        and stack.sql(
            f"SELECT count(*) FROM public.review_component_calls WHERE id='{UUID(payload['call_id'])}';"
        ).strip()
        == "1",
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(record, [new_event() for _ in range(8)]))
    counts = json.loads(
        stack.sql(f"""SELECT json_build_array(count(*),count(DISTINCT call_seq),min(call_seq),max(call_seq))
        FROM public.review_component_calls WHERE run_id='{UUID(task["run_id"])}';""")
    )
    validator.check(
        "concurrent_distinct_receipts_atomic_run_order",
        all(value is True for value in replies) and counts == [9, 9, 1, 9],
    )
    sdk.rpc(
        "finish_review_job",
        {
            "p_job_id": task["job_id"],
            "p_lease_token": task["lease_token"],
            "p_status": "failed",
            "p_error_code": "PIPELINE_ERROR",
            "p_report": None,
        },
    ).execute()
    sdk.rpc(
        "release_review_execution",
        {
            "p_execution_id": str(execution),
            "p_job_id": task["job_id"],
            "p_lease_token": task["lease_token"],
            "p_host_id": str(host),
            "p_contract_id": str(contract),
        },
    ).execute()
    validator.check(
        "interrupted_intents_unknown_without_report",
        stack.sql(f"""SELECT count(*) FROM public.review_component_calls
        WHERE run_id='{UUID(task["run_id"])}' AND outcome='unknown';""").strip()
        == "9",
    )


def validate_provenance(stack, validator):
    from postgrest.exceptions import APIError

    from app.core.review_config import ReviewSettings
    from app.integrations.supabase.contract_storage import ContractStorage
    from app.repositories.reviews import ReviewRepository
    from app.workers.contracts import ContractWorker

    owner = UUID(str(validator.users["owner"]))
    contract = uuid4()
    path = f"{owner}/{contract}/source.png"
    data = png()
    stack.sql(f"""INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes)
        VALUES('{contract}','{owner}','{path}','[DEMO].png','image/png',{len(data)});
        UPDATE public.contracts SET upload_status='ready' WHERE id='{contract}';""")
    validator.sdk.storage.from_("contracts").upload(
        path, data, file_options={"content-type": "image/png"}
    )
    previous_root = os.environ.get("AI_WORKSPACE_ROOT")
    os.environ["AI_WORKSPACE_ROOT"] = str(stack.root / "safenest-ai-workspaces")
    try:
        for model in ("synthetic-model-a", "synthetic-model-b"):
            validator.sdk.rpc(
                "create_contract_review",
                {
                    "p_actor_id": str(owner),
                    "p_contract_id": str(contract),
                    "p_key_hash": uuid4().hex * 2,
                    "p_fingerprint": uuid4().hex * 2,
                    "p_corpus_version": "synthetic-ledger",
                    "p_max_attempts": 3,
                },
            ).execute()
            runner = ContractWorker(
                ReviewRepository(validator.sdk),
                ContractStorage(validator.sdk),
                SyntheticProviderAdapter(model),
                ReviewSettings(),
            )
            if not runner.review_once():
                raise LocalStackError("synthetic_provenance_job_missing")
        rows = json.loads(
            stack.sql(f"""SELECT coalesce(json_agg(json_build_object(
            'model',c.metadata->>'requested_model','reported_model',c.finish_payload->>'reported_model',
            'revision',c.finish_payload->>'reported_revision','revision_status',c.finish_payload->>'revision_status',
            'generation',p.accepted_generation_index,'status',r.status,'outcome',run.outcome)
            ORDER BY c.metadata->>'requested_model'),'[]')
            FROM public.review_report_provenance p JOIN public.review_component_calls c ON c.id=p.candidate_call_id
            JOIN public.contract_reviews r ON r.id=p.review_id JOIN public.review_runs run ON run.id=p.run_id
            WHERE r.contract_id='{contract}';""")
        )
        validator.check(
            "provenance_two_models_persist_after_spawn_and_cleanup",
            len(rows) == 2
            and [r["model"] for r in rows] == ["synthetic-model-a", "synthetic-model-b"]
            and all(
                r["generation"] == 1
                and r["reported_model"] == r["model"] + "-resolved"
                and r["revision"] is None
                and r["revision_status"] == "not_reported"
                and r["status"] == "needs_attention"
                and r["outcome"] == "succeeded"
                for r in rows
            ),
        )
        validator.check(
            "provenance_rejected_candidate_not_published",
            stack.sql(f"""SELECT count(*) FROM public.review_component_calls c
            JOIN public.review_runs r ON r.id=c.run_id WHERE r.contract_id='{contract}'
            AND c.stage='backend_validation' AND c.generation_index=0 AND c.outcome='rejected';""").strip()
            == "2",
        )
        for role in ("anon", "authenticated", "service_role"):
            validator.check(
                "provenance_direct_acl_denied_" + role,
                stack.sql(f"""SELECT
                has_any_column_privilege('{role}','public.review_component_calls','SELECT,INSERT,UPDATE')
                OR has_table_privilege('{role}','public.review_report_provenance','SELECT,INSERT,UPDATE,DELETE');""").strip()
                == "f",
            )
        validate_admission_race(stack, validator, owner, contract)
        deletion = (
            validator.sdk.rpc(
                "request_contract_deletion",
                {"p_actor_id": str(owner), "p_contract_id": str(contract)},
            )
            .execute()
            .data
        )
        blocked = False
        try:
            validator.sdk.rpc(
                "get_my_contract",
                {
                    "p_actor_id": str(owner),
                    "p_contract_id": str(contract),
                },
            ).execute()
        except APIError as exc:
            blocked = exc.code == "P0002"
        validator.check(
            "provenance_owner_read_blocked_after_delete",
            blocked
            and stack.sql(f"""SELECT count(*) FROM public.contracts
            WHERE id='{contract}' AND deletion_status='deletion_requested';""").strip()
            == "1",
        )
        runner.deletion_once()
        validator.check(
            "provenance_purge_all_ledger_and_storage",
            stack.sql(f"""SELECT
            (SELECT count(*) FROM public.review_runs WHERE contract_id='{contract}')+
            (SELECT count(*) FROM public.contract_reviews WHERE contract_id='{contract}');""").strip()
            == "0"
            and validator.sdk.storage.from_("contracts").list(f"{owner}/{contract}") == []
            and stack.sql(
                f"SELECT status FROM public.data_deletion_requests WHERE id='{UUID(deletion)}';"
            ).strip()
            == "completed",
        )
    finally:
        if previous_root is None:
            os.environ.pop("AI_WORKSPACE_ROOT", None)
        else:
            os.environ["AI_WORKSPACE_ROOT"] = previous_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run",
        action="store_true",
        required=True,
        help="Create/remove ONLY this tool's disposable local stack",
    )
    parser.parse_args()
    # Before any application import; even an operator forgetting the shell flag
    # must not load the real application's .env into this disposable harness.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    stack = LocalMvpStack(Path(__file__).resolve().parents[1])
    validator = Validation(stack)
    result = 1
    try:
        print("phase=start_owned_local_stack", flush=True)
        stack.start()
        validator.stage = "migrations_0001_0014"
        stack.apply_migrations()
        validator.stage = "sql_validation"
        count = stack.validate_sql()
        validator.check("sql_files_29", count == 29)
        before = len(validator.passed)
        validator.run()
        print(f"PASS http_regression_assertions={len(validator.passed) - before}", flush=True)
        validator.stage = "synthetic_provenance"
        validate_provenance(stack, validator)
        print(f"PASS local_assertions={len(validator.passed)}", flush=True)
        result = 0
    except Exception as exc:
        print(f"FAIL phase={validator.stage} exception_type={type(exc).__name__}", flush=True)
        if isinstance(exc, LocalStackError):
            print("local_failure_code=" + str(exc), flush=True)
    finally:
        stack.close()
        print("PASS owned_local_stack_removed", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
