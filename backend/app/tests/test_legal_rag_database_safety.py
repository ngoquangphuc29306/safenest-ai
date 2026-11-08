# ruff: noqa: F811  (the fixture is imported from another test module, the usual pytest pattern)
"""Phase III-H4.1: static SQL contracts, statement-timeout arithmetic and benchmark validation. OFFLINE.

Static checks READ files and never execute SQL; they prove text/contract parity only. Nothing here touches a database,
Gemini or the network, and nothing enables HNSW.
"""

import json
import re
from pathlib import Path

import pytest

from app.integrations.ai.legal_rag_parent import LegalRagDatabaseSettings, LegalRagRetrievalSettings
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository
from app.tests.test_parent_retrieval import world  # noqa: F401 - fixture
from scripts import benchmark_legal_rag_ann as bench

BACKEND = Path(__file__).resolve().parents[2]
MIGRATIONS = BACKEND / "migrations"


def text(path):
    return Path(path).read_text(encoding="utf-8").replace("\r\n", "\n")


SMOKE_0016 = text(MIGRATIONS / "tests/0016_legal_rag_lexical_search_smoke.sql")
PROPOSAL = text(MIGRATIONS / "drafts/0018_legal_rag_read_statement_timeout_PROPOSAL.sql")
PROBE = text(MIGRATIONS / "drafts/tests/0018_statement_timeout_probe.sql")
SQL_READ_RPCS = text(MIGRATIONS / "0015_legal_rag_storage.sql") + text(MIGRATIONS / "0016_legal_rag_lexical_search.sql")


# --- smoke 0016 --------------------------------------------------------------------------------------------------
def test_the_0016_smoke_is_a_rolled_back_synthetic_service_role_fixture_that_covers_the_required_cases():
    assert SMOKE_0016.lstrip().startswith("--") and "\nBEGIN;\n" in SMOKE_0016
    assert "SET LOCAL ROLE service_role;" in SMOKE_0016 and SMOKE_0016.count("ROLLBACK;") == 1
    assert "COMMIT" not in SMOKE_0016 and "fntbymywgrjrdghqmixp" not in SMOKE_0016  # no project identity, no persistence
    for required in (
        "legal_rag_lexical_search", "legal_rag_exact_lookup",
        "namespace isolation", "unknown namespace was accepted by lexical search",
        "unknown namespace was accepted by exact lookup",
        "unmatched lexical query must be empty", "without searchable terms",
        "blank lexical query", "oversized lexical query", "limit 41", "exact lookup without any selector",
        "anon lexical search was not denied", "authenticated exact lookup was not denied",
        "has_function_privilege('service_role'", "synthetic cleanup failed",
        "legal_rag_chunks_source_fts_idx", "legal_rag_chunks_exact_idx", "legal_rag_documents_number_idx",
    ):
        assert required in SMOKE_0016, required
    assert len(set(re.findall(r"repeat\('([0-9a-f])',64\)", SMOKE_0016))) >= 6  # two isolated namespaces, runs, chunks


# --- README ------------------------------------------------------------------------------------------------------
def test_the_migrations_readme_no_longer_claims_that_0017_is_missing():
    readme = text(MIGRATIONS / "README.md")
    assert "No 0017 file exists yet" not in readme
    assert "0017_review_provenance_gemini_identity.sql` **now exists**" in readme
    assert (MIGRATIONS / "0017_review_provenance_gemini_identity.sql").exists()


# --- statement_timeout proposal ----------------------------------------------------------------------------------
def declared_types(function):
    body = re.search(r"CREATE FUNCTION public\." + function + r"\((.*?)\)\s*RETURNS", SQL_READ_RPCS, re.S).group(1)
    params = re.split(r",\s*(?=p_)", body)
    return [re.sub(r"\s+", " ", re.sub(r"\s+DEFAULT.*$", "", re.sub(r"^\s*p_\w+\s+", "", p), flags=re.S)).strip()
            for p in params]


def test_the_timeout_proposal_is_a_draft_scoped_to_exactly_the_three_read_rpcs_and_not_global():
    assert "SUPERSEDED" in PROPOSAL.splitlines()[0]  # H4.4: the official migration replaced this draft
    altered = re.findall(r"ALTER FUNCTION public\.(\w+)\(([^)]*)\)\s*SET statement_timeout='(\d+)s'", PROPOSAL)
    assert [name for name, _, _ in altered] == ["legal_rag_search", "legal_rag_lexical_search", "legal_rag_exact_lookup"]
    assert {seconds for _, _, seconds in altered} == {"8"}
    for name, arguments, _ in altered:
        assert [a.strip() for a in arguments.split(",")] == declared_types(name), name
    code = "\n".join(line for line in PROPOSAL.splitlines() if not line.startswith("--"))
    assert not re.search(r"ALTER (ROLE|DATABASE|SYSTEM)|service_role|ALTER FUNCTION public\.\w+\(\) ", code)
    assert "GATE" in PROPOSAL and "NOT part of the migration chain" in PROPOSAL and "BEGIN;" in code and "COMMIT;" in code


def test_the_timeout_probe_rolls_back_and_touches_no_legal_rag_object():
    assert PROBE.count("ROLLBACK;") == 1 and "COMMIT" not in PROBE
    assert "legal_rag" not in PROBE.replace("Legal RAG", "") and "pg_sleep(3)" in PROBE and "EFFECTIVE" in PROBE


def test_an_8_second_statement_timeout_needs_the_client_timeouts_to_change_with_it():
    default = LegalRagDatabaseSettings()
    statement_timeout = 8.0
    # With the defaults the client gives up (read 5 s) before PostgreSQL does (8 s): the query is orphaned up to 3 s,
    # and the repository's second attempt can run concurrently with the first one's tail.
    assert default.read_timeout_seconds < statement_timeout
    orphan_window = statement_timeout - default.read_timeout_seconds
    assert orphan_window == 3.0
    # A consistent trial: read timeout above the server timeout, retrieval timeout above one full attempt, both
    # inside the repository phase bound and the 30 s total.
    aligned = LegalRagDatabaseSettings(read_timeout_seconds=9.0)
    assert aligned.read_timeout_seconds > statement_timeout and aligned.per_attempt_seconds == 14.0
    retrieval = LegalRagRetrievalSettings(
        enabled=True, corpus_version="c", namespace_id="a" * 64, namespace_manifest=Path("m.json"),
        retrieval_timeout_seconds=14.0, database=aligned)
    assert aligned.per_attempt_seconds <= retrieval.retrieval_timeout_seconds <= aligned.phase_timeout_bound_seconds
    assert retrieval.retrieval_timeout_seconds < 200  # still shorter than one trial AI attempt
    with pytest.raises(ValueError):  # the default 10 s retrieval timeout no longer covers one attempt
        LegalRagRetrievalSettings(enabled=True, corpus_version="c", namespace_id="a" * 64,
                                  namespace_manifest=Path("m.json"), database=aligned)


# --- production stays on the exact path -----------------------------------------------------------------------------
def test_production_dense_search_stays_exact_and_the_broker_refuses_hnsw(world):
    seen = []

    class Recording(FakeRepository):
        def search(self, request):
            seen.append(request)
            return super().search(request)

    from app.services.legal_retrieval import HybridRetrievalService

    HybridRetrievalService(world.namespace, FakeProvider(), Recording(world, dense=[])).retrieve("tiền đặt cọc")
    assert seen and all(request.approximate is False for request in seen)


# --- benchmark validation ----------------------------------------------------------------------------------------
NS = "a" * 64


def vector(n=1):
    return [0.0] * 767 + [float(n)]


@pytest.mark.parametrize("kwargs", [
    {"namespace_id": "short"}, {"namespace_id": NS, "top_k": 0}, {"namespace_id": NS, "top_k": 101},
    {"namespace_id": NS, "warmup": 0}, {"namespace_id": NS, "repeats": 4}, {"namespace_id": NS, "ef_search": ()},
    {"namespace_id": NS, "ef_search": (0,)}, {"namespace_id": NS, "iterative": ("bogus",)},
])
def test_the_benchmark_refuses_unsafe_or_unreproducible_settings(kwargs):
    with pytest.raises(bench.BenchmarkError):
        bench.Config(**kwargs)


def test_query_files_are_validated_and_never_need_text(tmp_path):
    good = tmp_path / "q.json"
    good.write_text(json.dumps([{"id": "q1", "vector": vector(), "expected_ids": ["c1"]}]), encoding="utf-8")
    assert bench.load_queries(good)[0].expected_ids == ("c1",)
    for bad in ([], [{"id": "q", "vector": [1.0] * 767}], [{"id": "q", "vector": [0.0] * 768}],
                [{"id": "q", "vector": [float("nan")] + [1.0] * 767}],
                [{"id": "q", "vector": vector()}, {"id": "q", "vector": vector()}], [{"vector": vector()}], "x"):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad, allow_nan=True), encoding="utf-8")
        with pytest.raises(bench.BenchmarkError):
            bench.load_queries(path)


def test_percentiles_and_recall_are_deterministic():
    assert bench.percentile([5, 1, 3, 2, 4], 50) == 3 and bench.percentile([1, 2, 3, 4, 5], 95) == 5
    assert bench.recall_at_k(["a", "b", "c", "d"], ["a", "c", "x", "y"], 4) == 0.5
    assert bench.recall_at_k([], ["a"], 5) is None and bench.recall_at_k(["a", "b"], ["b", "a"], 1) == 0.0
    assert bench.uses_hnsw_index("Index Scan using legal_rag_embeddings_cosine_hnsw on x")
    assert not bench.uses_hnsw_index("Seq Scan on legal_rag_embeddings")


class FakeDb:
    """Deterministic stand-in: HNSW returns the exact ids minus ``drop`` ids; records every call."""

    def __init__(self, rows=5000, drop=0):
        self.rows, self.drop, self.calls, self.clock_now = rows, drop, [], 0.0

    def corpus_stats(self, namespace_id):
        return {"rows_total": self.rows * 2, "rows_in_namespace": self.rows, "namespace_selectivity": 0.5}

    def server_info(self):
        return {"postgres": "fake", "pgvector": "0.8.0"}

    def search(self, variant, vector_, k):
        self.calls.append((variant.name, tuple(vector_), k))
        self.clock_now += 0.010 if variant.approximate else 0.050
        ids = [f"c{i}" for i in range(k)]
        return ids[:-self.drop] if variant.approximate and self.drop else ids

    def explain(self, kind, vector_, k, ef, mode):
        return "Index Scan using legal_rag_embeddings_cosine_hnsw" if kind == "hnsw" else "Seq Scan on legal_rag_embeddings"

    def direct_ids(self, vector_, k, ef, mode):
        return [f"c{i}" for i in range(k)]


def run(db, queries=30, **config):
    cfg = bench.Config(NS, top_k=10, **config)
    return db, bench.run_benchmark(db, cfg, [bench.Query(f"q{i}", tuple(vector(i + 1)), ("c0",)) for i in range(queries)],
                                   clock=lambda: db.clock_now)


def test_every_variant_gets_the_same_queries_top_k_warmup_and_repeats():
    db, report = run(FakeDb(), warmup=2, repeats=5, ef_search=(40, 100))
    per_variant = {}
    for name, vec, k in db.calls:
        per_variant.setdefault(name, []).append((vec, k))
    assert set(per_variant) == {"exact", "hnsw_ef40", "hnsw_ef100"}
    assert len({len(v) for v in per_variant.values()}) == 1 and len(per_variant["exact"]) == 30 * (2 + 5)
    assert {tuple(sorted(set(v))) for v in per_variant.values()} == {tuple(sorted(set(per_variant["exact"])))}
    assert {k for _, k in per_variant["exact"]} == {10}
    assert report["variants"]["exact"]["samples"] == 30 * 5          # warm-ups are discarded
    assert report["variants"]["exact"]["p50_ms"] == pytest.approx(50.0)
    assert report["variants"]["hnsw_ef40"]["p95_ms"] == pytest.approx(10.0)


def test_the_report_carries_ids_and_numbers_only_never_vectors_or_text():
    _, report = run(FakeDb())
    dumped = json.dumps(report)
    assert "0.0, 0.0" not in dumped and "vector" not in dumped.replace("pgvector", "") and "Điều" not in dumped
    assert report["plans"]["exact_materialized"] is False
    assert all(v["uses_hnsw_index"] for k, v in report["plans"].items() if k.startswith("hnsw_direct"))


def test_no_conclusion_is_drawn_from_a_small_corpus_or_too_few_queries_or_lost_evidence():
    assert run(FakeDb(rows=10))[1]["conclusion"].startswith("INCONCLUSIVE: the namespace holds fewer")
    assert run(FakeDb(), queries=5)[1]["conclusion"].startswith("INCONCLUSIVE: fewer than")
    lossy = run(FakeDb(drop=1))[1]
    assert lossy["conclusion"].startswith("DO NOT ADOPT") and lossy["variants"]["hnsw_ef40"]["exact_ids_missed"] == 30
    assert lossy["variants"]["hnsw_ef40"]["gold_evidence_total"] == 30
    assert run(FakeDb())[1]["conclusion"].startswith("HNSW matched the exact top-K")


def test_the_live_adapter_is_read_only_secret_safe_and_refuses_to_start_without_confirmation(tmp_path, monkeypatch, capsys):
    source = text(BACKEND / "scripts/benchmark_legal_rag_ann.py")
    code = re.sub(r'"""[\s\S]*?"""', "", source)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|DROP|CREATE|ALTER|GRANT)\b", code.replace("CREATE EXTENSION", ""))
    assert "read_only = True" in source and "LEGAL_RAG_BENCHMARK_DSN" in source and "dotenv" not in code
    assert "print(dsn" not in source and "print(f\"{dsn" not in source
    monkeypatch.delenv("LEGAL_RAG_BENCHMARK_DSN", raising=False)
    assert bench.main(["--namespace-manifest", "m", "--queries", "q", "--output", str(tmp_path / "o.json"),
                       "--confirm-database", "d"]) == 2
    assert "nothing was run" in capsys.readouterr().out


def test_the_local_probe_result_is_recorded_and_the_proposal_is_marked_do_not_apply():
    # Phase III-H4.2: executed on PostgreSQL 17.11 / pgvector 0.8.2, a function-level SET did not cancel the RPC.
    assert "the probe printed NOT EFFECTIVE" in PROPOSAL
    assert "DO NOT APPLY THIS FILE" in PROPOSAL


def test_the_h42_experiment_scripts_are_local_only_and_roll_back():
    names = ("h42_hnsw_rpc_fixture_check", "h42_hnsw_rpc_index_use", "h42_hnsw_namespace_filter_starvation")
    for name in names:
        script = text(MIGRATIONS / f"drafts/tests/{name}.sql")
        assert "LOCAL disposable database ONLY" in script and script.rstrip().endswith("rollback;")
        assert "commit" not in script.lower().replace("-- ", "") and "supabase.co" not in script
    variants = text(MIGRATIONS / "drafts/tests/h42_statement_timeout_variants.sql")
    assert variants.count("rollback;") == 6 and "commit" not in variants.lower()
