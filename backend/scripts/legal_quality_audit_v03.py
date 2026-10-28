"""Audit quarantine codes and compare pinned corpus runs without claiming legal accuracy."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.schemas.legal_parser import LegalHtmlSource, LegalNodeKind
from app.services.legal_parser import LegalHtmlParser

CAUSE_CLASS = {
    "table_parse_uncertain": "parser_table_representation_or_source_layout",
    "multiple_document_scopes_detected": "parser_scope_requires_review",
    "no_article_detected": "source_without_articles_or_unrecognized_heading",
    "duplicate_article_number_within_scope": "parser_scope_or_source_duplicate",
    "inferred_quote_boundary_before_new_amendment": "parser_quote_boundary_ambiguous",
    "quoted_point_parent_unresolved": "source_direct_point_quote_or_parser_parent_ambiguity",
    "unclosed_amendment_quote": "source_quote_boundary_ambiguous",
    "empty_source_content": "source_empty_html",
    "UNKNOWN_NODE_IN_CLAUSE": "chunker_conservative_unclassified_clause_content",
    "UNRESOLVED_STRUCTURE": "chunker_conservative_unclassified_structure",
    "TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY": "tokenizer_limit_no_safe_boundary",
    "POINT_WITH_REQUIRED_CONTEXT_EXCEEDS_TOKEN_LIMIT": "tokenizer_limit_required_context",
    "CHUNK_REQUIRES_REVIEW": "aggregate_chunk_review_code",
}


def _records(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def _source_tag(raw_html: str, dom_path: str) -> str | None:
    current: Tag | BeautifulSoup = BeautifulSoup(raw_html, "lxml")
    for name, ordinal in re.findall(r"([^/\[]+)\[(\d+)\]", dom_path):
        matches = current.find_all(name, recursive=False)
        index = int(ordinal) - 1
        if index >= len(matches):
            return None
        current = matches[index]
    return str(current) if isinstance(current, Tag) else None


def _evidence(
    source_db: Path, document_id: str, code: str, expected_hash: str | None
) -> dict[str, Any]:
    with sqlite3.connect(source_db) as db:
        row = db.execute(
            "SELECT source_sha256,raw_html FROM source_snapshots WHERE document_id=?",
            (document_id,),
        ).fetchone()
    if row is None:
        return {"document_id": document_id, "source_snapshot_available": False}
    source_hash, raw_html = row
    if hashlib.sha256(raw_html.encode("utf-8")).hexdigest() != source_hash or (
        expected_hash is not None and expected_hash != source_hash
    ):
        raise ValueError(f"Source snapshot hash mismatch: {document_id}")
    parsed = LegalHtmlParser().parse(
        LegalHtmlSource(document_id=document_id, raw_html=raw_html.encode("utf-8"))
    )
    issue = next((item for item in parsed.issues if item.code == code), None)
    block_index = issue.block_index if issue else None
    if block_index is None and code in {
        "UNKNOWN_NODE_IN_CLAUSE", "UNRESOLVED_STRUCTURE", "CHUNK_REQUIRES_REVIEW"
    }:
        block_index = next(
            (node.order for node in parsed.nodes if node.kind is LegalNodeKind.UNKNOWN and node.parent_id),
            None,
        )
    if block_index is None and code in {
        "TOKEN_LIMIT_NO_SAFE_LEGAL_BOUNDARY",
        "POINT_WITH_REQUIRED_CONTEXT_EXCEEDS_TOKEN_LIMIT",
    }:
        candidate = max(
            (node for node in parsed.nodes if node.kind in {LegalNodeKind.ARTICLE, LegalNodeKind.CLAUSE}),
            key=lambda node: len(node.raw_text),
            default=None,
        )
        block_index = candidate.order if candidate else None
    if block_index is None and parsed.blocks:
        block_index = 0
    block = next((item for item in parsed.blocks if item.block_index == block_index), None)
    raw_fragment = _source_tag(raw_html, block.source_dom_path) if block else None
    excerpt = raw_fragment or raw_html
    return {
        "document_id": document_id,
        "source_snapshot_available": True,
        "source_sha256": source_hash,
        "source_block_index": block_index,
        "source_dom_path": block.source_dom_path if block else None,
        "source_block_text_excerpt": block.text[:300] if block else None,
        "issue_has_direct_block_reference": issue is not None and issue.block_index is not None,
        "raw_html_excerpt": excerpt[:700],
        "excerpt_truncated": len(excerpt) > 700,
    }


def analyze_quarantine(output_dir: Path, source_db: Path) -> dict[str, Any]:
    documents = {
        item["document_id"]: item for item in _records(output_dir / "documents.jsonl")
    }
    sample_size = len(documents)
    groups: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    examples: dict[tuple[str, str], str] = {}
    combinations: Counter[str] = Counter()
    for record in _records(output_dir / "quarantine.jsonl"):
        group, document_id = record["code"], record["document_id"]
        groups[group]["_documents"].add(document_id)
        codes = sorted(set(record.get("codes", [])))
        combinations[f"{group}|{','.join(codes)}"] += 1
        for code in codes:
            groups[group][code].add(document_id)
            examples.setdefault((group, code), document_id)
    result = {}
    for group, codes in sorted(groups.items()):
        total = len(codes["_documents"])
        result[group] = {
            "documents": total,
            "share_of_sample_percent": round(total / sample_size * 100, 1) if sample_size else 0,
            "codes": [
                {
                    "code": code,
                    "documents": len(ids),
                    "within_group_percent": round(len(ids) / total * 100, 1),
                    "cause_class": CAUSE_CLASS.get(code, "unclassified_warning"),
                    "evidence": _evidence(
                        source_db,
                        examples[(group, code)],
                        code,
                        documents.get(examples[(group, code)], {}).get("source_sha256"),
                    ),
                }
                for code, ids in sorted(codes.items(), key=lambda item: (-len(item[1]), item[0]))
                if code != "_documents"
            ],
        }
    return {
        "sample_size": sample_size,
        "groups": result,
        "unique_quarantined_documents": len(set().union(*(v["_documents"] for v in groups.values()))),
        "top_code_combinations": combinations.most_common(20),
        "evidence_is_independent_ground_truth": False,
    }


def compare_runs(before: Path, after: Path) -> dict[str, Any]:
    old = {item["document_id"]: item for item in _records(before / "documents.jsonl")}
    new = {item["document_id"]: item for item in _records(after / "documents.jsonl")}
    common = sorted(old.keys() & new.keys())
    if len(common) != len(old) or len(common) != len(new):
        raise ValueError("Document ID sets differ; runs are not directly comparable")
    if any(old[doc]["source_sha256"] != new[doc]["source_sha256"] for doc in common):
        raise ValueError("Source hashes differ; runs are not directly comparable")
    if any(old[doc]["dataset_revision"] != new[doc]["dataset_revision"] for doc in common):
        raise ValueError("Dataset revisions differ; runs are not directly comparable")
    transitions = Counter(
        (old[doc]["pipeline_status"], new[doc]["pipeline_status"]) for doc in common
    )
    before_metrics = json.loads((before / "metrics.json").read_text(encoding="utf-8"))
    after_metrics = json.loads((after / "metrics.json").read_text(encoding="utf-8"))
    before_manifest = json.loads((before / "run_manifest.json").read_text(encoding="utf-8"))
    after_manifest = json.loads((after / "run_manifest.json").read_text(encoding="utf-8"))
    for label, documents, manifest in (
        ("before", old, before_manifest),
        ("after", new, after_manifest),
    ):
        versions = {record.get("parser_version") for record in documents.values()}
        if versions != {manifest.get("parser_version")}:
            raise ValueError(f"{label} manifest parser version differs from document records")
    return {
        "documents_compared": len(common),
        "dataset_revision": after_metrics["revision"],
        "before_pipeline_version": before_metrics["pipeline_version"],
        "after_pipeline_version": after_metrics["pipeline_version"],
        "before_parser_version": before_manifest["parser_version"],
        "after_parser_version": after_manifest["parser_version"],
        "before_status_counts": before_metrics["status_counts"],
        "after_status_counts": after_metrics["status_counts"],
        "before_parent_contexts": before_metrics["parent_contexts"],
        "after_parent_contexts": after_metrics["parent_contexts"],
        "before_retrieval_chunks": before_metrics["retrieval_chunks"],
        "after_retrieval_chunks": after_metrics["retrieval_chunks"],
        "before_peak_rss_mib": None,
        "after_peak_rss_mib": None,
        "transitions": [
            {"from": source, "to": target, "documents": count}
            for (source, target), count in sorted(transitions.items())
        ],
        "changed_status_example_ids": [
            doc for doc in common if old[doc]["pipeline_status"] != new[doc]["pipeline_status"]
        ][:20],
        "source_hashes_equal": True,
        "legal_accuracy_verified": False,
    }


def verify_source_alignment(output_dir: Path, source_db: Path) -> dict[str, Any]:
    """Reparse source snapshots and compare exported spans/text, not semantic accuracy."""
    documents = {
        item["document_id"]: item
        for item in _records(output_dir / "documents.jsonl")
        if item["pipeline_status"] == "chunked"
    }
    chunks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    parents: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in _records(output_dir / "retrieval_chunks.jsonl"):
        chunks[item["document_id"]].append(item)
    for item in _records(output_dir / "parent_contexts.jsonl"):
        parents[item["document_id"]].append(item)
    failures: Counter[str] = Counter()
    child_count = parent_count = 0
    with sqlite3.connect(source_db) as db:
        for document_id, exported in documents.items():
            row = db.execute(
                "SELECT source_sha256,raw_html FROM source_snapshots WHERE document_id=?",
                (document_id,),
            ).fetchone()
            if row is None:
                failures["SOURCE_SNAPSHOT_MISSING"] += 1
                continue
            source_hash, raw_html = row
            if source_hash != exported["source_sha256"] or hashlib.sha256(
                raw_html.encode("utf-8")
            ).hexdigest() != source_hash:
                failures["SOURCE_HASH_MISMATCH"] += 1
                continue
            parsed = LegalHtmlParser().parse(
                LegalHtmlSource(document_id=document_id, raw_html=raw_html.encode("utf-8"))
            )
            if parsed.parser_version != exported["parser_version"]:
                failures["PARSER_VERSION_MISMATCH"] += 1
                continue
            blocks = {block.block_index: block for block in parsed.blocks}
            for kind, records in (("parent", parents[document_id]), ("child", chunks[document_id])):
                for item in records:
                    if kind == "parent":
                        parent_count += 1
                    else:
                        child_count += 1
                    indexes = item["source_block_indices"]
                    spans = item["source_spans"]
                    if any(index not in blocks for index in indexes):
                        failures["SOURCE_BLOCK_MISSING"] += 1
                        continue
                    if indexes != [span["block_index"] for span in spans]:
                        failures["SPAN_INDEX_MISMATCH"] += 1
                    if item["source_text"] != "\n\n".join(blocks[index].text for index in indexes):
                        failures["SOURCE_TEXT_MISMATCH"] += 1
                    if any(
                        blocks[span["block_index"]].canonical_text_span
                        != (span["start"], span["end"])
                        for span in spans
                        if span["block_index"] in blocks
                    ):
                        failures["SOURCE_SPAN_MISMATCH"] += 1
    return {
        "chunked_documents_checked": len(documents),
        "children_checked": child_count,
        "parents_checked": parent_count,
        "self_consistency_failures": dict(sorted(failures.items())),
        "raw_html_text_fidelity_or_semantic_accuracy_verified": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {
        "before_quarantine": analyze_quarantine(args.before, args.source_db),
        "after_quarantine": analyze_quarantine(args.after, args.source_db),
        "comparison": compare_runs(args.before, args.after),
        "after_source_alignment": verify_source_alignment(args.after, args.source_db),
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["comparison"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
