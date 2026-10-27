"""Fail-closed readiness audit for offline Legal Parser artifacts."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.schemas.legal_parser import ParsedLegalDocument
from app.services.legal_parser_readiness import audit_document

PRIORITY_CASES = {
    "132934": "amendment instruction, quoted clause and quoted points",
    "130974": "sequential amendment instructions and quote boundaries",
    "134516": "decision and attached regulation scopes",
    "135139": "empty HTML source",
    "137463": "duplicate Article 22",
    "129591": "unresolved amendment quote boundary",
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
