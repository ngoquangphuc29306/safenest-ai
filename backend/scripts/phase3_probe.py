"""Phase 3 fixed-query retrieval probe: dense + lexical on FIXED queries, no Gemini query generation.

Why: the live reviews depend on a query Gemini writes anew each time. This probe fixes the query so that
retrieval layers can be compared on identical input.

What it does (and nothing else):
* one embedding per semantic query (``embed_query`` = 1 ``count_tokens`` + 1 ``embed_content``);
* one dense ``search`` per semantic query with that vector (same request as ``HybridRetrievalService``);
* one ``lexical_search`` per distinct lexical string, through the repository's own read-only RPC;
* fusion of the REAL rows with the production ``fuse_candidates`` (re-used, never re-implemented).
No ``load_evidence``, no Gemini query/reasoning call, no write, no retry, no limit increase.

Default run is OFFLINE (prints the plan and exact budget). The live run needs
``--execute-probe-authorized`` and ``--out-dir`` outside the repository, and a separate approval per plan.
Results hold ids, ranks, raw scores and timings only: no vector, key, passage text or query text
(queries live in this file; results refer to them by id).

Evaluation stance: target presence/rank is a DIAGNOSTIC, not relevance and not legal applicability.
Recall/MRR/nDCG and any hard-negative count are NOT computed: no dataset label is read here.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from app.core.config import GeminiEmbeddingSettings
from app.repositories.legal_vectors import LegalVectorStoreError, SupabaseLegalVectorRepository
from app.schemas.legal_ingestion import VectorSearchRequest
from app.services.legal_retrieval import POOL_SIZE
from scripts import phase3_live as live
from scripts import phase3_retrieval_experiments as ex
from scripts.phase3_retrieval_diagnostics import (
    MAX_EXPANDED_PER_QUERY,
    resolve_targets,
    summarize_branch,
)
from scripts.phase3_retrieval_experiments import fuse, jaccard, make_row, rank_of

SEMANTIC = {
    "S1": "đặt cọc",
    "S2": "hoàn trả tiền đặt cọc khi kết thúc hợp đồng thuê nhà",
    "S3": "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà",
}
# Lexical strings. "original" = a semantic query used as-is (baseline AND); "short" = the shortest keyword;
# "phrase" = a multi-syllable phrase copied VERBATIM from a semantic query (so no legal basis is invented).
LEXICAL = {
    "LX_short": ("short", "đặt cọc"),
    "LX_orig_S2": ("original_and", SEMANTIC["S2"]),
    "LX_orig_S3": ("original_and", SEMANTIC["S3"]),
    "LX_ph_tien_dat_coc": ("phrase", "tiền đặt cọc"),
    "LX_ph_ket_thuc_hop_dong": ("phrase", "kết thúc hợp đồng"),
    "LX_ph_boi_thuong_thiet_hai": ("phrase", "bồi thường thiệt hại"),
    "LX_ph_khau_tru": ("phrase", "khấu trừ"),
}
# Plan A is the core probe; plan B adds lexical phrases only (0 embeddings) and re-uses plan A's saved
# dense identities, so it needs its own approval. A plan never grows to fit a result.
PLANS = {
    "A": {"semantic": ["S1", "S2", "S3"], "lexical": ["LX_short", "LX_orig_S2", "LX_orig_S3"]},
    "B": {"semantic": [], "lexical": ["LX_ph_tien_dat_coc", "LX_ph_ket_thuc_hop_dong",
                                       "LX_ph_boi_thuong_thiet_hai", "LX_ph_khau_tru"]},
}
STOP_CONDITIONS = [
    "any exception from the embedding provider or the repository (no retry, no second attempt)",
    "HTTP 401/403/429 or a rate-limited category (the ledger halts the run)",
    "embedding request cap, token cap, cost cap or database call cap reached",
    "an unknown or unpriced operation/model",
    "a response of unexpected shape from a branch (recorded; the run continues only offline fusion)",
]
NOT_COMPUTED = "NOT_COMPUTED: labels are UNREVIEWED and are never read as gold by this probe"
HARD_NEGATIVE_EXCLUDED = (
    "EXCLUDED (INCONCLUSIVE): hard negatives are query-specific and UNREVIEWED; a chunk can be a negative for one "
    "query and the diagnostic target for another, so an aggregated hard-negative count is not computed")
GUARD = ("target presence/rank is a diagnostic only: it is not relevance and not legal applicability; "
         "a higher rank of Article 328 is not an improvement without reviewed labels")
SHOW = ("B328_dat_coc", "B329_ky_cuoc", "B330_ky_quy")


def pairing(semantic_id: str) -> list[str]:
    """Lexical variants meaningful for one semantic query: the shortest keyword, its own text, and only
    phrases that occur verbatim in it."""
    text = SEMANTIC[semantic_id].lower()
    out = ["LX_short"]
    own = f"LX_orig_{semantic_id}"
    out += [own] if own in LEXICAL else []
    return out + [i for i, (kind, phrase) in LEXICAL.items() if kind == "phrase" and phrase in text]


def budget(plan_id: str) -> dict:
    plan = PLANS[plan_id]
    semantic, lexical = len(dict.fromkeys(plan["semantic"])), len(dict.fromkeys(plan["lexical"]))   # a repeat is not a new call
    per_request = live._cost(live.FORECAST["embedding"][0], 0, "embedding", live.DEFAULT_MODELS)
    return {"plan": plan_id, "semantic_embeddings": semantic, "embedding_model_requests": 2 * semantic,
            "dense_rpc": semantic, "lexical_rpc": lexical, "db_calls_total": semantic + lexical,
            "load_evidence_calls": 0, "gemini_generative_requests": 0, "writes": 0, "retries": 0,
            "embedding_cost_usd_worst_case_forecast": round(2 * semantic * per_request, 6),
            "pricing_status": live.PRICING_STATUS}


class Budget:
    """Refuses a call that would exceed the plan, before it is made."""

    def __init__(self, numbers: dict) -> None:
        self.cap = {"embed": numbers["semantic_embeddings"], "dense": numbers["dense_rpc"], "lexical": numbers["lexical_rpc"]}
        self.used = dict.fromkeys(self.cap, 0)

    def spend(self, kind: str) -> None:
        if self.used[kind] + 1 > self.cap[kind]:
            raise live.LiveStop(f"probe_cap_{kind}")
        self.used[kind] += 1


@dataclass
class Deps:
    embed: Callable[[str], list]
    search: Callable[[object], list]
    lexical: Callable[[str], list]


def _label(item: dict) -> str:
    label = f"{item['document_id']} Đ{item['article_number']}"
    if item["clause_number"]:
        label += f" k{item['clause_number']}"
    return label + (item["point_label"] or "")


def _stop(exc: Exception, stage: str) -> dict:
    safe = isinstance(exc, (LegalVectorStoreError, live.LiveStop))       # their messages are codes, never content
    return {"stage": stage, "exception_type": type(exc).__name__, "code": str(exc) if safe else getattr(exc, "category", None)}


def evaluate(namespace_id: str, dense: list[dict], lexical: list[dict], base_top5: list[str], targets: dict,
             labels: dict) -> dict:
    fused = fuse(namespace_id, dense, lexical)                            # production fuse_candidates
    top5 = [c.chunk_id for c in fused[:MAX_EXPANDED_PER_QUERY]]
    by = {c.chunk_id: c for c in fused}
    return {
        "fused_count": len(fused), "top_k": MAX_EXPANDED_PER_QUERY,
        "targets": {k: {"dense_rank": (by[v].branch_ranks.get("dense") if v in by else None),
                        "lexical_rank": (by[v].branch_ranks.get("lexical") if v in by else None),
                        "fused_rank": rank_of(fused, v)} for k, v in targets.items() if k in SHOW},
        "top5": [{"chunk_id": c, "label": labels.get(c), "dense_rank": by[c].branch_ranks.get("dense"),
                  "lexical_rank": by[c].branch_ranks.get("lexical"),
                  "diagnostic_target": next((k for k, v in targets.items() if v == c), None),
                  "in_dense_only_top5": c in base_top5} for c in top5],
        "top5_jaccard_with_dense_only": jaccard(set(top5), set(base_top5)),
        "entered_top5": [labels.get(c) for c in top5 if c not in base_top5],
        "displaced_from_dense_only_top5": [labels.get(c) for c in base_top5 if c not in top5],
    }


def build_configs(namespace_id: str, dense_rows: dict, lexical_rows: dict, targets: dict, labels: dict) -> dict:
    """Every (semantic x lexical) configuration, fused offline by the production fusion from given rows."""
    configs: dict = {}
    for semantic_id, rows in dense_rows.items():
        try:
            baseline = evaluate(namespace_id, rows, [], [], targets, labels)
            base_top5 = [e["chunk_id"] for e in baseline["top5"]]
            configs[f"{semantic_id}+dense_only"] = evaluate(namespace_id, rows, [], base_top5, targets, labels)
            for lexical_id in pairing(semantic_id):
                if lexical_id in lexical_rows:
                    configs[f"{semantic_id}+{lexical_id}"] = evaluate(
                        namespace_id, rows, lexical_rows[lexical_id], base_top5, targets, labels)
        except ValueError:
            configs[f"{semantic_id}"] = {"error": "fusion_rejected_a_row"}
    return configs


def rows_from_saved(branch: dict, items_by_id: dict) -> list[dict]:
    """Rows rebuilt from saved identities in saved rank order (all fusion needs); nothing is invented."""
    return [ex.make_row(items_by_id[c["chunk_id"]]) for c in branch["candidates"]]


def replay(saved: dict, items_by_id: dict, targets: dict) -> dict:
    """Re-fuse a saved probe result with the production fusion. No network, no new data."""
    labels = {c: _label(i) for c, i in items_by_id.items()}
    dense = {sid: rows_from_saved(b, items_by_id) for sid, b in saved["dense"].items() if b.get("status") == "OBSERVED"}
    lexical = {lid: rows_from_saved(b, items_by_id) for lid, b in saved["lexical"].items() if b.get("status") == "OBSERVED"}
    return build_configs(saved["namespace_id"], dense, lexical, targets, labels)


def run_plan(plan_id: str, namespace, items_by_id: dict, targets: dict, deps: Deps, *,
             dense_from: dict[str, list[str]] | None = None) -> dict:
    plan, numbers = PLANS[plan_id], budget(plan_id)
    spend, labels = Budget(numbers), {c: _label(i) for c, i in items_by_id.items()}
    result: dict = {"plan": plan_id, "namespace_id": namespace.namespace_id, "status": "COMPLETE", "stop": None,
                    "budget": numbers, "calls": [], "lexical": {}, "dense": {}, "configs": {},
                    "metrics": NOT_COMPUTED, "interpretation_guard": GUARD,
                    "hard_negative_metrics": HARD_NEGATIVE_EXCLUDED}
    lexical_rows: dict[str, list] = {}
    dense_rows: dict[str, list] = {}

    def timed(kind: str, ident: str, call):
        started = time.perf_counter()
        try:
            return call()
        finally:
            result["calls"].append({"kind": kind, "id": ident, "elapsed_ms": round((time.perf_counter() - started) * 1000)})

    stage = "start"
    try:
        for lexical_id in dict.fromkeys(plan["lexical"]):
            stage = lexical_id
            spend.spend("lexical")
            rows = timed("lexical_rpc", lexical_id, lambda t=LEXICAL[lexical_id][1]: deps.lexical(t))
            lexical_rows[lexical_id] = rows
            result["lexical"][lexical_id] = {"kind": LEXICAL[lexical_id][0], **summarize_branch("lexical_search", rows)}
        for semantic_id in dict.fromkeys(plan["semantic"]):                # at most one embedding per query
            stage = semantic_id
            spend.spend("embed")
            vector = timed("embedding", semantic_id, lambda t=SEMANTIC[semantic_id]: deps.embed(t))
            spend.spend("dense")
            request = VectorSearchRequest(namespace=namespace, vector=vector, limit=POOL_SIZE, approximate=False)
            rows = timed("dense_rpc", semantic_id, lambda r=request: deps.search(r))
            del vector, request                                            # the vector is never kept
            dense_rows[semantic_id] = rows
            result["dense"][semantic_id] = summarize_branch("search", rows)
    except Exception as exc:                  # no retry: partial results are kept, the run stops here
        result["status"], result["stop"] = "STOPPED", _stop(exc, stage)
    for semantic_id, ids in (dense_from or {}).items():                    # saved identities, same order
        dense_rows.setdefault(semantic_id, [make_row(items_by_id[c]) for c in ids])
    result["configs"] = build_configs(namespace.namespace_id, dense_rows, lexical_rows, targets, labels)
    result["spent"] = dict(spend.used)
    return result


def _items(manifest_path: Path) -> dict:
    return {i["chunk_id"]: i for i in json.loads(manifest_path.read_text(encoding="utf-8"))["manifest"]["items"]}


def _dense_from(path: Path, namespace_id: str) -> dict[str, list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("namespace_id") != namespace_id:
        raise ValueError("dense_from_namespace_mismatch")
    out = {sid: [c["chunk_id"] for c in d["candidates"]] for sid, d in data["dense"].items() if d.get("status") == "OBSERVED"}
    if not out:
        raise ValueError("dense_from_empty")
    return out


def offline_plan(plan_id: str, manifest_path: Path) -> dict:
    namespace = live.verify_namespace(manifest_path)
    resolve_targets(manifest_path, namespace.namespace_id)                # every target must resolve uniquely
    plan = PLANS[plan_id]
    return {"mode": "OFFLINE_PLAN_ONLY", "namespace_id": namespace.namespace_id, "host": live.EXPECTED_HOST,
            "budget": budget(plan_id), "semantic_queries": {s: SEMANTIC[s] for s in plan["semantic"]},
            "lexical_variants": {i: {"kind": LEXICAL[i][0], "text": LEXICAL[i][1]} for i in plan["lexical"]},
            "pairing": {s: pairing(s) for s in SEMANTIC}, "needs_dense_from": not plan["semantic"],
            "stop_conditions": STOP_CONDITIONS, "metrics": NOT_COMPUTED,
            "indicative_wall_time_seconds": "~5 s per semantic query + ~0.3 s per lexical RPC (one earlier live run)"}


def execute(plan_id: str, manifest_path: Path, out_dir: Path, dense_from_path: Path | None = None) -> dict:
    if not live._outside_repo(out_dir):
        raise ValueError("out_dir_must_be_outside_repository")
    plan = PLANS[plan_id]
    namespace = live.verify_namespace(manifest_path)
    items = _items(manifest_path)
    targets = {k: v["chunk_id"] for k, v in resolve_targets(manifest_path, namespace.namespace_id).items()}
    dense_from = None
    if not plan["semantic"]:
        if dense_from_path is None:
            raise ValueError("plan_requires_dense_from")
        dense_from = _dense_from(dense_from_path, namespace.namespace_id)
    models, embedding_settings = dict(live.DEFAULT_MODELS), None
    if plan["semantic"]:
        embedding_settings = replace(GeminiEmbeddingSettings.from_env(), max_attempts=1)
        live.verify_embedding_settings(namespace, embedding_settings)
        embedding_settings.require_live_configuration()
        models["embedding"] = embedding_settings.model
    if models["embedding"] not in live.PRICES:
        raise ValueError("model_not_priced")
    numbers = budget(plan_id)
    forecast = live.FORECAST["embedding"][0] * numbers["embedding_model_requests"]
    caps = live.Caps(numbers["embedding_model_requests"], forecast, 0,
                     round(numbers["embedding_cost_usd_worst_case_forecast"] * 1.25 + 0.005, 6))
    from app.core.config import get_supabase_settings
    settings = get_supabase_settings()
    if not settings.service_role_key or urlparse(settings.url).hostname != live.EXPECTED_HOST:
        raise ValueError("supabase_project_configuration_mismatch")
    run_dir = out_dir / f"phase3_probe_{plan_id}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{uuid4().hex[:8]}"
    run_dir.mkdir(parents=True, exist_ok=False)
    ledger = live.Ledger(caps, path=run_dir / "ledger.jsonl", models=models)
    timings: list[dict] = []
    try:
        repository = live.ReadOnlyRepository(
            SupabaseLegalVectorRepository(live.make_supabase_client(settings.url, settings.service_role_key), max_attempts=1),
            max_calls=numbers["db_calls_total"], on_exceeded=lambda: ledger.halt("budget", "database_call_cap"),
            on_timing=lambda method, ms, outcome: timings.append({"method": method, "elapsed_ms": ms, "outcome": outcome}))
        provider = (live.GeminiEmbeddingProvider(embedding_settings, runtime=live.build_runtime(ledger), on_request=ledger.reserve)
                    if plan["semantic"] else None)
        deps = Deps(embed=provider.embed_query if provider else (lambda _t: (_ for _ in ()).throw(live.LiveStop("no_embedding"))),
                    search=lambda request: repository.search(request),     # a fresh attribute access per call keeps the cap and count exact
                    lexical=lambda text: repository.lexical_search(namespace, text, POOL_SIZE))
        result = run_plan(plan_id, namespace, items, targets, deps, dense_from=dense_from)
        result.update(ledger=ledger.summary(), db_calls=dict(repository.calls), db_timings=timings)
    finally:
        ledger.close()
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"artifact_directory": str(run_dir), "status": result["status"], "stop": result["stop"],
            "spent": result["spent"], "db_calls": result["db_calls"], "ledger": result["ledger"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", choices=sorted(PLANS), required=True)
    parser.add_argument("--manifest", type=Path, required=True, help="owner-approved full-run-manifest.json (read-only)")
    parser.add_argument("--dense-from", type=Path, help="plan B: result.json of an approved plan A run")
    parser.add_argument("--out-dir", type=Path, help="private directory OUTSIDE the repository (live only)")
    parser.add_argument("--execute-probe-authorized", action="store_true")
    args = parser.parse_args()
    try:
        if args.execute_probe_authorized:
            if args.out_dir is None:
                raise ValueError("out_dir_required_for_live")
            out = execute(args.plan, args.manifest, args.out_dir, args.dense_from)
        else:
            out = offline_plan(args.plan, args.manifest)
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        out = {"status": "BLOCKED", "reason": str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__}
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
