"""Evaluate approved Phase 4 query gold against recorded internal retrieval runs."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def evaluate(gold: dict, run: dict) -> dict:
    if gold.get("approval_status") != "approved" or not gold.get("snapshot_sha256"):
        raise ValueError("approved snapshot-bound gold is required")
    if run.get("snapshot_sha256") != gold["snapshot_sha256"]:
        raise ValueError("retrieval snapshot mismatch")
    queries = gold.get("queries", [])
    if not queries or len({q["id"] for q in queries}) != len(queries):
        raise ValueError("nonempty unique gold queries are required")
    branches = ("dense", "lexical", "hybrid")
    metrics = {
        split: {branch: {"recall_at_5": 0.0, "recall_at_10": 0.0,
                         "recall_at_20": 0.0, "mrr_at_10": 0.0,
                         "ndcg_at_10": 0.0} for branch in branches}
        for split in ("tuning", "held_out")
    }
    retrieval_counts = {"tuning": 0, "held_out": 0}
    evidence_complete = evidence_query_count = parent_correct = parent_total = 0
    amendment_correct = amendment_total = blocker_correct = blocker_total = 0
    unsupported = validated_total = 0
    for query in queries:
        qid = query["id"]
        split = query.get("set")
        if split not in retrieval_counts:
            raise ValueError("gold query must belong to tuning or held_out")
        relevance = query["relevance"]
        relevant = {chunk_id for chunk_id, grade in relevance.items() if grade > 0}
        if any(type(v) is not int or v not in range(4) for v in relevance.values()):
            raise ValueError("gold relevance must use grades 0-3")
        if not relevant and query.get("category") != "no_basis":
            raise ValueError("unlabeled gold query")
        if not set(query.get("required_evidence", [])) <= relevant:
            raise ValueError("required evidence must be relevant")
        retrieval_counts[split] += bool(relevant)
        for branch in branches:
            ranked = run["branches"][branch][qid]
            if len(ranked) != len(set(ranked)):
                raise ValueError("duplicate ranked chunk")
            if not relevant:
                continue
            for k in (5, 10, 20):
                metrics[split][branch][f"recall_at_{k}"] += len(relevant & set(ranked[:k])) / len(relevant)
            first = next((rank for rank, chunk_id in enumerate(ranked[:10], 1)
                          if chunk_id in relevant), None)
            metrics[split][branch]["mrr_at_10"] += 1 / first if first else 0
            dcg = sum((2 ** relevance.get(chunk_id, 0) - 1) / math.log2(rank + 1)
                      for rank, chunk_id in enumerate(ranked[:10], 1))
            ideal = sum((2 ** grade - 1) / math.log2(rank + 1)
                        for rank, grade in enumerate(sorted(relevance.values(), reverse=True)[:10], 1))
            metrics[split][branch]["ndcg_at_10"] += dcg / ideal if ideal else 0

        evidence_rows = run["evidence"][qid]
        actual = {item["chunk_id"]: item for item in evidence_rows}
        if len(actual) != len(evidence_rows):
            raise ValueError("duplicate evidence chunk")
        expected = set(query.get("required_evidence", []))
        validated = {chunk_id for chunk_id, item in actual.items()
                     if item.get("state") == "validated_evidence"}
        if expected:
            evidence_query_count += 1
            evidence_complete += expected == validated
        unsupported += len(validated - expected)
        validated_total += len(validated)
        for chunk_id, parent_ids in query.get("parents", {}).items():
            parent_total += 1
            parent_correct += chunk_id in actual and set(actual[chunk_id].get("parent_ids", [])) == set(parent_ids)
        for chunk_id, status in query.get("amendments", {}).items():
            amendment_total += 1
            amendment_correct += actual.get(chunk_id, {}).get("amendment_status") == status
        for chunk_id, reasons in query.get("blockers", {}).items():
            blocker_total += 1
            blocker_correct += chunk_id in actual and set(actual[chunk_id].get("blocked_reason_codes", [])) == set(reasons)
    for split in metrics:
        for branch in branches:
            metrics[split][branch] = {
                name: value / retrieval_counts[split] if retrieval_counts[split] else None
                for name, value in metrics[split][branch].items()
            }
    held_out = metrics["held_out"]
    quality_gate = retrieval_counts["held_out"] > 0 and all(
                       held_out["hybrid"][name] >= max(held_out["dense"][name],
                                                      held_out["lexical"][name])
                       for name in ("recall_at_10", "mrr_at_10", "ndcg_at_10"))
    return {
        "snapshot_sha256": gold["snapshot_sha256"], "query_count": len(queries),
        "retrieval_query_count": retrieval_counts,
        "retrieval": metrics,
        "evidence_completeness": evidence_complete / evidence_query_count if evidence_query_count else None,
        "parent_expansion_accuracy": parent_correct / parent_total if parent_total else None,
        "amendment_resolution_accuracy": amendment_correct / amendment_total if amendment_total else None,
        "citation_blocker_accuracy": blocker_correct / blocker_total if blocker_total else None,
        "unsupported_evidence_rate": unsupported / validated_total if validated_total else 0.0,
        "safety_gate": evidence_query_count > 0 and unsupported == 0
        and evidence_complete == evidence_query_count
        and parent_correct == parent_total and amendment_correct == amendment_total
        and blocker_correct == blocker_total,
        "quality_gate": quality_gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(json.loads(args.gold.read_text(encoding="utf-8")),
                              json.loads(args.run.read_text(encoding="utf-8"))),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
