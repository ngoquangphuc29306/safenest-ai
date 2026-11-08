"""Phase 3 retrieval diagnostics: what each retrieval layer returned, as identities, ranks and raw scores.

Observation only. The observer reads rows the repository ALREADY returned and the fused list the
retrieval service ALREADY produced; it makes no request, keeps no text, no vector, no query, no key,
and a failure inside it never reaches the pipeline (the callers wrap every call in ``_safely``).

Facts taken from the implementation (not assumed):
* dense (``legal_rag_search``, migration 0004): exact scan, field ``distance`` = pgvector ``<=>`` (cosine
  distance), ORDER BY ascending then chunk_id, so LOWER is closer;
* lexical (``legal_rag_lexical_search``, migration 0005): field ``score`` = ``ts_rank_cd``, ORDER BY
  descending then chunk_id, so HIGHER is better;
* fusion (``fuse_candidates``): rank starts at 1, at most POOL_SIZE rows per branch,
  score = sum over branches of 1 / (RRF_K + rank), sorted by (-score, chunk_id).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from app.services.contract_legal_retrieval import MAX_EXPANDED_PER_QUERY
from app.services.legal_retrieval import POOL_SIZE, RRF_K

OBSERVED = "OBSERVED"
NOT_RETURNED_WITHIN_K = "NOT_RETURNED_WITHIN_K"
FILTERED = "FILTERED"
UNAVAILABLE = "UNAVAILABLE"
INCONCLUSIVE = "INCONCLUSIVE"

BRANCHES = {
    "search": ("dense", "distance", "lower_is_better",
               "migration 0004: pgvector <=> cosine distance, ORDER BY ascending, ties by chunk_id"),
    "lexical_search": ("lexical", "score", "higher_is_better",
                       "migration 0005: ts_rank_cd, ORDER BY descending, ties by chunk_id"),
}
RRF_DESCRIPTION = {
    "formula": "sum over branches of 1 / (RRF_K + rank)", "k": RRF_K, "rank_base": 1, "branch_limit": POOL_SIZE,
    "tie_break": "chunk_id ascending (sort key is (-rrf_score, chunk_id))",
    "branches": ["dense", "lexical", "exact"], "top_k_limit": MAX_EXPANDED_PER_QUERY,
}
_ID = re.compile(r"[\w./:-]{1,200}")   # \w keeps Vietnamese letters (e.g. 105/2025/NĐ-CP); spaces are still rejected
_LABEL = re.compile(r"[0-9A-Za-z.-]{1,30}")

# Targets worth tracking: (label, document_id, article, clause, point). Resolved against the approved manifest.
TARGET_REFS = (
    ("B328_dat_coc", "91/2015/QH13", "328", None, None),
    ("B329_ky_cuoc", "91/2015/QH13", "329", None, None),
    ("B330_ky_quy", "91/2015/QH13", "330", None, None),
    ("B477", "91/2015/QH13", "477", None, None),
    ("B479", "91/2015/QH13", "479", None, None),
    ("B481", "91/2015/QH13", "481", None, None),
    ("B482", "91/2015/QH13", "482", None, None),
    ("K18_1_thue_mua", "29/2023/QH15", "18", "1", None),
    ("K18_2d", "29/2023/QH15", "18", "2", "d"),
    ("K18_2g", "29/2023/QH15", "18", "2", "g"),
    ("K21_4", "29/2023/QH15", "21", "4", None),
)
TARGET_328 = "B328_dat_coc"


def resolve_targets(manifest_path: Path, namespace_id: str) -> dict[str, dict]:
    """Full chunk ids from the approved manifest (never typed by hand)."""
    items = json.loads(manifest_path.read_text(encoding="utf-8"))["manifest"]["items"]
    targets = {}
    for label, doc, article, clause, point in TARGET_REFS:
        found = [i["chunk_id"] for i in items if i["document_id"] == doc and i["article_number"] == article
                 and i["clause_number"] == clause and i["point_label"] == point
                 and i["chunk_type"] in ("article", "clause", "point")]
        if len(found) != 1:
            raise ValueError("diagnostic_target_not_unique")
        targets[label] = {"namespace_id": namespace_id, "chunk_id": found[0]}
    return targets


def _text(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _score(row: dict, field: str):
    value = row.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def summarize_branch(method: str, rows, *, limit: int = POOL_SIZE) -> dict:
    """Identity, rank and raw score of each returned row. Only fields that exist are recorded."""
    branch, field, direction, source = BRANCHES[method]
    if not isinstance(rows, list):
        return {"status": INCONCLUSIVE, "branch": branch, "reason": "unexpected_response_shape"}
    candidates, malformed, seen, duplicates = [], 0, set(), 0
    for rank, row in enumerate(rows[:limit], 1):          # the same enumeration fuse_candidates uses
        if not isinstance(row, dict):
            malformed += 1
            continue
        chunk = (row.get("payload") or {}).get("chunk") if isinstance(row.get("payload"), dict) else None
        chunk = chunk if isinstance(chunk, dict) else {}
        chunk_id = _text(row.get("chunk_id"), _ID)
        duplicates += chunk_id in seen
        seen.add(chunk_id)
        candidates.append({
            "rank": rank, "chunk_id": chunk_id, "document_id": _text(row.get("document_id"), _ID),
            "scope_id": _text(row.get("scope_id"), _ID), "article_number": _text(chunk.get("article_number"), _LABEL),
            "clause_number": _text(chunk.get("clause_number"), _LABEL), "point_label": _text(chunk.get("point_label"), _LABEL),
            "score": _score(row, field),
        })
    return {"status": OBSERVED, "branch": branch, "returned_count": len(rows), "limit": limit,
            "recorded_count": len(candidates), "malformed_rows": malformed, "duplicate_ids": duplicates,
            "score_field": field, "score_direction": direction, "score_semantics_source": source,
            "scores_available": any(c["score"] is not None for c in candidates), "candidates": candidates}


def summarize_fused(candidates, *, namespace_id: str, branches: dict, top_k_limit: int = MAX_EXPANDED_PER_QUERY) -> dict:
    """The list the service received from retrieve(), with the RRF parts that can be recomputed exactly."""
    if not isinstance(candidates, list):
        return {"status": INCONCLUSIVE, "reason": "unexpected_response_shape"}
    ties: dict[float, int] = {}
    for c in candidates:
        ties[getattr(c, "rrf_score", None)] = ties.get(getattr(c, "rrf_score", None), 0) + 1
    observed = {name: {c["chunk_id"]: c["rank"] for c in b["candidates"]}
                for name, b in branches.items() if b and b.get("status") == OBSERVED}
    entries, mismatched = [], 0
    for position, c in enumerate(candidates, 1):
        ranks = dict(getattr(c, "branch_ranks", {}) or {})
        parts = {name: 1 / (RRF_K + rank) for name, rank in ranks.items() if isinstance(rank, int)}
        score = getattr(c, "rrf_score", None)
        consistent = all(observed[name].get(c.chunk_id) == ranks.get(name) for name in observed)
        mismatched += not consistent
        entries.append({
            "fused_rank": position, "chunk_id": _text(getattr(c, "chunk_id", None), _ID),
            "document_id": _text(getattr(c, "document_id", None), _ID),
            "namespace_matches": getattr(c, "namespace_id", None) == namespace_id,
            "dense_rank": ranks.get("dense"), "lexical_rank": ranks.get("lexical"), "exact_rank": ranks.get("exact"),
            "rrf_score": float(score) if isinstance(score, (int, float)) else None,
            "rrf_components": parts,
            "components_match_score": isinstance(score, (int, float)) and math.isclose(sum(parts.values()), score, rel_tol=1e-9),
            "tie_group_size": ties.get(score, 1), "selected_for_expansion": position <= top_k_limit,
        })
    ids = {e["chunk_id"] for e in entries}
    branch_ids = set().union(*[set(o) for o in observed.values()]) if observed else None
    return {"status": OBSERVED, "count": len(entries), "top_k_limit": top_k_limit,
            "ids_equal_union_of_observed_branches": None if branch_ids is None or len(observed) < 2 else ids == branch_ids,
            "branch_rank_mismatches": mismatched if observed else None, "candidates": entries}


def _branch_status(branch: dict | None, chunk_id: str) -> dict:
    if not branch:
        return {"status": UNAVAILABLE, "reason": "branch_not_observed"}
    if branch.get("status") != OBSERVED:
        return {"status": INCONCLUSIVE, "reason": branch.get("reason", "branch_not_usable")}
    for c in branch["candidates"]:
        if c["chunk_id"] == chunk_id:
            return {"status": OBSERVED, "rank": c["rank"], "score": c["score"]}
    return {"status": NOT_RETURNED_WITHIN_K, "returned_count": branch["returned_count"], "limit": branch["limit"],
            "branch_exhausted": branch["returned_count"] < branch["limit"]}


def target_status(target: dict, attempt: dict) -> dict:
    """Where one target chunk stood in each layer of one retrieval attempt (no value is invented)."""
    chunk_id = target["chunk_id"]
    if target["namespace_id"] != attempt["namespace_id"]:
        return {"status": INCONCLUSIVE, "reason": "namespace_mismatch"}
    dense, lexical = _branch_status(attempt.get("dense"), chunk_id), _branch_status(attempt.get("lexical"), chunk_id)
    fused_block = attempt.get("fused")
    if not fused_block:
        fused = {"status": UNAVAILABLE, "reason": "fused_list_not_observed"}
    elif fused_block.get("status") != OBSERVED:
        fused = {"status": INCONCLUSIVE, "reason": fused_block.get("reason", "fused_not_usable")}
    else:
        hit = next((e for e in fused_block["candidates"] if e["chunk_id"] == chunk_id and e["namespace_matches"]), None)
        if hit:
            fused = {"status": OBSERVED, "fused_rank": hit["fused_rank"], "dense_rank": hit["dense_rank"],
                     "lexical_rank": hit["lexical_rank"], "rrf_score": hit["rrf_score"],
                     "selected_for_expansion": hit["selected_for_expansion"], "tie_group_size": hit["tie_group_size"]}
        elif OBSERVED in (dense["status"], lexical["status"]):
            fused = {"status": FILTERED, "reason": "returned_by_a_branch_but_absent_from_the_fused_list"}
        else:
            fused = {"status": NOT_RETURNED_WITHIN_K, "fused_count": fused_block["count"]}
    return {"dense": dense, "lexical": lexical, "fused": fused}


def observation(statuses: dict) -> str:
    """One neutral sentence per attempt; it states what was seen, never why."""
    f = statuses.get("fused", {})
    if f.get("status") == OBSERVED:
        where = "inside" if f["selected_for_expansion"] else "outside"
        return f"fused_rank_{f['fused_rank']}_{where}_top_{MAX_EXPANDED_PER_QUERY}"
    if f.get("status") == NOT_RETURNED_WITHIN_K:
        return "not_returned_by_dense_or_lexical_within_k"
    return f"not_assessable_{f.get('status', UNAVAILABLE).lower()}"


class RetrievalObserver:
    """Collects one record per retrieval attempt. Holds no text; every field is an id, count, rank or score."""

    def __init__(self, namespace_id: str, targets: dict[str, dict] | None = None) -> None:
        self.namespace_id, self.targets = namespace_id, targets or {}
        self.attempts: list[dict] = []
        self._current: dict | None = None

    def begin(self, case_id, query: str, lexical_query: str | None = None) -> None:
        self._current = {
            # hashes only: whether the lexical branch got its own phrase, never the text
            "lexical_query_override": lexical_query is not None,
            "lexical_query_sha256": None if lexical_query is None else hashlib.sha256(lexical_query.encode("utf-8")).hexdigest(),
            "attempt_index": len(self.attempts) + 1, "case": case_id, "namespace_id": self.namespace_id,
            "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
            "dense": None, "lexical": None, "fused": None, "expansion": None, "error": None,
        }
        self.attempts.append(self._current)

    def record_branch(self, method: str, rows) -> None:
        if self._current is not None and method in BRANCHES:
            self._current[BRANCHES[method][0]] = summarize_branch(method, rows)

    def record_fused(self, candidates) -> None:
        if self._current is not None:
            self._current["fused"] = summarize_fused(
                candidates, namespace_id=self.namespace_id,
                branches={"dense": self._current["dense"], "lexical": self._current["lexical"]})

    def record_error(self, stage: str, exc: BaseException) -> None:
        if self._current is not None:
            self._current["error"] = {"stage": stage, "exception_type": type(exc).__name__}

    def record_expansion(self, selected, contexts) -> None:
        if self._current is None:
            return
        reasons: dict[str, int] = {}
        for context in contexts if isinstance(contexts, list) else []:
            for code in set(getattr(context, "blocked_reason_codes", None) or []):
                reasons[code] = reasons.get(code, 0) + 1
        selected_ids = [getattr(c, "chunk_id", None) for c in selected]
        expanded_ids = [getattr(getattr(c, "candidate", None), "chunk_id", None) for c in contexts]
        fused = self._current.get("fused")
        first = [e["chunk_id"] for e in fused["candidates"][:MAX_EXPANDED_PER_QUERY]] if fused and fused.get("status") == OBSERVED else None
        self._current["expansion"] = {
            "top_k_limit": MAX_EXPANDED_PER_QUERY, "selected_chunk_ids": selected_ids,
            "selected_equal_first_k_of_fused": None if first is None else first == selected_ids,
            "expanded_candidate_count": len(contexts), "expanded_ids_equal_selected": expanded_ids == selected_ids,
            "blocked_reason_code_counts": reasons,
        }

    def export(self, case_id) -> list[dict]:
        out = []
        for attempt in self.attempts:
            if attempt["case"] != case_id:
                continue
            statuses = {label: target_status(t, attempt) for label, t in self.targets.items()}
            main = statuses.get(TARGET_328)
            fused = (main or {}).get("fused", {})
            out.append({**attempt, "rrf": RRF_DESCRIPTION, "targets": statuses, "summary": {
                "target_chunk_328_present": None if main is None or fused.get("status") in (UNAVAILABLE, INCONCLUSIVE)
                else fused.get("status") == OBSERVED,
                "target_chunk_328_rank": fused.get("fused_rank") if fused.get("status") == OBSERVED else None,
                "observation": observation(main) if main else "no_target_configured"}})
        return out
