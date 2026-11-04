"""Audit exported chunk JSONL structure and verified tokenizer limits."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from app.schemas.legal_chunker import ChunkType, EmbeddingEligibility, TokenCountStatus
from app.services.legal_embedding_segments import BKAI_MAX_INPUT_TOKENS, BKAI_MODEL_REVISION


def _read_jsonl(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            try:
                yield line_number, json.loads(line)
            except json.JSONDecodeError:
                yield line_number, None


def audit_chunk_export(
    output_dir: Path,
    *,
    max_input_tokens: int = BKAI_MAX_INPUT_TOKENS,
    expected_model_revision: str = BKAI_MODEL_REVISION,
) -> dict[str, Any]:
    issues: Counter[str] = Counter()
    documents: dict[str, dict[str, Any]] = {}
    for _line, record in _read_jsonl(output_dir / "documents.jsonl"):
        if not isinstance(record, dict) or not isinstance(record.get("document_id"), str):
            issues["INVALID_DOCUMENT_RECORD"] += 1
            continue
        document_id = record["document_id"]
        if document_id in documents:
            issues["DUPLICATE_DOCUMENT_ID"] += 1
        documents[document_id] = record

    parents: dict[str, tuple[str, str]] = {}
    for _line, record in _read_jsonl(output_dir / "parent_contexts.jsonl"):
        if not isinstance(record, dict):
            issues["INVALID_PARENT_RECORD"] += 1
            continue
        parent_id = record.get("parent_context_id")
        if not isinstance(parent_id, str) or parent_id in parents:
            issues["INVALID_OR_DUPLICATE_PARENT_ID"] += 1
            continue
        parents[parent_id] = (record.get("document_id", ""), record.get("scope_id", ""))

    chunk_ids: set[str] = set()
    ownership: dict[str, Counter[int]] = defaultdict(Counter)
    chunk_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    eligibility_counts: Counter[str] = Counter()
    token_status_counts: Counter[str] = Counter()
    candidate_count = verified_segment_count = 0
    max_verified_tokens = 0

    for _line, record in _read_jsonl(output_dir / "retrieval_chunks.jsonl"):
        if not isinstance(record, dict):
            issues["INVALID_CHUNK_RECORD"] += 1
            continue
        chunk_id = record.get("chunk_id")
        document_id = record.get("document_id")
        if not isinstance(chunk_id, str) or chunk_id in chunk_ids:
            issues["INVALID_OR_DUPLICATE_CHUNK_ID"] += 1
        else:
            chunk_ids.add(chunk_id)
        if document_id not in documents:
            issues["CHUNK_DOCUMENT_MISSING"] += 1
        else:
            chunk_counts[document_id] += 1

        chunk_type = record.get("chunk_type")
        type_counts[str(chunk_type)] += 1
        eligibility = record.get("embedding_eligibility")
        eligibility_counts[str(eligibility)] += 1
        if record.get("production_citation_eligible") is not False:
            issues["PRODUCTION_CITATION_FLAG_NOT_CLOSED"] += 1
        expected_eligibility = {
            ChunkType.PREAMBLE.value: EmbeddingEligibility.CONTEXT_ONLY.value,
            ChunkType.STRUCTURAL_CONTEXT.value: EmbeddingEligibility.CONTEXT_ONLY.value,
            ChunkType.AMENDMENT_INSTRUCTION.value: EmbeddingEligibility.BLOCKED_UNVERIFIED_AMENDMENT.value,
            ChunkType.QUOTED_PROVISION.value: EmbeddingEligibility.BLOCKED_UNVERIFIED_QUOTED_PROVISION.value,
        }.get(chunk_type)
        if expected_eligibility is not None and eligibility != expected_eligibility:
            issues["CHUNK_TYPE_ELIGIBILITY_MISMATCH"] += 1

        parent_id = record.get("parent_context_id")
        if parent_id is not None:
            parent = parents.get(parent_id)
            if parent is None:
                issues["PARENT_CONTEXT_MISSING"] += 1
            elif parent != (document_id, record.get("scope_id")):
                issues["PARENT_CONTEXT_SCOPE_MISMATCH"] += 1

        indexes = record.get("source_block_indices", [])
        spans = record.get("source_spans", [])
        if not isinstance(indexes, list) or not isinstance(spans, list):
            issues["INVALID_SOURCE_PROVENANCE"] += 1
        else:
            if indexes != [span.get("block_index") for span in spans if isinstance(span, dict)]:
                issues["SOURCE_SPAN_INDEX_MISMATCH"] += 1
            for index in indexes:
                if isinstance(index, int):
                    ownership[document_id][index] += 1
        context_indexes = record.get("context_source_block_indices", [])
        context_spans = record.get("context_source_spans", [])
        if context_indexes != [span.get("block_index") for span in context_spans if isinstance(span, dict)]:
            issues["CONTEXT_SPAN_INDEX_MISMATCH"] += 1

        token_status = record.get("token_count_status")
        token_status_counts[str(token_status)] += 1
        candidates = record.get("embedding_segment_candidates", [])
        candidate_count += len(candidates) if isinstance(candidates, list) else 0
        for candidate in candidates if isinstance(candidates, list) else []:
            if candidate.get("eligibility") != eligibility:
                issues["CANDIDATE_CHUNK_ELIGIBILITY_MISMATCH"] += 1
            if candidate.get("approved_for_embedding") is not False:
                issues["CANDIDATE_EMBEDDING_APPROVAL_NOT_CLOSED"] += 1
            status = candidate.get("token_count_status")
            token_count = candidate.get("token_count")
            if status == TokenCountStatus.VERIFIED.value:
                verified_segment_count += 1
                if not isinstance(token_count, int) or token_count > max_input_tokens:
                    issues["VERIFIED_SEGMENT_OVER_TOKEN_LIMIT"] += 1
                else:
                    max_verified_tokens = max(max_verified_tokens, token_count)
                if candidate.get("model_revision") != expected_model_revision:
                    issues["TOKENIZER_MODEL_REVISION_MISMATCH"] += 1
            elif status == TokenCountStatus.TOKEN_COUNT_UNVERIFIED.value and token_count is not None:
                issues["UNVERIFIED_SEGMENT_HAS_TOKEN_COUNT"] += 1

    coverage_documents = 0
    for document_id, document in documents.items():
        if document.get("pipeline_status") != "chunked":
            continue
        coverage_documents += 1
        expected_blocks = int(document.get("block_count", 0))
        counts = ownership[document_id]
        if len(counts) != expected_blocks or any(count != 1 for count in counts.values()):
            issues["SOURCE_BLOCK_OWNERSHIP_INVALID"] += 1
        if counts and (min(counts) != 0 or max(counts) != expected_blocks - 1):
            issues["SOURCE_BLOCK_COVERAGE_GAP"] += 1

    return {
        "audit_version": "legal-chunk-quality-audit-v0.1",
        "output_dir": str(output_dir),
        "documents": len(documents),
        "chunked_documents": coverage_documents,
        "parent_contexts": len(parents),
        "retrieval_chunks": len(chunk_ids),
        "chunk_types": dict(sorted(type_counts.items())),
        "embedding_eligibility": dict(sorted(eligibility_counts.items())),
        "token_status": dict(sorted(token_status_counts.items())),
        "embedding_candidates": candidate_count,
        "verified_embedding_segments": verified_segment_count,
        "max_verified_token_count": max_verified_tokens,
        "max_input_tokens": max_input_tokens,
        "production_citation_eligible_chunks": 0,
        "issues": dict(sorted(issues.items())),
        "passed_structural_export_checks": not issues,
        "semantic_accuracy_verified": False,
        "legal_corpus_approved": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--output-file", type=Path)
    parser.add_argument("--max-input-tokens", type=int, default=BKAI_MAX_INPUT_TOKENS)
    parser.add_argument("--model-revision", default=BKAI_MODEL_REVISION)
    args = parser.parse_args()
    report = audit_chunk_export(
        args.output_dir,
        max_input_tokens=args.max_input_tokens,
        expected_model_revision=args.model_revision,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output_file:
        args.output_file.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if report["passed_structural_export_checks"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
