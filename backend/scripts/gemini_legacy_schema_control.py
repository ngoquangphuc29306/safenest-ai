"""Opt-in diagnostic: exact v2 envelope with the legacy response schema only.

Default execution is offline preparation. The live flag requires separate owner
authorization; it never authorizes itself. Results belong in ignored fixtures.
"""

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
from uuid import uuid4

from pydantic import ValidationError

from app.integrations.ai.gemini_legal_queries import _Candidate
from app.integrations.ai.gemini_semantic_query_planner import (
    GeminiSemanticQueryPlannerProvider,
    SemanticPlannerRequestError,
    _classify,
)
from app.integrations.ai.runtime import GeminiRuntime, ai_request_context
from app.schemas.contract_legal_queries import ContractClause
from app.services.legal_query_planning import _source_identity

MODEL = "gemini-3.5-flash-lite"
COUNT_OPERATION = "legacy_schema_control_count_tokens"
GENERATION_OPERATION = "legacy_schema_control_generation"
ARTIFACT_DIRECTORY = (
    Path(__file__).resolve().parents[1]
    / "tests/fixtures/contracts/review_output/3.0-3.1-3.2"
)
PREFIX = "planner_v2_legacy_schema_control"


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def capture_envelopes(clause: ContractClause) -> tuple[dict, dict]:
    """Run production prompt/config construction without HTTP or response validation."""
    captured = None

    class CaptureModels:
        def count_tokens(self, **_kwargs):
            # Only captures construction; live execution must count the real prompt.
            return SimpleNamespace(total_tokens=0)

        def generate_content(self, **kwargs):
            nonlocal captured
            captured = kwargs
            raise SemanticPlannerRequestError("diagnostic_envelope_captured")

    provider = GeminiSemanticQueryPlannerProvider(
        model=MODEL, api_key="offline-capture-placeholder",
        client=SimpleNamespace(models=CaptureModels()),
        runtime=GeminiRuntime(event_sink=lambda _event: None),
        max_input_tokens=1024, max_output_tokens=384, max_attempts=1,
        timeout_ms=30_000, omit_attribute_max_items=True,
    )
    try:
        provider.propose(clause)
    except SemanticPlannerRequestError as exc:
        if exc.category != "diagnostic_envelope_captured" or captured is None:
            raise
    if captured is None:
        raise ValueError("diagnostic_capture_failed")
    control = {**captured, "config": captured["config"].model_copy(
        deep=True, update={"response_json_schema": _Candidate.model_json_schema()},
    )}
    return captured, control


def load_reviewed_clause(directory: Path) -> tuple[ContractClause, dict]:
    """Bind the same development Dieu 6 to the original review and OCR run."""
    def read(name):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    saved = read("planner_v2_35_schema_complexity_20261101_result.json")
    clauses = read("clauses.json")
    pages = read("ocr_pages.json")
    decisions = read("review_decisions.json")
    reconciliation = read("human_review_reconciliation.json")
    evaluation = read("planner_v2_live_evaluation.json")
    review = read("planner_v2_human_review.json")
    matches = [x for x in clauses["clauses"] if x["clause_id"] == saved["clause_id"]]
    if len(matches) != 1 or matches[0]["review_blockers"]:
        raise ValueError("clause_selection_or_blockers_invalid")
    clause = ContractClause.model_validate({
        k: v for k, v in matches[0].items() if k in ContractClause.model_fields
    })
    reviewed = [x for x in review["clauses"] if x["clause_id"] == clause.clause_id]
    ratings = [x for x in decisions["fragments"] if x["clause_id"] == clause.clause_id]
    checks = [
        not clause.query_generation_blockers,
        all(str(x["contract_id"]) == str(clause.contract_id)
            for x in (saved, clauses, pages, reconciliation, evaluation, review)),
        all(str(x) == str(saved["ocr_run_id"]) for x in (
            clauses["run_id"], pages["run_id"], decisions["run_id"],
            reconciliation["ocr_run_id"], evaluation["ocr_run_id"], review["ocr_run_id"],
        )),
        hashlib.sha256((directory / "review_decisions.json").read_bytes()).hexdigest()
        == reconciliation["decision_file_sha256"],
        len(ratings) == 1 and ratings[0]["rating"].casefold() == "correct",
        evaluation["evaluation_partition"]["is_held_out"] is False,
        len(reviewed) == 1 and reviewed[0]["source_text"] == clause.source_text,
        len(reviewed) == 1 and _source_identity(clause)
        == saved["source_identity_sha256"] == reviewed[0]["source_identity_sha256"],
    ]
    for segment in clause.source_segments:
        page = next(x for x in pages["pages"] if x["page_number"] == segment.page_number)
        checks.extend([
            segment.source_sha256 is not None,
            segment.source_sha256 == page["verified_source_sha256"]
            == reconciliation["source_manifest"]["page_hashes"][str(segment.page_number)],
            page["blocks"][segment.block_index]["text"][segment.start_offset:segment.end_offset]
            == segment.source_text,
        ])
    if not all(checks):
        raise ValueError("review_source_binding_failed")
    return clause, {
        "contract_id": str(clause.contract_id), "ocr_run_id": saved["ocr_run_id"],
        "clause_id": clause.clause_id, "source_identity_sha256": _source_identity(clause),
        "evaluation_partition": evaluation["evaluation_partition"], "source_preflight": "pass",
    }


def execute_control(clause: ContractClause, *, client, runtime: GeminiRuntime,
                    reserve_request) -> dict:
    """One count and at most one generation; never invoke v2 output validation."""
    baseline, control = capture_envelopes(clause)
    correlation_id = uuid4().hex
    operation = COUNT_OPERATION
    operations = []
    result = {
        "model_id": MODEL, "correlation_id": correlation_id,
        "baseline_schema_sha256": fingerprint(baseline["config"].response_json_schema),
        "control_schema_sha256": fingerprint(control["config"].response_json_schema),
        "prompt_sha256": hashlib.sha256(control["contents"].encode("utf-8")).hexdigest(),
        "transport_accepted": False, "http_status": None, "finish_reasons": [],
        "legacy_dto_validation": "not_run", "semantic_plan_validation": "not_run_by_design",
        "source_grounding": "not_evaluated_by_control", "error": None,
        "legacy_candidate": None, "private_response_text": None,
        "human_semantic_correctness": None, "whole_clause_completeness": None,
    }

    def reserve(op):
        expected = [COUNT_OPERATION, GENERATION_OPERATION]
        if len(operations) >= 2 or op != expected[len(operations)]:
            raise ValueError("diagnostic_request_budget_exhausted")
        reserve_request(op)
        operations.append(op)

    common = dict(model=MODEL, max_attempts=1, initial_backoff_seconds=0,
                  max_backoff_seconds=0, classify_error=_classify, before_attempt=reserve)
    try:
        with ai_request_context(item_id=clause.clause_id, correlation_id=correlation_id):
            counted = runtime.request(
                lambda: client.models.count_tokens(model=MODEL, contents=control["contents"]),
                operation=COUNT_OPERATION,
                token_reservation=max(1, (len(control["contents"].encode("utf-8")) + 3) // 4),
                token_status="BYTE_DIV_4_ESTIMATE",
                response_tokens=lambda r: getattr(r, "total_tokens", None), **common,
            )
            count = getattr(counted, "total_tokens", None)
            if type(count) is not int or count < 0:
                raise SemanticPlannerRequestError("token_count_invalid")
            result["preflight_tokens"] = count
            if count > 1024:
                raise SemanticPlannerRequestError("input_token_budget")
            operation = GENERATION_OPERATION
            response = runtime.request(
                lambda: client.models.generate_content(**control),
                operation=GENERATION_OPERATION, token_reservation=count + 384,
                token_status="COUNTED_PLUS_OUTPUT_RESERVATION",
                response_tokens=lambda r: getattr(getattr(r, "usage_metadata", None),
                                                 "prompt_token_count", None),
                response_output_tokens=lambda r: getattr(getattr(r, "usage_metadata", None),
                                                        "candidates_token_count", None), **common,
            )
    except Exception as exc:
        failure = _classify(exc)
        result.update(status="request_failed", error={
            "category": failure.category, "http_status": failure.http_status,
            "retryable": failure.retryable, "operation": operation,
            "correlation_id": correlation_id,
        }, request_count=len(operations), operations=operations)
        return result

    result.update(transport_accepted=True, request_count=len(operations), operations=operations)
    status = getattr(getattr(response, "sdk_http_response", None), "status_code", None)
    result["http_status"] = status if type(status) is int else None
    for candidate in getattr(response, "candidates", None) or []:
        reason = getattr(candidate, "finish_reason", None)
        reason = getattr(reason, "value", reason)
        result["finish_reasons"].append(reason if reason in {
            "STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "OTHER", "LANGUAGE",
            "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "FINISH_REASON_UNSPECIFIED",
        } else "UNKNOWN")
    text = getattr(response, "text", None)
    result["private_response_text"] = text if isinstance(text, str) else None
    try:
        result["legacy_candidate"] = _Candidate.model_validate_json(text).model_dump(mode="json")
        result.update(legacy_dto_validation="pass", status="legacy_dto_valid")
    except (ValidationError, ValueError, TypeError):
        result.update(legacy_dto_validation="fail", status="legacy_response_invalid")
    if "MAX_TOKENS" in result["finish_reasons"]:
        result["status"] = "output_budget_exhausted"
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-live-authorized", action="store_true",
                        help="Use only after separate API-owner approval of this control")
    args = parser.parse_args()
    # Provider logging must never emit payloads in this private diagnostic.
    logging.disable(logging.CRITICAL)
    clause, binding = load_reviewed_clause(ARTIFACT_DIRECTORY)
    baseline, control = capture_envelopes(clause)
    preparation = {
        **binding, "status": "PENDING_NEW_EXPLICIT_AUTHORIZATION", "request_count": 0,
        "model_id": MODEL, "changed_request_value": "generationConfig.responseJsonSchema",
        "baseline_schema_sha256": fingerprint(baseline["config"].response_json_schema),
        "control_schema_sha256": fingerprint(control["config"].response_json_schema),
        "prompt_sha256": hashlib.sha256(control["contents"].encode("utf-8")).hexdigest(),
        "limits": {"count_tokens": 1, "generate_content": 1, "retries": 0,
                   "input_tokens": 1024, "output_tokens": 384, "timeout_ms": 30_000},
    }
    if not args.execute_live_authorized:
        path = ARTIFACT_DIRECTORY / f"{PREFIX}_preparation.json"
        path.write_text(json.dumps(preparation, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": preparation["status"], "source_preflight": "pass",
                          "request_count": 0, "control_schema_sha256": preparation["control_schema_sha256"]}))
        return

    result_path = ARTIFACT_DIRECTORY / f"{PREFIX}_result.json"
    ledger_path = ARTIFACT_DIRECTORY / f"{PREFIX}_ledger.jsonl"
    if result_path.exists() or ledger_path.exists():
        raise ValueError("diagnostic_already_reserved")
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    os.environ.pop("PYTHON_DOTENV_DISABLED", None)
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("credential_missing")
    events = []
    http_status_codes = []
    runtime = GeminiRuntime.from_env()
    runtime.event_sink = events.append

    def record_http_status(response):
        # Observe only the status, without retaining URL, headers or response body.
        http_status_codes.append(response.status_code)

    with ledger_path.open("x", encoding="utf-8") as ledger:
        def reserve(op):
            ledger.write(json.dumps({"operation": op, "reserved_at": datetime.now(UTC).isoformat()}) + "\n")
            ledger.flush()

        with genai.Client(
            vertexai=False, api_key=api_key,
            http_options=types.HttpOptions(base_url="https://generativelanguage.googleapis.com/",
                api_version="v1beta", timeout=30_000, retry_options=types.HttpRetryOptions(attempts=1),
                client_args={"event_hooks": {"response": [record_http_status]}}),
        ) as client:
            result = execute_control(clause, client=client, runtime=runtime, reserve_request=reserve)
    result["observed_http_status_codes"] = http_status_codes
    if len(http_status_codes) == 2:
        result["http_status"] = http_status_codes[1]
    result.update(**binding, created_at=datetime.now(UTC).isoformat(),
                  telemetry=[asdict(event) for event in events], authorization="EXHAUSTED_OR_STOPPED")
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: result[key] for key in (
        "status", "transport_accepted", "http_status", "finish_reasons", "legacy_dto_validation",
        "request_count", "error",
    )}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Validation errors can contain source text; never print their payload.
        print('{"status":"local_diagnostic_failed","details_suppressed":true}')
        raise SystemExit(1) from None
