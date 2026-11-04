"""Offline retrieval experiments for Phase 3 (no network, no Gemini, no Supabase, no embedding, no write).

What it does, from files already on disk:
* ``lexical``: SIMULATES lexical strategies over the reconstructed corpus and reports DESCRIPTIVE numbers
  (candidate counts, target presence, overlap, hard-negative share). The simulation approximates
  PostgreSQL ``to_tsvector('simple')`` (lower-cased ``[^\\W_]+`` tokens); it is NOT PostgreSQL. Its only
  calibration is one live fact: the AND query returned 0 rows. Proxy ranks are idf sums, NOT ts_rank_cd.
* ``dense``: describes the REAL embedding inputs of the chunks in an observed dense list (lengths, shared
  prefix, query-token overlap) next to the REAL distances the live run recorded. It never computes a cosine
  or any embedding score.
* ``rrf``: replays the production ``fuse_candidates`` on the REAL dense list of a live attempt with
  SYNTHETIC lexical lists. Every output of this mode is labelled SYNTHETIC COUNTERFACTUAL.

None of these numbers are retrieval quality metrics: the labels are UNREVIEWED and are never used as gold.

Run (from ``backend``, ``.venv``)::

    python -m scripts.phase3_retrieval_experiments --corpus <legal-corpus dir> --manifest <manifest.json> \\
        --dense-attempt <attempt.json> --dataset <queries.jsonl> --out <result.json>
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

from app.services.legal_retrieval import POOL_SIZE, fuse_candidates

TOKEN = re.compile(r"[^\W_]+")
STOP_DF = 0.15          # a syllable present in more than 15% of chunks is treated as a stop syllable
PHRASE_DF = (2, 0.08)   # a query bigram is a "phrase" if it occurs in >= 2 chunks and <= 8% of chunks
PHRASE_COLLOCATION = 0.5  # ... and its syllables are adjacent in at least half of the chunks holding the rarer one
MAX_SUBQUERIES = 3


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text.lower())


class Corpus:
    """Token sets / sequences per chunk plus corpus statistics (all derived, nothing assumed)."""

    def __init__(self, chunks: list[dict]) -> None:
        self.chunks = chunks                                   # {chunk_id, document_id, article, text}
        self.seq = {c["chunk_id"]: tokens(c["text"]) for c in chunks}
        self.sets = {cid: set(seq) for cid, seq in self.seq.items()}
        self.n = len(chunks)
        self.df = Counter(t for s in self.sets.values() for t in s)
        self.bigram_df = Counter(b for seq in self.seq.values() for b in set(zip(seq, seq[1:], strict=False)))

    def idf(self, token: str) -> float:
        return math.log((self.n + 1) / (self.df.get(token, 0) + 1)) + 1

    def stop(self, token: str) -> bool:
        return self.df.get(token, 0) / self.n > STOP_DF


def unique(query: str) -> list[str]:
    return list(dict.fromkeys(tokens(query)))


def match_and(corpus: Corpus, terms: list[str]) -> set[str]:
    need = set(terms)
    return {cid for cid, s in corpus.sets.items() if need and need <= s}


def match_or(corpus: Corpus, terms: list[str]) -> set[str]:
    need = set(terms)
    return {cid for cid, s in corpus.sets.items() if need & s}


def phrases(corpus: Corpus, query: str) -> list[tuple[str, str]]:
    """Adjacent query syllable pairs that behave like multi-syllable terms in THIS corpus (data-driven)."""
    seq = tokens(query)
    low, high = PHRASE_DF
    out = []
    for pair in zip(seq, seq[1:], strict=False):
        d = corpus.bigram_df.get(pair, 0)
        rarer = min(corpus.df.get(pair[0], 0), corpus.df.get(pair[1], 0))
        if (pair not in out and low <= d <= high * corpus.n and not any(corpus.stop(t) for t in pair)
                and rarer and d / rarer >= PHRASE_COLLOCATION):
            out.append(pair)
    return sorted(out, key=lambda pair: (corpus.bigram_df[pair], pair))     # rarest (most specific) first


def match_phrase(corpus: Corpus, pair: tuple[str, str]) -> set[str]:
    return {cid for cid, seq in corpus.seq.items() if pair in set(zip(seq, seq[1:], strict=False))}


def proxy_rank(corpus: Corpus, ids: set[str], terms: list[str], limit: int = POOL_SIZE) -> list[str]:
    """PROXY ordering (idf sum of distinct matched terms, then chunk_id). Not ts_rank_cd."""
    scored = sorted(ids, key=lambda cid: (-sum(corpus.idf(t) for t in set(terms) & corpus.sets[cid]), cid))
    return scored[:limit]


def proxy_rank_phrases(corpus: Corpus, ids: set[str], pairs: list[tuple[str, str]], limit: int = POOL_SIZE) -> list[str]:
    """PROXY ordering for phrase strategies: number of distinct phrases matched, then idf sum, then chunk_id."""
    hits = {p: match_phrase(corpus, p) for p in pairs}
    key = lambda cid: (-sum(cid in h for h in hits.values()),  # noqa: E731
                       -sum(corpus.idf(t) for p in pairs if cid in hits[p] for t in p), cid)
    return sorted(ids, key=key)[:limit]


def strategies(corpus: Corpus, query: str) -> dict[str, dict]:
    """Each strategy -> {'ids': match set, 'ranked': proxy top-40, 'rpc_calls': n, 'description': str}."""
    terms = unique(query)
    content = [t for t in terms if not corpus.stop(t)]
    top4 = sorted(content, key=lambda t: (-corpus.idf(t), t))[:4]
    pairs = phrases(corpus, query)
    sub = pairs[:MAX_SUBQUERIES]
    phrase_or = set().union(*[match_phrase(corpus, p) for p in pairs]) if pairs else set()
    a = match_and(corpus, terms)
    combo = a | set().union(*[set(proxy_rank_phrases(corpus, match_phrase(corpus, p), [p])) for p in sub]) if sub else a
    return {
        "A_and_all (current)": {"ids": a, "ranked": proxy_rank(corpus, a, terms), "rpc_calls": 1,
                                "description": f"AND of all {len(terms)} distinct syllables"},
        "B_or_all": {"ids": match_or(corpus, terms), "ranked": proxy_rank(corpus, match_or(corpus, terms), terms),
                     "rpc_calls": 1, "description": "OR of all syllables (stop syllables included)"},
        "C1_and_content": {"ids": match_and(corpus, content), "ranked": proxy_rank(corpus, match_and(corpus, content), content),
                           "rpc_calls": 1, "description": f"AND of {len(content)} non-stop syllables (df <= {STOP_DF:.0%})"},
        "C2_and_top4_idf": {"ids": match_and(corpus, top4), "ranked": proxy_rank(corpus, match_and(corpus, top4), top4),
                            "rpc_calls": 1, "description": "AND of the 4 highest-idf syllables"},
        "D_phrase_or": {"ids": phrase_or, "ranked": proxy_rank_phrases(corpus, phrase_or, pairs),
                        "rpc_calls": 1, "description": f"OR of {len(pairs)} data-driven phrases (adjacent syllables)"},
        "E_original_plus_subqueries": {"ids": combo, "ranked": proxy_rank_phrases(corpus, combo, sub) if sub else [],
                                       "rpc_calls": 1 + len(sub), "description": f"A plus {len(sub)} single-phrase sub-queries"},
    }


def describe_strategy(corpus: Corpus, result: dict, targets: dict[str, str], negatives: set[str]) -> dict:
    ids, ranked = result["ids"], result["ranked"]
    docs = {next(c["document_id"] for c in corpus.chunks if c["chunk_id"] == cid) for cid in ranked} if ranked else set()
    return {
        "match_count": len(ids), "returned_if_limit_40": min(len(ids), POOL_SIZE), "rpc_calls": result["rpc_calls"],
        "description": result["description"],
        "targets_in_match_set": {label: cid in ids for label, cid in targets.items()},
        "targets_proxy_rank": {label: (ranked.index(cid) + 1 if cid in ranked else None) for label, cid in targets.items()},
        "hard_negative_share_in_top40": (len([c for c in ranked if c in negatives]) / len(ranked)) if ranked else None,
        "distinct_documents_in_top40": len(docs),
    }


def jaccard(a: set[str], b: set[str]) -> float | None:
    return len(a & b) / len(a | b) if a | b else None


# ---------------------------------------------------------------------------------------------------
def spearman(xs: list[float], ys: list[float]) -> float | None:
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out, i = [0.0] * len(values), 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return out

    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


GROUPS = {"dat_coc": {"đặt", "cọc"}, "boi_thuong": {"bồi", "thường", "thiệt", "hại"}, "thue_nha": {"thuê", "nhà"},
          "khau_tru": {"khấu", "trừ"}}


def dense_report(infos: dict[str, dict], attempt: dict, query: str, labels: dict[str, str]) -> dict:
    """infos[chunk_id] = {source_text, embedding_text, document_id, article}. Distances come from the live attempt."""
    qtokens = set(unique(query))
    rows = []
    for c in attempt["dense"]["candidates"]:
        info = infos.get(c["chunk_id"])
        if not info:
            continue
        body, emb = info["source_text"], info["embedding_text"]
        prefix = emb[: -len(body)] if emb.endswith(body) else None
        body_t, pre_t = Counter(tokens(body)), Counter(tokens(prefix or ""))
        rows.append({
            "dense_rank": c["rank"], "distance": c["score"], "label": labels.get(c["chunk_id"]),
            "embedding_text_bytes": len(emb.encode()), "est_tokens_bytes_div_4": (len(emb.encode()) + 3) // 4,
            "body_chars": len(body), "prefix_chars": None if prefix is None else len(prefix),
            "prefix_fraction": None if prefix is None else len(prefix) / len(emb),
            "query_tokens_in_body": len(qtokens & set(body_t)), "query_tokens_in_prefix": len(qtokens & set(pre_t)),
            "query_tokens_in_embedding_text": len(qtokens & (set(body_t) | set(pre_t))),
            "groups_in_body": {g: sorted(words & set(body_t)) for g, words in GROUPS.items()},
            "groups_in_prefix": {g: sorted(words & set(pre_t)) for g, words in GROUPS.items()},
        })
    dist = [r["distance"] for r in rows]
    out = {"rows": rows, "n": len(rows), "distance_min": min(dist), "distance_max": max(dist), "distance_spread": max(dist) - min(dist)}
    for key in ("query_tokens_in_body", "query_tokens_in_embedding_text", "embedding_text_bytes", "body_chars"):
        out[f"spearman_distance_vs_{key}"] = spearman(dist, [float(r[key]) for r in rows])
    return out


def common_prefix_chars(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


# ---------------------------------------------------------------------------------------------------
def make_row(item: dict) -> dict:
    """A repository-shaped row carrying only the identity fields fuse_candidates validates."""
    cid, doc, sha, scope = item["chunk_id"], item["document_id"], item["source_sha256"], item["scope_id"]
    return {"chunk_id": cid, "document_id": doc, "scope_id": scope, "payload": {
        "chunk": {"chunk_id": cid, "document_id": doc, "source_sha256": sha, "scope_id": scope,
                  "scope_category": item["scope_category"], "amendment_roles": list(item["amendment_roles"])},
        "request": {"activation_decision": {"chunk_id": cid, "document_id": doc, "source_sha256": sha,
                                            "scope_id": scope, "retrieval_candidate_eligible": True}}}}


def fuse(namespace_id: str, dense: list[dict], lexical: list[dict]) -> list:
    return fuse_candidates(namespace_id, {"dense": dense, "lexical": lexical, "exact": []})


def rank_of(fused: list, chunk_id: str) -> int | None:
    return next((i for i, c in enumerate(fused, 1) if c.chunk_id == chunk_id), None)


def single_lexical_rank_sweep(namespace_id: str, dense: list[dict], target: dict, fillers: list[dict]) -> list[dict]:
    """Lexical = ONLY the target at rank r (r-1 fillers before it). SYNTHETIC COUNTERFACTUAL."""
    out = []
    for r in (1, 2, 3, 5, 10, 20, 40):
        lexical = fillers[: r - 1] + [target]
        fused = fuse(namespace_id, dense, lexical)
        out.append({"lexical_rank_of_target": r, "target_fused_rank": rank_of(fused, target["chunk_id"]),
                    "in_top5": rank_of(fused, target["chunk_id"]) <= 5})
    return out


def target_position_sweep(namespace_id: str, dense: list[dict], lexical_rows: list[dict], target_id: str) -> dict:
    """Move the target through every position of a (synthetic) lexical list; the others keep their order.

    SYNTHETIC COUNTERFACTUAL: the real ts_rank_cd order of the lexical hits is unknown, so the best and the
    worst fused rank over all positions bound what the order could do.
    """
    others = [r for r in lexical_rows if r["chunk_id"] != target_id]
    target = next(r for r in lexical_rows if r["chunk_id"] == target_id)
    ranks = []
    for position in range(1, len(others) + 2):
        order = others[: position - 1] + [target] + others[position - 1:]
        ranks.append(rank_of(fuse(namespace_id, dense, order), target_id))
    return {"lexical_rows": len(lexical_rows), "fused_rank_by_target_position": ranks, "best": min(ranks), "worst": max(ranks),
            "rows_also_in_dense": sum(r["chunk_id"] in {d["chunk_id"] for d in dense} for r in others)}


def top_k_needed(dense_rank: int) -> int:
    """With a dense-only list, RRF preserves dense order, so the target needs K >= its dense rank."""
    return dense_rank


LIVE_QUERY = "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà"
SAVED_QUERIES = (
    "Điều kiện hoàn trả tiền đặt cọc khi chấm dứt hợp đồng thuê nhà theo pháp luật Việt Nam",
    "Nghĩa vụ hoàn trả tiền đặt cọc của bên cho thuê khi kết thúc hợp đồng thuê",
    "Thời hạn bên cho thuê phải hoàn trả tiền đặt cọc cho bên thuê sau khi kết thúc hợp đồng",
    "Quy định về việc khấu trừ tiền đặt cọc để bồi thường thiệt hại trong hợp đồng thuê nhà",
    "Quyền và nghĩa vụ của bên cho thuê khi khấu trừ tiền đặt cọc để bồi thường thiệt hại",
    "Nghĩa vụ hoàn trả tiền cọc và bồi thường thiệt hại của các bên khi kết thúc hợp đồng thuê nhà",
    "Quyền trừ tiền đặt cọc để bồi thường thiệt hại của bên cho thuê",
    "Nghĩa vụ hoàn trả tiền đặt cọc của bên cho thuê khi kết thúc hợp đồng",
)


def _label(item: dict) -> str:
    label = f"{item['document_id']} Đ{item['article_number']}"
    if item["clause_number"]:
        label += f" k{item['clause_number']}"
    return label + (item["point_label"] or "")


def run(args) -> dict:      # pragma: no cover - needs the old repo's corpus; the pieces above are unit-tested
    import hashlib
    from statistics import median

    from app.core.config import GeminiEmbeddingSettings
    from app.services.legal_ingestion import prepare_ingestion_plan
    from scripts.phase3_retrieval_diagnostics import resolve_targets

    data = json.loads(args.manifest.read_text(encoding="utf-8"))["manifest"]
    namespace_id, by_id = data["namespace_id"], {i["chunk_id"]: i for i in data["items"]}
    attempt = json.loads(args.dense_attempt.read_text(encoding="utf-8"))
    assert attempt["query_sha256"] == hashlib.sha256(LIVE_QUERY.encode()).hexdigest(), "attempt is not for LIVE_QUERY"
    plan = prepare_ingestion_plan(args.corpus, settings=GeminiEmbeddingSettings(),
                                  expected_host="fntbymywgrjrdghqmixp.supabase.co", sample_size=None)
    assert {i.chunk.chunk_id for i in plan.items} == set(by_id), "reconstructed plan differs from the manifest"
    infos = {i.chunk.chunk_id: {"source_text": i.chunk.source_text, "embedding_text": i.request.embedding_text}
             for i in plan.items}
    corpus = Corpus([{"chunk_id": c, "document_id": by_id[c]["document_id"], "article": by_id[c]["article_number"],
                      "text": infos[c]["source_text"]} for c in sorted(by_id)])
    targets = {k: v["chunk_id"] for k, v in resolve_targets(args.manifest, namespace_id).items()}
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    negatives: set[str] = set()   # EXCLUDED (INCONCLUSIVE): a global union of query-specific, UNREVIEWED negatives mislabels targets
    gold328 = {r["query_id"] for r in rows if any(g["chunk_id"] == targets["B328_dat_coc"] for g in r["gold"])}
    labels = {c: _label(by_id[c]) for c in by_id}
    show = {k: targets[k] for k in ("B328_dat_coc", "B329_ky_cuoc", "B330_ky_quy")}

    live = strategies(corpus, LIVE_QUERY)
    out: dict = {
        "disclaimer": "DESCRIPTIVE DIAGNOSTICS ON UNREVIEWED REFERENCES; NOT QUALITY METRICS; lexical = SIMULATION, "
                      "proxy ranks are not ts_rank_cd; counterfactuals are SYNTHETIC",
        "tokenization": "lower-case [^\\W_]+ (approximation of PostgreSQL 'simple')", "corpus_chunks": corpus.n,
        "stop_syllables_df_gt_15pct": sorted(t for t in corpus.df if corpus.stop(t))[:60]}
    out["lexical_live_query"] = {
        "query_tokens": unique(LIVE_QUERY),
        "calibration": {"simulated_A_match_count": len(live["A_and_all (current)"]["ids"]),
                        "live_lexical_returned_count": attempt["lexical"]["returned_count"]},
        "per_term_chunk_df": {t: corpus.df.get(t, 0) for t in unique(LIVE_QUERY)},
        "phrases": [" ".join(p) for p in phrases(corpus, LIVE_QUERY)],
        "strategies": {k: describe_strategy(corpus, v, show, negatives) for k, v in live.items()},
        "overlap_jaccard_top40": {f"{a} vs {b}": jaccard(set(live[a]["ranked"]), set(live[b]["ranked"]))
                                  for a in live for b in live if a < b},
    }
    texts = list(dict.fromkeys([LIVE_QUERY, *SAVED_QUERIES,
                                *[v for r in rows for v in (r["variants"]["short"], r["variants"]["natural"])]]))
    per: dict[str, list] = {name: [] for name in live}
    for text in texts:
        for name, res in strategies(corpus, text).items():
            per[name].append((len(res["ids"]), targets["B328_dat_coc"] in res["ids"], text))
    gold_queries = {r["variants"][v] for r in rows if r["query_id"] in gold328 for v in ("short", "natural")}
    out["lexical_all_queries"] = {
        "queries": len(texts), "queries_with_unreviewed_gold_328": len(gold_queries), "by_strategy": {
            name: {"median_match_count": median(m for m, _, _ in vals),
                   "share_of_queries_with_0_matches": sum(m == 0 for m, _, _ in vals) / len(vals),
                   "share_with_328_in_match_set": sum(t for _, t, _ in vals) / len(vals),
                   "share_with_328_in_match_set_when_unreviewed_gold_has_328": (
                       sum(t for _, t, q in vals if q in gold_queries) / max(1, sum(1 for _, _, q in vals if q in gold_queries)))}
            for name, vals in per.items()}}
    dense_ids = [c["chunk_id"] for c in attempt["dense"]["candidates"]]
    d = dense_report(infos, attempt, LIVE_QUERY, labels)
    e = {k: infos[v]["embedding_text"] for k, v in show.items()}
    d["common_prefix_chars"] = {"328 vs 329": common_prefix_chars(e["B328_dat_coc"], e["B329_ky_cuoc"]),
                                "328 vs 330": common_prefix_chars(e["B328_dat_coc"], e["B330_ky_quy"])}
    d["embedding_text_chars"] = {k: len(v) for k, v in e.items()}
    out["dense"] = d
    dense_rows = [make_row(by_id[c]) for c in dense_ids]
    fillers = [make_row(by_id[c]) for c in sorted(by_id) if c not in set(dense_ids)][:40]
    base = fuse(namespace_id, dense_rows, [])
    out["rrf_counterfactual"] = {
        "label": "SYNTHETIC COUNTERFACTUAL: dense list is REAL (live run), lexical lists are synthetic/simulated",
        "baseline_dense_only": {
            "fused_equals_dense_order": [c.chunk_id for c in base] == dense_ids,
            "ranks": {k: rank_of(base, v) for k, v in show.items()}, "top5": [labels[c.chunk_id] for c in base[:5]],
            "top_k_needed_for_328": top_k_needed(rank_of(base, show["B328_dat_coc"]))},
        "single_lexical_hit_rank_sweep": single_lexical_rank_sweep(
            namespace_id, dense_rows, make_row(by_id[show["B328_dat_coc"]]), fillers),
        "simulated_lexical_lists": {}}
    for name in ("D_phrase_or", "E_original_plus_subqueries", "C2_and_top4_idf", "B_or_all"):
        lexical = [make_row(by_id[c]) for c in live[name]["ranked"]]
        fused = fuse(namespace_id, dense_rows, lexical)
        top5 = [c.chunk_id for c in fused[:5]]
        r328 = rank_of(fused, show["B328_dat_coc"])
        out["rrf_counterfactual"]["simulated_lexical_lists"][name] = {
            "lexical_rows": len(lexical), "ranks": {k: rank_of(fused, v) for k, v in show.items()},
            "328_in_top5": r328 is not None and r328 <= 5, "top5": [labels[c] for c in top5],
            "hard_negatives_in_top5": sum(c in negatives for c in top5),
            "pushed_out_of_top5": [labels[c.chunk_id] for c in base[:5] if c.chunk_id not in top5],
            "entered_top5": [labels[c] for c in top5 if c not in [b.chunk_id for b in base[:5]]]}
    keyword = [("đặt", "cọc")]
    kw_ids = proxy_rank_phrases(corpus, match_phrase(corpus, keyword[0]), keyword)
    kw_rows = [make_row(by_id[c]) for c in kw_ids]
    kw_fused = fuse(namespace_id, dense_rows, kw_rows)
    kw_top5 = [c.chunk_id for c in kw_fused[:5]]
    out["rrf_counterfactual"]["keyword_dat_coc_only"] = {
        "description": "lexical sub-query = the phrase 'đặt cọc' only (simulated match set, proxy order)",
        "lexical_rows": len(kw_rows), "ranks": {k: rank_of(kw_fused, v) for k, v in show.items()},
        "top5": [labels[c] for c in kw_top5], "hard_negatives_in_top5": sum(c in negatives for c in kw_top5),
        "pushed_out_of_top5": [labels[c.chunk_id] for c in base[:5] if c.chunk_id not in kw_top5],
        "match_set_labels": [labels[c] for c in kw_ids],
        "target_position_sweep": target_position_sweep(namespace_id, dense_rows, kw_rows, show["B328_dat_coc"])}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main() -> None:       # pragma: no cover
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("corpus", "manifest", "dense_attempt", "dataset", "out"):
        parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
