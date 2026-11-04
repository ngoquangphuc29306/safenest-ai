"""Prepare Phase 1C offline; live execution needs separate API-owner approval."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx

from app.integrations.ai.gemini_semantic_query_planner import SemanticPlannerRequestError
from app.integrations.ai.gemini_semantic_query_planner_lite import (
    GeminiSemanticLiteProvider,
    lite_transport_schema,
)
from app.integrations.ai.runtime import GeminiRuntime
from app.services.semantic_legal_query_planning_lite import (
    GeminiSemanticLiteLegalQueryPlanner,
    _bind_quote,
)
from scripts.gemini_legacy_schema_control import ARTIFACT_DIRECTORY, load_reviewed_clause

PREFIX = "planner_v2_lite_phase1c"
MODEL = "gemini-3.5-flash-lite"
COUNT_OPERATION = "semantic_lite_count_tokens"
GENERATION_OPERATION = "semantic_lite_generation"


def _sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def capture_request(clause) -> tuple[dict, dict]:
    """Exercise the actual Lite prompt/config path with no network and no private output."""
    captured = {}

    class Models:
        def count_tokens(self, **kwargs):
            captured["count"] = kwargs
            return SimpleNamespace(total_tokens=1)

        def generate_content(self, **kwargs):
            captured["generation"] = kwargs
            return SimpleNamespace(text='{"status":"insufficient_context","issues":[],"queries":[]}',
                                   candidates=[])

    provider = GeminiSemanticLiteProvider(
        model=MODEL, api_key="offline-placeholder", client=SimpleNamespace(models=Models()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
        max_input_tokens=1024, max_output_tokens=1024, max_attempts=1, timeout_ms=30_000,
    )
    provider.propose(clause)
    return captured["count"], captured["generation"]


def verify_mock_sdk_serialization(count_kwargs: dict, generation_kwargs: dict) -> dict:
    """Inspect installed SDK wire JSON through an in-memory transport only."""
    from google import genai
    from google.genai import types

    seen = []

    def handle(request):
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith(":countTokens"):
            return httpx.Response(200, json={"totalTokens": 1})
        return httpx.Response(200, json={"candidates": [{
            "finishReason": "STOP", "content": {"role": "model", "parts": [{
                "text": '{"status":"insufficient_context","issues":[],"queries":[]}',
            }]},
        }]})

    with genai.Client(
        vertexai=False, api_key="offline-placeholder",
        http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com/", api_version="v1beta",
            timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"transport": httpx.MockTransport(handle)},
        ),
    ) as client:
        client.models.count_tokens(**count_kwargs)
        client.models.generate_content(**generation_kwargs)
    if len(seen) != 2 or not seen[0][0].endswith(f"/v1beta/models/{MODEL}:countTokens") \
            or not seen[1][0].endswith(f"/v1beta/models/{MODEL}:generateContent"):
        raise ValueError("lite_mock_route_mismatch")
    count_body, generation_body = seen[0][1], seen[1][1]
    config = generation_body["generationConfig"]
    if (count_body["contents"] != generation_body["contents"]
            or config.get("responseJsonSchema") != lite_transport_schema()
            or config.get("responseMimeType") != "application/json"
            or config.get("maxOutputTokens") != 1024
            or "temperature" in config or "responseSchema" in config):
        raise ValueError("lite_mock_request_mismatch")
    return {"result": "pass", "model_route": "v1beta", "request_count": 2,
            "schema_sha256": _sha(config["responseJsonSchema"])}


def _result_from_response(response) -> dict:
    if response is None:
        return {"finish_reasons": [], "usage": None, "private_response_text": None}
    reasons = []
    for candidate in getattr(response, "candidates", None) or []:
        reason = getattr(candidate, "finish_reason", None)
        reason = getattr(reason, "value", reason)
        reasons.append(reason if reason in {
            "STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "OTHER", "LANGUAGE",
            "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "FINISH_REASON_UNSPECIFIED",
        } else "UNKNOWN")
    usage = getattr(response, "usage_metadata", None)
    return {
        "finish_reasons": reasons,
        "usage": {key: getattr(usage, key, None) for key in (
            "prompt_token_count", "candidates_token_count", "total_token_count",
        )} if usage else None,
        "private_response_text": getattr(response, "text", None),
    }


def reconcile_saved_review(directory: Path, *, clause, binding: dict) -> dict:
    """Create private blank decisions for every proposal, including rejected quotes."""
    result_path = directory / f"{PREFIX}_result.json"
    result_bytes = result_path.read_bytes()
    result = json.loads(result_bytes)
    if any(result.get(key) != binding.get(key) for key in (
        "contract_id", "ocr_run_id", "clause_id", "source_identity_sha256",
    )):
        raise ValueError("lite_saved_result_source_mismatch")
    if result.get("lite_dto_validation") != "pass" or not result.get("proposal"):
        raise ValueError("lite_saved_result_has_no_valid_proposal")
    proposal = result["proposal"]
    issues = []
    for index, item in enumerate(proposal["issues"]):
        try:
            bound, _attrs = _bind_quote(clause, item["exact_quote"])
        except ValueError as exc:
            binding_result = {"status": "rejected", "reason_code": str(exc)}
        else:
            segment = clause.source_segments[bound.segment_index]
            binding_result = {
                "status": "unique_exact_match", "segment_index": bound.segment_index,
                "page_number": segment.page_number, "block_index": segment.block_index,
                "start_offset": segment.start_offset + bound.start_offset,
                "end_offset": segment.start_offset + bound.end_offset,
                "source_sha256": segment.source_sha256,
            }
        issues.append({
            "proposal_issue_id": _sha([binding["source_identity_sha256"], index,
                                       item["issue_code"], item["exact_quote"]]),
            "issue_index": index, "issue_code": item["issue_code"],
            "exact_quote": item["exact_quote"], "source_binding": binding_result,
            "decision": None, "note": None,
        })
    queries = []
    for index, item in enumerate(proposal["queries"]):
        indexes = item["issue_indexes"]
        queries.append({
            "proposal_query_id": _sha([binding["source_identity_sha256"], index,
                                       item["text"], indexes]),
            "query_index": index, "text": item["text"],
            "issue_indexes": indexes,
            "issue_bindings_valid": bool(indexes) and all(
                type(value) is int and 0 <= value < len(issues) for value in indexes
            ),
            "decision": None, "note": None,
        })
    review = {
        **binding, "status": "PENDING_HUMAN_REVIEW",
        "result_sha256": hashlib.sha256(result_bytes).hexdigest(),
        "schema_sha256": result["schema_sha256"],
        "plan_status": result["status"], "review_blockers": result.get("plan", {}).get(
            "review_flags", []), "issues": issues, "queries": queries,
        "whole_clause_completeness": None, "legal_correctness": None,
    }
    path = directory / f"{PREFIX}_human_review.json"
    path.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "PRIVATE_REVIEW_PREPARED", "issue_count": len(issues),
            "query_count": len(queries), "rejected_quote_count": sum(
                item["source_binding"]["status"] == "rejected" for item in issues
            ), "request_count": 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-live-authorized", action="store_true")
    parser.add_argument("--reconcile-saved-review", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    clause, binding = load_reviewed_clause(ARTIFACT_DIRECTORY)
    if args.reconcile_saved_review:
        print(json.dumps(reconcile_saved_review(ARTIFACT_DIRECTORY, clause=clause,
                                                binding=binding)))
        return
    count_kwargs, generation_kwargs = capture_request(clause)
    mock = verify_mock_sdk_serialization(count_kwargs, generation_kwargs)
    prompt_hash = hashlib.sha256(generation_kwargs["contents"].encode("utf-8")).hexdigest()
    schema_hash = _sha(generation_kwargs["config"].response_json_schema)
    preparation = {
        **binding, "status": "PENDING_SEPARATE_API_OWNER_AUTHORIZATION",
        "model_id": MODEL, "source_preflight": "pass", "sdk_mock": mock,
        "prompt_sha256": prompt_hash, "schema_sha256": schema_hash,
        "limits": {"count_tokens": 1, "generate_content": 1, "retries": 0,
                   "input_tokens": 1024, "output_tokens": 1024, "timeout_ms": 30_000},
        "request_count": 0,
    }
    preparation_path = ARTIFACT_DIRECTORY / f"{PREFIX}_preparation.json"
    review_path = ARTIFACT_DIRECTORY / f"{PREFIX}_human_review.json"
    result_path = ARTIFACT_DIRECTORY / f"{PREFIX}_result.json"
    ledger_path = ARTIFACT_DIRECTORY / f"{PREFIX}_ledger.jsonl"
    if not args.execute_live_authorized:
        preparation_path.write_text(json.dumps(preparation, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
        if not review_path.exists():
            review_path.write_text(json.dumps({
                **binding, "status": "AWAITING_LIVE_RESULT", "schema_sha256": schema_hash,
                "issues": [], "queries": [], "whole_clause_completeness": None,
                "legal_correctness": None,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": preparation["status"], "source_preflight": "pass",
                          "sdk_mock": "pass", "request_count": 0,
                          "schema_sha256": schema_hash}))
        return

    if result_path.exists() or ledger_path.exists():
        raise ValueError("lite_diagnostic_already_reserved")
    if not preparation_path.exists():
        raise ValueError("lite_offline_preparation_missing")
    saved = json.loads(preparation_path.read_text(encoding="utf-8"))
    if any(saved.get(key) != preparation.get(key) for key in (
        "contract_id", "ocr_run_id", "clause_id", "source_identity_sha256",
        "prompt_sha256", "schema_sha256", "limits",
    )):
        raise ValueError("lite_preparation_identity_changed")
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    os.environ.pop("PYTHON_DOTENV_DISABLED", None)
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("lite_credential_missing")
    operations, events, statuses = [], [], []
    response_box = {}
    runtime = GeminiRuntime.from_env()
    runtime.event_sink = events.append

    def record_http_status(response):
        statuses.append(response.status_code)

    with ledger_path.open("x", encoding="utf-8") as ledger:
        def reserve(operation):
            expected = (COUNT_OPERATION, GENERATION_OPERATION)
            if len(operations) >= 2 or operation != expected[len(operations)]:
                raise ValueError("lite_request_budget_exhausted")
            ledger.write(json.dumps({"operation": operation,
                                     "reserved_at": datetime.now(UTC).isoformat()}) + "\n")
            ledger.flush()
            operations.append(operation)

        with genai.Client(
            vertexai=False, api_key=api_key,
            http_options=types.HttpOptions(
                base_url="https://generativelanguage.googleapis.com/", api_version="v1beta",
                timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1),
                client_args={"event_hooks": {"response": [record_http_status]}},
            ),
        ) as client:
            def generate_content(**kwargs):
                response = client.models.generate_content(**kwargs)
                response_box["response"] = response
                return response

            proxy = SimpleNamespace(models=SimpleNamespace(
                count_tokens=client.models.count_tokens, generate_content=generate_content,
            ))
            provider = GeminiSemanticLiteProvider(
                model=MODEL, api_key=api_key, client=proxy, runtime=runtime,
                max_input_tokens=1024, max_output_tokens=1024, max_attempts=1,
                timeout_ms=30_000, on_request=reserve,
            )
            try:
                proposal = provider.propose(clause)
            except SemanticPlannerRequestError as exc:
                outcome = {"status": "failed", "lite_dto_validation": "not_passed",
                           "error": {"category": exc.category, "http_status": exc.http_status,
                                     "retryable": exc.retryable, "operation": exc.operation,
                                     "correlation_id": exc.correlation_id}}
            else:
                plan = GeminiSemanticLiteLegalQueryPlanner(provider=provider).validate_proposal(
                    clause, proposal,
                    ocr_run_id=UUID(binding["ocr_run_id"]),
                )
                matches = []
                for issue in proposal.issues:
                    try:
                        bound, _attrs = _bind_quote(clause, issue.exact_quote)
                        matches.append({"result": "unique_exact_match", "segment_index": bound.segment_index,
                                        "start_offset": bound.start_offset,
                                        "end_offset": bound.end_offset})
                    except ValueError:
                        matches.append({"result": "rejected"})
                outcome = {
                    "status": "validated" if plan.status == "ready" else plan.status,
                    "lite_dto_validation": "pass", "proposal": proposal.model_dump(mode="json"),
                    "quote_bindings": matches, "v2_grounding_status": plan.status,
                    "query_issue_bindings": [query.covers_issue_ids for query in plan.planned_queries],
                    "plan": plan.model_dump(mode="json"), "error": None,
                }

    response_details = _result_from_response(response_box.get("response"))
    result = {**binding, **outcome, **response_details,
              "created_at": datetime.now(UTC).isoformat(), "model_id": MODEL,
              "prompt_sha256": prompt_hash, "schema_sha256": schema_hash,
              "http_statuses": statuses, "http_schema_accepted": len(statuses) == 2 and statuses[1] == 200,
              "request_count": len(operations), "operations": operations,
              "telemetry": [asdict(event) for event in events],
              "human_semantic_correctness": None, "whole_clause_complete": None,
              "authorization": "EXHAUSTED_OR_STOPPED"}
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if result.get("lite_dto_validation") == "pass":
        reconcile_saved_review(ARTIFACT_DIRECTORY, clause=clause, binding=binding)
    print(json.dumps({key: result[key] for key in (
        "status", "http_statuses", "http_schema_accepted", "request_count",
        "lite_dto_validation", "finish_reasons", "usage", "error",
    )}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print('{"status":"local_diagnostic_failed","details_suppressed":true}')
        raise SystemExit(1) from None
