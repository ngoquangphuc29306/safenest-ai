"""Exact vs HNSW benchmark for Legal RAG dense search (Phase III-H4.1 PREPARATION).

Nothing here runs automatically and nothing here was run against a database. It needs an owner-approved TEST database
that already holds the approved namespace, a file of real query embeddings, and the optional ``psycopg`` driver
(``pip install "psycopg[binary]"``, deliberately NOT a project dependency).

Safety: the DSN comes only from ``LEGAL_RAG_BENCHMARK_DSN`` (never an argument, never printed); the session is
READ ONLY; the database name must equal ``--confirm-database``; a non-local host additionally needs
``--confirm-host-label`` equal to the first DNS label of the host. Reads only: the production RPC is called as it is.

Methodology: for every query the SAME vector, namespace, Top-K and filters go to (A) the exact path
``legal_rag_search(..., approximate=false)`` and (B) the HNSW path ``approximate=true`` at each ``ef_search``. Each
(query, variant) pair gets ``warmup`` discarded runs and ``repeats`` timed runs; p50/p95 are over the timed runs of all
queries. Recall@K compares each variant's ids with the exact ids. The report never contains vectors, query text or chunk
text (ids and counts only) and refuses to draw a conclusion from a corpus or query set that is too small.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

DIMENSIONS = 768
MAX_TOP_K = 100          # legal_rag_search accepts 1..100; production uses 40
MIN_REPEATS = 5
MIN_QUERIES = 30         # provisional: below this no latency/recall conclusion is drawn
MIN_NAMESPACE_ROWS = 1000  # provisional: below this an exact scan is trivially cheap and HNSW cannot be judged
HNSW_INDEX = "legal_rag_embeddings_cosine_hnsw"
ITERATIVE_MODES = ("off", "strict_order", "relaxed_order")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

EXACT_SQL = (  # plan-only twin of the exact branch of legal_rag_search (MATERIALIZED namespace/eligibility filter)
    "WITH candidates AS MATERIALIZED (SELECT c.chunk_id, e.embedding FROM public.legal_rag_embeddings e "
    "JOIN public.legal_rag_chunks c USING(namespace_id, chunk_id) WHERE e.namespace_id=%(ns)s "
    "AND c.retrieval_candidate_eligible) SELECT chunk_id FROM candidates "
    "ORDER BY embedding OPERATOR(extensions.<=>) %(q)s::extensions.vector(768), chunk_id LIMIT %(k)s")
HNSW_SQL = (  # plan/recall twin of the approximate branch (the RPC pins iterative_scan=strict_order itself)
    "SELECT c.chunk_id FROM public.legal_rag_embeddings e JOIN public.legal_rag_chunks c USING(namespace_id, chunk_id) "
    "WHERE e.namespace_id=%(ns)s AND c.retrieval_candidate_eligible "
    "ORDER BY e.embedding OPERATOR(extensions.<=>) %(q)s::extensions.vector(768) LIMIT %(k)s")


class BenchmarkError(ValueError):
    pass


@dataclass(frozen=True)
class Variant:
    name: str
    approximate: bool
    ef_search: int | None = None
    iterative_scan: str | None = None  # only for the direct-SQL plan/recall variants


@dataclass(frozen=True)
class Config:
    namespace_id: str
    top_k: int = 40
    warmup: int = 2
    repeats: int = 7
    ef_search: tuple[int, ...] = (40, 100, 200)
    iterative: tuple[str, ...] = ITERATIVE_MODES

    def __post_init__(self):
        if not _HEX64.fullmatch(self.namespace_id):
            raise BenchmarkError("namespace id must be 64 lowercase hex characters")
        if type(self.top_k) is not int or not 1 <= self.top_k <= MAX_TOP_K:
            raise BenchmarkError(f"top_k must be an integer in 1..{MAX_TOP_K}")
        if type(self.warmup) is not int or self.warmup < 1:
            raise BenchmarkError("at least one warm-up run is required")
        if type(self.repeats) is not int or self.repeats < MIN_REPEATS:
            raise BenchmarkError(f"at least {MIN_REPEATS} timed repeats are required")
        if not self.ef_search or any(type(n) is not int or not 1 <= n <= 1000 for n in self.ef_search):
            raise BenchmarkError("ef_search values must be integers in 1..1000")
        if not self.iterative or any(m not in ITERATIVE_MODES for m in self.iterative):
            raise BenchmarkError(f"iterative_scan modes must be among {ITERATIVE_MODES}")

    def variants(self) -> list[Variant]:
        return [Variant("exact", False)] + [Variant(f"hnsw_ef{n}", True, ef_search=n) for n in self.ef_search]


@dataclass(frozen=True)
class Query:
    query_id: str
    vector: tuple[float, ...]
    expected_ids: tuple[str, ...] = ()  # optional gold evidence, used to measure what HNSW could lose


def load_queries(path: Path) -> list[Query]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        raise BenchmarkError("query file is unreadable") from None
    if not isinstance(raw, list) or not raw:
        raise BenchmarkError("query file must be a non-empty JSON list")
    queries, seen = [], set()
    for item in raw:
        qid, vector = (item.get("id"), item.get("vector")) if isinstance(item, dict) else (None, None)
        if not isinstance(qid, str) or not qid or qid in seen:
            raise BenchmarkError("every query needs a unique string id")
        if (not isinstance(vector, list) or len(vector) != DIMENSIONS
                or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in vector)
                or not any(vector)):
            raise BenchmarkError(f"query {qid!r} needs a finite, non-zero {DIMENSIONS}-dimensional vector")
        gold = item.get("expected_ids", [])
        if not isinstance(gold, list) or any(not isinstance(g, str) for g in gold):
            raise BenchmarkError(f"query {qid!r} has invalid expected_ids")
        seen.add(qid)
        queries.append(Query(qid, tuple(float(x) for x in vector), tuple(gold)))
    return queries


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; deterministic and dependency-free."""
    if not values:
        raise BenchmarkError("no measurements")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def recall_at_k(exact_ids: list[str], other_ids: list[str], k: int) -> float | None:
    """Share of the exact top-k that the other variant also returned (None when the exact side is empty)."""
    truth = exact_ids[:k]
    return None if not truth else len(set(truth) & set(other_ids[:k])) / len(truth)


def uses_hnsw_index(plan_text: str) -> bool:
    return HNSW_INDEX in plan_text


def run_benchmark(db, config: Config, queries: list[Query], *, clock: Callable[[], float] = time.perf_counter) -> dict:
    """``db`` provides ``server_info()``, ``corpus_stats(ns)``, ``search(variant, vector, k)`` and ``explain(...)``."""
    stats = db.corpus_stats(config.namespace_id)
    per_variant: dict[str, dict] = {}
    exact_ids: dict[str, list[str]] = {}
    for variant in config.variants():
        latencies, recalls, counts, gold_lost, gold_total, missed = [], [], [], 0, 0, 0
        for query in queries:
            ids = None
            for run in range(config.warmup + config.repeats):
                started = clock()
                got = db.search(variant, query.vector, config.top_k)
                elapsed_ms = (clock() - started) * 1000
                if run >= config.warmup:
                    latencies.append(elapsed_ms)
                ids = got if ids is None else ids
            if not variant.approximate:
                exact_ids[query.query_id] = ids
            else:
                recall = recall_at_k(exact_ids[query.query_id], ids, config.top_k)
                if recall is not None:
                    recalls.append(recall)
                    missed += len(set(exact_ids[query.query_id][:config.top_k]) - set(ids[:config.top_k]))
                gold_total += len(query.expected_ids)
                gold_lost += sum(1 for g in query.expected_ids if g in exact_ids[query.query_id] and g not in ids)
            counts.append(len(ids))
        per_variant[variant.name] = {
            "p50_ms": round(percentile(latencies, 50), 3), "p95_ms": round(percentile(latencies, 95), 3),
            "samples": len(latencies), "mean_results": round(statistics.fmean(counts), 2),
            "min_results": min(counts),
            **({"mean_recall_at_k": round(statistics.fmean(recalls), 4), "min_recall_at_k": round(min(recalls), 4),
                "exact_ids_missed": missed, "gold_evidence_lost": gold_lost, "gold_evidence_total": gold_total}
               if variant.approximate else {}),
        }
    probe = queries[0]
    plans = {"exact_materialized": uses_hnsw_index(db.explain("exact", probe.vector, config.top_k, None, None))}
    for mode in config.iterative:
        for ef in config.ef_search:
            plans[f"hnsw_direct_iter_{mode}_ef{ef}"] = {
                "uses_hnsw_index": uses_hnsw_index(db.explain("hnsw", probe.vector, config.top_k, ef, mode)),
                "returned_ids": len(db.direct_ids(probe.vector, config.top_k, ef, mode)),
            }
    return {"conclusion": conclude(stats, len(queries), per_variant), "corpus": stats, "server": db.server_info(),
            "config": {"top_k": config.top_k, "warmup": config.warmup, "repeats": config.repeats,
                       "queries": len(queries), "ef_search": list(config.ef_search)},
            "variants": per_variant, "plans": plans}


def conclude(stats: dict, query_count: int, variants: dict) -> str:
    if stats.get("rows_in_namespace", 0) < MIN_NAMESPACE_ROWS:
        return (f"INCONCLUSIVE: the namespace holds fewer than {MIN_NAMESPACE_ROWS} rows, so an exact scan is cheap and "
                "HNSW cannot be judged; run on the real corpus.")
    if query_count < MIN_QUERIES:
        return f"INCONCLUSIVE: fewer than {MIN_QUERIES} queries; latency and recall are not representative."
    best = max((v for n, v in variants.items() if n != "exact"), key=lambda v: v["mean_recall_at_k"], default=None)
    if best is None:
        return "INCONCLUSIVE: no HNSW variant was measured."
    if best["gold_evidence_lost"] or best["min_recall_at_k"] < 1.0:
        return ("DO NOT ADOPT HNSW as-is: at least one query lost exact top-K evidence in every measured setting; "
                "review the per-query misses before any change. Latency numbers alone do not justify it.")
    return "HNSW matched the exact top-K on every query in this run; adoption is still an owner decision."


class PsycopgDb:
    """Live adapter. Reads only; never prints the DSN."""

    def __init__(self, dsn: str, namespace_payload: dict, namespace_id: str, confirm_database: str,
                 confirm_host_label: str | None):
        try:
            import psycopg
        except ImportError:
            raise BenchmarkError('psycopg is not installed: pip install "psycopg[binary]"') from None
        host = urlsplit(dsn).hostname or ""
        if host not in {"localhost", "127.0.0.1", "::1"} and (host.split(".")[0] != confirm_host_label):
            raise BenchmarkError("a non-local host needs --confirm-host-label equal to its first DNS label")
        # Client-side binding: EXPLAIN cannot take server-side bind parameters.
        self.conn = psycopg.connect(dsn, autocommit=False, application_name="legal-rag-ann-benchmark",
                                    cursor_factory=psycopg.ClientCursor)
        self.conn.read_only = True
        with self.conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            if cur.fetchone()[0] != confirm_database:
                self.conn.close()
                raise BenchmarkError("--confirm-database does not match the connected database")
            cur.execute("SET statement_timeout = '60s'")
        self.conn.commit()  # keep the session-level setting; later SET LOCAL calls are rolled back per measurement
        self.namespace_id, self.payload = namespace_id, json.dumps(namespace_payload)

    def _run(self, sql, params, setup=()):
        with self.conn.cursor() as cur:
            for statement in setup:
                cur.execute(statement)
            cur.execute(sql, params)
            rows = cur.fetchall() if cur.description else []
        self.conn.rollback()  # SET LOCAL never outlives the measurement
        return rows

    def search(self, variant: Variant, vector, k):
        setup = [f"SET LOCAL hnsw.ef_search = {int(variant.ef_search)}"] if variant.approximate else []
        rows = self._run("SELECT chunk_id FROM public.legal_rag_search(%s, %s::jsonb, %s::double precision[], %s, "
                         "NULL, NULL, %s)", (self.namespace_id, self.payload, list(vector), k, variant.approximate), setup)
        return [r[0] for r in rows]

    def explain(self, kind, vector, k, ef, mode):
        sql, setup = (EXACT_SQL, []) if kind == "exact" else (HNSW_SQL, [
            f"SET LOCAL hnsw.ef_search = {int(ef)}", f"SET LOCAL hnsw.iterative_scan = '{mode}'"])
        rows = self._run("EXPLAIN (ANALYZE, BUFFERS) " + sql, {"ns": self.namespace_id, "q": str(list(vector)), "k": k},
                         setup)
        return "\n".join(r[0] for r in rows)

    def direct_ids(self, vector, k, ef, mode):
        rows = self._run(HNSW_SQL, {"ns": self.namespace_id, "q": str(list(vector)), "k": k},
                         [f"SET LOCAL hnsw.ef_search = {int(ef)}", f"SET LOCAL hnsw.iterative_scan = '{mode}'"])
        return [r[0] for r in rows]

    def corpus_stats(self, namespace_id):
        total = self._run("SELECT count(*) FROM public.legal_rag_embeddings", ())[0][0]
        mine = self._run("SELECT count(*) FROM public.legal_rag_embeddings WHERE namespace_id=%s", (namespace_id,))[0][0]
        return {"rows_total": total, "rows_in_namespace": mine,
                "namespace_selectivity": round(mine / total, 4) if total else None}

    def server_info(self):
        version = self._run("SELECT current_setting('server_version')", ())[0][0]
        vector = self._run("SELECT extversion FROM pg_extension WHERE extname='vector'", ())
        return {"postgres": version, "pgvector": vector[0][0] if vector else None}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--namespace-manifest", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True, help="JSON list of {id, vector[768], expected_ids?}")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-database", required=True)
    parser.add_argument("--confirm-host-label")
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args(argv)
    dsn = os.environ.get("LEGAL_RAG_BENCHMARK_DSN", "")
    if not dsn:
        print("LEGAL_RAG_BENCHMARK_DSN is not set; nothing was run.")
        return 2
    try:
        from app.schemas.legal_ingestion import VectorNamespace

        raw = json.loads(args.namespace_manifest.read_text(encoding="utf-8"))
        namespace = VectorNamespace.model_validate(raw.get("namespace", raw))
        if args.output.exists():
            raise BenchmarkError("refusing to overwrite an existing report")
        config = Config(namespace.namespace_id, args.top_k, args.warmup, args.repeats)
        queries = load_queries(args.queries)
        db = PsycopgDb(dsn, namespace.model_dump(mode="json"), namespace.namespace_id, args.confirm_database,
                       args.confirm_host_label)
        report = run_benchmark(db, config, queries)
    except BenchmarkError as error:
        print(f"Benchmark refused: {error}")
        return 2
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(report["conclusion"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
