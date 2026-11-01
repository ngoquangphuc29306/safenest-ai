"""Prepare a private, one-clause Gemini reasoning retest from saved live artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.integrations.ai.gemini_legal_reasoning import (
    GeminiLegalReasoner,
    GeminiReasoningError,
    GeminiReasoningSettings,
)
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.extractions import ContractExtractionResult
from app.schemas.mvp_contract_review import MvpPotentialRisk, MvpReferenceContext
from app.services.legal_query_planning import _source_identity
from app.services.legal_reasoning_mvp import validate_gemini_reasoning
from app.services.mvp_contract_review import (
    _is_structural_reference_excerpt,
    _rank_reasoning_references,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "tests/fixtures/contracts/review_output/2.0-2.2"
OUTPUT_DIR = SOURCE_DIR / "final_rag_retest"
MODEL = "gemini-3.5-flash-lite"
MAX_INPUT_TOKENS = 2048
MAX_OUTPUT_TOKENS = 1024
TIMEOUT_MS = 30_000
MAX_REQUESTS = 2  # One count_tokens and one generation; one attempt each.
MAX_ESTIMATED_COST_USD = 0.005
_RUN_ID = re.compile(r"^[A-Za-z0-9_]{1,32}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_once(path: Path, value) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def _validate_contract_source(clause: ContractClause,
                              extraction: ContractExtractionResult) -> None:
    pages = {page.page_number: page for page in extraction.pages}
    for segment in clause.source_segments:
        page = pages.get(segment.page_number)
        if page is None or segment.block_index >= len(page.blocks):
            raise ValueError("source_segment_identity_mismatch")
        block = page.blocks[segment.block_index]
        if block.text[segment.start_offset:segment.end_offset] != segment.source_text:
            raise ValueError("source_segment_offset_mismatch")
        provenance = page.provenance
        if (provenance is None or not segment.source_sha256
                or provenance.source_sha256 != segment.source_sha256
                or provenance.image_reference != segment.image_reference):
            raise ValueError("source_segment_provenance_mismatch")


def _validate_grounded_issues(clause: ContractClause, raw_issues: list[dict]) -> list[MvpPotentialRisk]:
    issues = [MvpPotentialRisk.model_validate(item) for item in raw_issues]
    if not issues:
        raise ValueError("no_saved_source_grounded_issues")
    for issue in issues:
        for span in issue.source_spans:
            if not 0 <= span.segment_index < len(clause.source_segments):
                raise ValueError("issue_source_segment_missing")
            segment = clause.source_segments[span.segment_index]
            start = span.start_offset - segment.start_offset
            end = span.end_offset - segment.start_offset
            if (span.page_number != segment.page_number or span.block_index != segment.block_index
                    or span.source_sha256 != segment.source_sha256 or start < 0 or end > len(
                        segment.source_text
                    ) or segment.source_text[start:end] != span.source_text):
                raise ValueError("issue_source_span_mismatch")
    return issues


def prepare(run_id: str) -> tuple[dict, ContractClause, list[MvpPotentialRisk],
                                  list[MvpReferenceContext]]:
    """Verify artifacts offline and persist a private request manifest; no service calls."""
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("invalid_run_id")
    files = {
        "ocr": SOURCE_DIR / "multipage_e2e_20261101_ocr.json",
        "clauses": SOURCE_DIR / "multipage_e2e_20261101_clauses.json",
        "result": SOURCE_DIR / "multipage_e2e_20261101_result.json",
        "evaluation": SOURCE_DIR / "multipage_e2e_20261101_evaluation_summary.json",
        "manifest": SOURCE_DIR / "preparation.json",
    }
    image_files = {
        1: ROOT / "tests/fixtures/contracts/2.0.jpg",
        2: ROOT / "tests/fixtures/contracts/2.2.jpg",
    }
    if any(not path.is_file() for path in (*files.values(), *image_files.values())):
        raise ValueError("saved_live_artifact_missing")
    raw_extraction = _read_json(files["ocr"])
    extraction = ContractExtractionResult.model_validate(raw_extraction)
    raw_clauses = _read_json(files["clauses"])
    raw_result = _read_json(files["result"])
    raw_eval = _read_json(files["evaluation"])
    manifest = _read_json(files["manifest"])
    if (raw_result.get("ocr_run_id") != str(extraction.ocr_run_id)
            or raw_result.get("report", {}).get("ocr_run_id") != str(extraction.ocr_run_id)
            or raw_result.get("report", {}).get("contract_id") != str(extraction.contract_id)
            or manifest.get("contract_id") != str(extraction.contract_id)
            or raw_eval.get("ocr_run_id") != str(extraction.ocr_run_id)
            or raw_eval.get("contract_id") != str(extraction.contract_id)):
        raise ValueError("saved_contract_or_ocr_identity_mismatch")
    expected_image_hashes = {
        int(page["page_number"]): page["image_sha256"]
        for page in manifest.get("pages", [])
    }
    for page in extraction.pages:
        expected_hash = expected_image_hashes.get(page.page_number)
        provenance = page.provenance
        image_path = image_files.get(page.page_number)
        if (expected_hash is None or provenance is None or not image_path
                or _sha256(image_path) != expected_hash
                or provenance.source_sha256 != expected_hash):
            raise ValueError("saved_page_source_hash_mismatch")
    item = next((value for value in raw_result["report"]["items"]
                 if "REFERENCE_CONTEXT_UNUSED" in value.get("review_flags", [])), None)
    if item is None:
        raise ValueError("target_reasoning_item_missing")
    raw_clause = next((value for value in raw_clauses if value.get("clause_id") == item["clause_id"]), None)
    if raw_clause is None:
        raise ValueError("saved_clause_identity_missing")
    clause = ContractClause.model_validate(raw_clause)
    _validate_contract_source(clause, extraction)
    if (clause.contract_id != extraction.contract_id
            or clause.source_text != item["source_text"]
            or clause.source_segments != [type(clause.source_segments[0]).model_validate(s)
                                          for s in item["source_segments"]]
            or _source_identity(clause) != item.get("source_identity_sha256")):
        raise ValueError("saved_clause_provenance_mismatch")
    attempts = item.get("query_attempts", [])
    accepted = [attempt for attempt in attempts if attempt.get("outcome") == "accepted_reference"]
    if len(accepted) != 1 or accepted[0].get("source_checked_context_count", 0) <= 0:
        raise ValueError("source_checked_pass_not_recorded")
    lineage = accepted[0].get("lineage", {})
    if (lineage.get("contract_id") != str(extraction.contract_id)
            or lineage.get("ocr_run_id") != str(extraction.ocr_run_id)
            or lineage.get("clause_id") != clause.clause_id
            or lineage.get("source_identity_sha256") != _source_identity(clause)
            or lineage.get("source_segments") != [
                segment.model_dump(mode="json") for segment in clause.source_segments
            ]
            or lineage.get("rewrite_depth") not in (0, 1)
            or not lineage.get("query_id")
            or not lineage.get("root_query_id")):
        raise ValueError("saved_query_lineage_mismatch")
    if raw_eval.get("source_checked_contexts") != 5 or raw_eval.get("source_checked_failures") != 0:
        raise ValueError("original_source_checked_evaluation_missing")
    source_checked = [MvpReferenceContext.model_validate(value)
                      for value in item.get("reference_contexts", [])]
    if not source_checked or any(
        reference.namespace_id != manifest.get("namespace_id")
        or reference.legal_status != "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng."
        for reference in source_checked
    ):
        raise ValueError("saved_reference_provenance_mismatch")
    query = accepted[0]["query_text"]
    ranked = _rank_reasoning_references([(query, reference) for reference in source_checked])
    if len(ranked) != 2 or any(
        _is_structural_reference_excerpt(ref.excerpt) for ref in ranked
    ):
        raise ValueError("two_substantive_references_not_available")
    if not any(token in clause.source_text.casefold() for token in ("chấm dứt", "đơn phương")):
        raise ValueError("accepted_query_not_bound_to_clause_source")
    issues = _validate_grounded_issues(clause, item.get("potential_risks", []))

    run_dir = OUTPUT_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    artifact_hashes = {name: _sha256(path) for name, path in files.items()}
    selected_refs = [reference.model_dump(mode="json") for reference in ranked]
    selected_path = run_dir / "selected_references.json"
    _write_json_once(selected_path, selected_refs)
    request_count = accepted[0].get("source_checked_context_count", 0)
    preflight = {
        "status": "offline_preflight_passed",
        "run_id": run_id,
        "contract_id": str(extraction.contract_id),
        "ocr_run_id": str(extraction.ocr_run_id),
        "clause_id": clause.clause_id,
        "source_identity_sha256": _source_identity(clause),
        "source_segment_count": len(clause.source_segments),
        "source_segments_verified_against_saved_ocr": True,
        "source_grounded_issue_count": len(issues),
        "accepted_query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
        "source_checked_context_pass_count": request_count,
        "source_checked_failures_in_live_artifact": raw_eval["source_checked_failures"],
        "saved_reference_fragment_count": len(source_checked),
        "selected_reference_count": len(ranked),
        "selected_references": [{
            "reference_index": index,
            "document_id": ref.document_id,
            "source_sha256": ref.source_sha256,
            "scope_id": ref.scope_id,
            "source_span": ref.source_span.model_dump(mode="json"),
            "excerpt_sha256": hashlib.sha256(ref.excerpt.encode("utf-8")).hexdigest(),
            "is_structural_heading": _is_structural_reference_excerpt(ref.excerpt),
            "legal_status": ref.legal_status,
        } for index, ref in enumerate(ranked)],
        "artifact_sha256": artifact_hashes,
        "request_limits": {
            "max_clauses": 1, "max_count_tokens": 1, "max_generation": 1,
            "retries": 0, "input_token_cap": MAX_INPUT_TOKENS,
            "output_token_cap": MAX_OUTPUT_TOKENS, "timeout_ms": TIMEOUT_MS,
            "estimated_cost_ceiling_usd": MAX_ESTIMATED_COST_USD,
        },
        "live_requests": 0,
    }
    _write_json_once(run_dir / "preflight.json", preflight)
    _write_json_once(run_dir / "human_review.json", {
        "legal_note_usefulness": None,
        "quote_accuracy": None,
        "legal_correctness": None,
        "whole_clause_completeness": None,
        "reviewer_decision": None,
    })
    return preflight, clause, issues, ranked


def execute(run_id: str) -> dict:
    """Run only after a separate API-owner approval and explicit CLI opt-in."""
    from app.core import config as _app_config  # Loads the project's standard backend/.env config.

    del _app_config
    preflight, clause, issues, references = prepare(run_id)
    settings = GeminiReasoningSettings.from_env()
    if settings.model != MODEL:
        raise ValueError("reasoning_model_mismatch")
    if any(os.getenv(name, "").strip() not in {"", MODEL} for name in (
        "GEMINI_LEGAL_QUERY_MODEL", "GEMINI_LEGAL_REASONING_MODEL",
    )):
        raise ValueError("reasoning_model_mismatch")
    settings = GeminiReasoningSettings(
        api_key=settings.api_key, model=MODEL, max_input_tokens=MAX_INPUT_TOKENS,
        max_output_tokens=MAX_OUTPUT_TOKENS, timeout_ms=TIMEOUT_MS,
    )
    run_dir = OUTPUT_DIR / run_id
    ledger = run_dir / "request_ledger.jsonl"
    if ledger.exists():
        raise ValueError("request_ledger_already_exists")
    request_events = []
    raw_response_metadata = {}

    def on_request(operation: str) -> None:
        if len(request_events) >= MAX_REQUESTS:
            raise RuntimeError("live_request_budget_exhausted")
        event = {"operation": operation, "timestamp_utc": datetime.now(UTC).isoformat()}
        with ledger.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        request_events.append(event)

    def on_response(operation: str, raw: str, finish_reason: str | None,
                    input_tokens: int | None, output_tokens: int | None) -> None:
        _write_json_once(run_dir / "raw_gemini_proposal.json", {
            "raw_response_text": raw,
        })
        raw_response_metadata.update({
            "operation": operation,
            "finish_reason": finish_reason,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        })

    reasoner = GeminiLegalReasoner(settings, on_request=on_request, on_response=on_response)
    started = time.perf_counter()
    try:
        result = reasoner.generate(clause, issues, references)
    except GeminiReasoningError as exc:
        output = {
            "status": "generation_failed",
            "category": exc.category,
            "operation": exc.operation,
            "http_status": exc.http_status,
            "correlation_id": exc.correlation_id,
            "provider_request_count": exc.request_count,
            "ledger_request_count": len(request_events),
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "raw_proposal_saved": (run_dir / "raw_gemini_proposal.json").exists(),
            "preflight_run_id": preflight["run_id"],
        }
        _write_json_once(run_dir / "result.json", output)
        return output
    latency_ms = round((time.perf_counter() - started) * 1000)
    validation_error = None
    observations = []
    try:
        _grounded_risks, observations = validate_gemini_reasoning(
            clause, result.candidate, issues, references,
        )
    except ValueError as exc:
        validation_error = str(exc)
    input_tokens = result.input_tokens
    output_tokens = result.output_tokens
    generation_cost = ((input_tokens * 0.30) + ((output_tokens or 0) * 2.50)) / 1_000_000
    conservative_cost = generation_cost + (input_tokens * 0.30) / 1_000_000
    output = {
        "status": "validated" if validation_error is None else "source_validation_failed",
        "model": MODEL,
        "finish_reason": raw_response_metadata.get("finish_reason"),
        "provider_request_count": result.request_count,
        "ledger_request_count": len(request_events),
        "correlation_id": result.correlation_id,
        "latency_ms": latency_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "legal_notes_proposed": len(result.candidate.legal_notes),
        "legal_observations_accepted": len(observations),
        "legal_notes_rejected_by_reference_validation": (
            len(result.candidate.legal_notes)
            if validation_error == "reasoning_reference_quote_invalid" else None
        ),
        "validator_error_code": validation_error,
        "generation_input_tokens": raw_response_metadata.get("input_tokens"),
        "candidate_status": result.candidate.status,
        "generation_cost_estimate_usd": round(generation_cost, 8),
        "conservative_cost_estimate_including_count_usd": round(conservative_cost, 8),
        "source_identity_sha256": _source_identity(clause),
        "reference_identity_bindings": [{
            "document_id": observation.document_id,
            "source_sha256": observation.source_sha256,
            "scope_id": observation.scope_id,
            "reference_index": observation.reference_index,
            "basis": observation.basis,
            "legal_status": observation.legal_status,
            "exact_quote_sha256": hashlib.sha256(
                observation.exact_quote.encode("utf-8")
            ).hexdigest(),
        } for observation in observations],
        "raw_proposal_saved": (run_dir / "raw_gemini_proposal.json").exists(),
        "preflight_run_id": preflight["run_id"],
    }
    _write_json_once(run_dir / "result.json", output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true", help="offline-only (default)")
    mode.add_argument("--execute-live-authorized", action="store_true",
                      help="requires a separate API-owner approval")
    parser.add_argument("--run-id", default=(
        "rag_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "_" + uuid4().hex[:6]
    ))
    args = parser.parse_args()
    if args.execute_live_authorized:
        result = execute(args.run_id)
    else:
        result, _clause, _issues, _references = prepare(args.run_id)
    # Only sanitized counters/status are printed; contract text and raw model output stay private.
    print(json.dumps({key: result[key] for key in (
        "status", "run_id", "clause_id", "source_identity_sha256",
        "selected_reference_count", "live_requests",
    ) if key in result}, ensure_ascii=True))


if __name__ == "__main__":
    main()
