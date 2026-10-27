"""Fail-closed readiness audit for offline Legal Parser artifacts."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.schemas.legal_parser import ParsedLegalDocument, ParserStatus

PRIORITY_CASES = {
    "132934": "amendment instruction, quoted clause and quoted points",
    "130974": "sequential amendment instructions and quote boundaries",
    "134516": "decision and attached regulation scopes",
    "135139": "empty HTML source",
    "137463": "duplicate Article 22",
    "129591": "unresolved amendment quote boundary",
}


def audit_document(document: ParsedLegalDocument) -> dict[str, Any]:
    """Check contract invariants without implying source fidelity or legal approval."""
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    node_map = {node.node_id: node for node in document.nodes}

    def error(code: str, detail: str = "") -> None:
        errors.append({"code": code, **({"detail": detail} if detail else {})})

    if not document.source.document_id.strip() or not document.source.origin.strip():
        error("SOURCE_METADATA_INCOMPLETE")
    if not document.parser_version.strip() or not document.serializer_version.strip():
        error("VERSION_METADATA_INCOMPLETE")
    if not document.source.raw_html_sha256:
        error("SOURCE_HASH_MISSING")
    if not document.blocks or not document.nodes:
        error("EMPTY_SOURCE_OR_AST")
    if len(node_map) != len(document.nodes):
        error("DUPLICATE_NODE_ID")
    if document.unassigned_block_indices:
        error("UNASSIGNED_SOURCE_BLOCKS")

    block_ids = [block.block_index for block in document.blocks]
    if block_ids != list(range(len(document.blocks))):
        error("SOURCE_BLOCK_ORDER_INVALID")
    node_orders = [(node.scope_id, node.order) for node in document.nodes]
    if len(node_orders) != len(set(node_orders)):
        error("DUPLICATE_NODE_ORDER")
    for node in document.nodes:
        if not node.scope_id.strip():
            error("NODE_SCOPE_MISSING", node.node_id)
        if any(index not in set(block_ids) for index in node.source_block_indices):
            error("NODE_SOURCE_BLOCK_MISSING", node.node_id)
        if node.parent_id is not None:
            parent = node_map.get(node.parent_id)
            if parent is None:
                error("INVALID_PARENT_REFERENCE", node.node_id)
            elif parent.scope_id != node.scope_id:
                error("CROSS_SCOPE_PARENT", node.node_id)
            elif parent.order >= node.order:
                error("PARENT_ORDER_INVALID", node.node_id)

        start, end = node.canonical_text_span
        if start < 0 or end < start or end > len(document.canonical_text):
            error("NODE_SOURCE_SPAN_INVALID", node.node_id)
        elif document.canonical_text[start:end] != node.raw_text:
            error("NODE_SOURCE_SPAN_MISMATCH", node.node_id)

    # Parent graph cycle detection is iterative to handle large documents safely.
    state: dict[str, int] = {}
    for node_id in node_map:
        current = node_id
        path: set[str] = set()
        while current in node_map and state.get(current, 0) != 2:
            if current in path:
                error("PARENT_CYCLE", current)
                break
            path.add(current)
            state[current] = 1
            parent_id = node_map[current].parent_id
            if parent_id is None or parent_id not in node_map:
                break
            current = parent_id
        for visited in path:
            state[visited] = 2

    assigned = [index for node in document.nodes for index in node.source_block_indices]
    counts = Counter(assigned)
    if set(assigned) != set(block_ids) or any(count != 1 for count in counts.values()):
        error("SOURCE_BLOCK_OWNERSHIP_INVALID")
    if document.integrity.source_coverage_ratio != 1.0:
        error("SOURCE_BLOCK_COVERAGE_INCOMPLETE")
    if document.integrity.missing_block_indices or document.integrity.duplicate_block_indices:
        error("PARSER_INTEGRITY_FAILURE")

    for issue in document.issues:
        if issue.severity.value == "error":
            error("PARSER_ERROR", issue.code)
        elif issue.severity.value == "warning":
            warnings.append({"code": issue.code, **({"node_id": issue.node_id} if issue.node_id else {})})

    if errors or document.status is ParserStatus.REJECTED:
        assessment = "REJECTED"
    elif warnings or document.status is ParserStatus.NEEDS_REVIEW:
        assessment = "NEEDS_REVIEW"
    elif document.status is ParserStatus.ACCEPTED_FOR_CHUNKING:
        assessment = "STRUCTURALLY_ACCEPTED"
    else:
        assessment = "INSUFFICIENT_EVIDENCE"

    ready = assessment == "STRUCTURALLY_ACCEPTED"
    return {
        "document_id": document.source.document_id,
        "assessment": assessment,
        "ready_for_experimental_chunking": ready,
        "blocking_errors": errors,
        "warnings": warnings,
        "source_hash": document.source.raw_html_sha256,
        "parser_version": document.parser_version,
        "serializer_version": document.serializer_version,
        "block_count": len(document.blocks),
        "node_count": len(document.nodes),
        "source_coverage_ratio": document.integrity.source_coverage_ratio,
        "content_fidelity_verified": False,
        "human_review_status": "not_recorded",
        "legal_corpus_approved": False,
        "legal_status": "unverified",
    }


def audit_file(path: Path) -> dict[str, Any]:
    try:
        document = ParsedLegalDocument.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValidationError, ValueError) as exc:
        return {
            "document_id": path.stem,
            "assessment": "INSUFFICIENT_EVIDENCE",
            "ready_for_experimental_chunking": False,
            "blocking_errors": [{"code": "INVALID_PARSER_ARTIFACT", "detail": type(exc).__name__}],
            "warnings": [],
            "legal_corpus_approved": False,
        }
    return audit_document(document)


def audit_directory(directory: Path) -> dict[str, Any]:
    files = sorted(directory.glob("*.json"))
    documents = [audit_file(path) for path in files]
    by_id = {item["document_id"]: item for item in documents}
    priority_cases = []
    for document_id, concern in PRIORITY_CASES.items():
        observed = by_id.get(document_id)
        priority_cases.append(
            observed
            if observed is not None
            else {
                "document_id": document_id,
                "assessment": "INSUFFICIENT_EVIDENCE",
                "ready_for_experimental_chunking": False,
                "blocking_errors": [{"code": "SOURCE_AST_MAPPING_MISSING"}],
                "warnings": [],
                "audit_question": concern,
                "legal_corpus_approved": False,
            }
        )
    return {
        "report_version": "legal-parser-readiness-v1",
        "documents": documents,
        "priority_cases": priority_cases,
        "summary": dict(sorted(Counter(item["assessment"] for item in documents).items())),
        "source_fidelity_verified": False,
        "human_ground_truth_available": False,
        "legal_corpus_approved": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Directory of ParsedLegalDocument JSON files")
    parser.add_argument("--output", type=Path, required=True, help="JSON report output path")
    args = parser.parse_args()
    report = audit_directory(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
