"""Revalidate a saved real Gemini reasoning response without another API request."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningCandidate
from app.schemas.mvp_contract_review import (
    MvpContractRiskItem,
    MvpContractRiskReport,
    MvpLegalReference,
    MvpPotentialRisk,
)
from app.services.legal_reasoning_mvp import validate_gemini_reasoning
from scripts.gemini_legacy_schema_control import ARTIFACT_DIRECTORY
from scripts.run_ai_engine_live_mvp import PREFIX, prepare

SOURCE_PREFIX = f"{PREFIX}_replay_live"


def reconcile(directory: Path = ARTIFACT_DIRECTORY) -> dict:
    clause, binding, namespace, _preparation = prepare()
    source_path = directory / f"{SOURCE_PREFIX}_result.json"
    raw_path = directory / f"{SOURCE_PREFIX}_reasoning_raw.json"
    output_path = directory / f"{SOURCE_PREFIX}_reconciled_result.json"
    review_path = directory / f"{SOURCE_PREFIX}_reasoning_human_review.json"
    if output_path.exists() or review_path.exists():
        raise ValueError("reasoning_reconciliation_already_exists")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    if any(str(source.get(key)) != str(binding.get(key)) for key in (
        "contract_id", "ocr_run_id", "clause_id", "source_identity_sha256",
    )) or source.get("namespace_id") != namespace.namespace_id:
        raise ValueError("saved_reasoning_source_identity_mismatch")
    report = MvpContractRiskReport.model_validate(source["report"])
    if (len(report.items) != 1 or report.items[0].clause_id != clause.clause_id
            or report.items[0].source_text != clause.source_text
            or report.items[0].source_segments != clause.source_segments):
        raise ValueError("saved_reasoning_clause_identity_mismatch")
    item = report.items[0]
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    candidate = GeminiReasoningCandidate.model_validate_json(raw["response_text"])
    risks, observations = validate_gemini_reasoning(
        clause, candidate,
        [MvpPotentialRisk.model_validate(value.model_dump()) for value in item.potential_risks],
        [MvpLegalReference.model_validate(value.model_dump()) for value in item.legal_references[:2]],
    )
    item_flags = set(item.review_flags) - {"LEGAL_REASONING_FALLBACK"}
    if candidate.status == "uncertain":
        item_flags.add("LEGAL_REASONING_UNCERTAIN_REQUIRES_REVIEW")
    updated_item = MvpContractRiskItem.model_validate({
        **item.model_dump(mode="python"),
        "issue_explanation": candidate.explanation,
        "potential_risks": risks,
        "unclear_points": candidate.unclear_points,
        "student_questions": candidate.questions,
        "legal_observations": observations,
        "reasoning_status": "gemini_partial_source_checked" if candidate.status == "uncertain"
        else "gemini_source_checked",
        "reasoning_error_code": None,
        "review_flags": sorted(item_flags),
    })
    flags = set(report.review_flags) - {"LEGAL_REASONING_FALLBACK"}
    if candidate.status == "uncertain":
        flags.add("LEGAL_REASONING_UNCERTAIN_REQUIRES_REVIEW")
    updated_report = MvpContractRiskReport.model_validate({
        **report.model_dump(mode="python"), "items": [updated_item],
        "review_flags": sorted(flags),
    })
    payload = {
        **binding, "namespace_id": namespace.namespace_id,
        "source_live_result_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "source_raw_response_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        "status": "offline_reconciled_from_real_gemini_response",
        "gemini_requests_for_reconciliation": 0,
        "report": updated_report.model_dump(mode="json"),
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    review_path.write_text(json.dumps({
        **binding, "result_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
        "status": "PENDING_HUMAN_REVIEW", "semantic_correctness": None,
        "whole_clause_completeness": None,
        "risk_decisions": [{"risk_index": index, "decision": None, "note": None}
                           for index in range(len(risks))],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": payload["status"], "source_binding": "pass",
            "gemini_requests": 0, "risk_count": len(risks),
            "legal_observation_count": len(observations),
            "reasoning_status": updated_item.reasoning_status,
            "human_review_status": "PENDING_HUMAN_REVIEW"}


if __name__ == "__main__":
    print(json.dumps(reconcile(), ensure_ascii=False))
