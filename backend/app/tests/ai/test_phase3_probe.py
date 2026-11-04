"""The fixed-query probe: bounded, read-only, offline by default; fakes only, no network, no real labels."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.legal_activation import payload_hash
from app.schemas.legal_ingestion import VectorNamespace
from app.services.legal_retrieval import fuse_candidates
from app.tests.ai.test_phase3_live_runner import KEY, ROOMY, FakeSupabase
from scripts import phase3_live as live
from scripts import phase3_probe as probe
from scripts import phase3_retrieval_diagnostics as rd
from scripts import phase3_retrieval_experiments as ex

SECRET = "SECRET PASSAGE TEXT"


def hexid(n: int) -> str:
    return f"{n:064x}"


def build_manifest(tmp_path, monkeypatch, *, host="fntbymywgrjrdghqmixp.supabase.co"):
    namespace = VectorNamespace(
        model_id="gemini-embedding-2", input_policy_version="gemini-embedding-2-retrieval-v1",
        eligibility_policy_version="legal-rag-eligibility-v2", embedding_generation="test",
        corpus_snapshot_sha256="a" * 64, input_set_sha256="b" * 64, approval_sha256="c" * 64, usable_input_tokens=7936)
    items = []
    for n, (_label, doc, article, clause, point) in enumerate(rd.TARGET_REFS, 1):
        items.append({"chunk_id": hexid(n), "document_id": doc, "article_number": article, "clause_number": clause,
                      "point_label": point, "chunk_type": "point" if point else ("clause" if clause else "article"),
                      "source_sha256": "a" * 64, "scope_id": "main", "scope_category": "document", "amendment_roles": []})
    for n in range(100, 160):
        items.append({"chunk_id": hexid(n), "document_id": "27/2023/QH15", "article_number": str(n), "clause_number": None,
                      "point_label": None, "chunk_type": "article", "source_sha256": "a" * 64, "scope_id": "main",
                      "scope_category": "document", "amendment_roles": []})
    body = {"namespace_id": namespace.namespace_id, "namespace": namespace.model_dump(mode="json"),
            "destination": {"host": host, "environment": "development"}, "items": items}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"manifest_sha256": payload_hash(body), "manifest": body}), encoding="utf-8")
    monkeypatch.setattr(live, "APPROVED_MANIFEST_SHA256", payload_hash(body))
    monkeypatch.setattr(live, "APPROVED_NAMESPACE_ID", namespace.namespace_id)
    return path, namespace, {i["chunk_id"]: i for i in items}


def rows_for(items, ids, field=None):
    out = []
    for rank, cid in enumerate(ids, 1):
        row = ex.make_row(items[cid])
        row["payload"]["chunk"]["source_text"] = SECRET
        if field:
            row[field] = 0.1 * rank
        out.append(row)
    return out


class FakeDeps:
    def __init__(self, items, dense, lexical, *, embed_error=None, search_error=None, lexical_error=None):
        self.items, self.dense, self.lexical_map = items, dense, lexical
        self.errors = {"embed": embed_error, "search": search_error, "lexical": lexical_error}
        self.calls = {"embed": [], "search": [], "lexical": []}

    def embed(self, text):
        self.calls["embed"].append(text)
        if self.errors["embed"] and len(self.calls["embed"]) == self.errors["embed"][0]:
            raise self.errors["embed"][1]
        return [0.5] * 768

    def search(self, request):
        self.calls["search"].append(request)
        if self.errors["search"]:
            raise self.errors["search"]
        sid = list(probe.SEMANTIC)[len(self.calls["search"]) - 1]
        return rows_for(self.items, self.dense[sid], "distance")

    def lexical(self, text):
        self.calls["lexical"].append(text)
        if self.errors["lexical"]:
            raise self.errors["lexical"]
        return rows_for(self.items, self.lexical_map.get(text, []), "score")

    def deps(self):
        return probe.Deps(embed=self.embed, search=self.search, lexical=self.lexical)


def scenario(tmp_path, monkeypatch, **kw):
    path, namespace, items = build_manifest(tmp_path, monkeypatch)
    targets = {k: v["chunk_id"] for k, v in rd.resolve_targets(path, namespace.namespace_id).items()}
    ids = [hexid(n) for n in range(100, 140)]
    t328 = targets["B328_dat_coc"]
    dense = {sid: ids[:28] + [t328] + ids[28:39] for sid in probe.SEMANTIC}      # 328 at dense rank 29
    lexical = {"đặt cọc": [t328, ids[3]], probe.SEMANTIC["S2"]: [], probe.SEMANTIC["S3"]: []}
    fake = FakeDeps(items, dense, lexical, **kw)
    return path, namespace, items, targets, fake


# ---- budget and design ---------------------------------------------------------------------------
def test_plan_budgets_are_exact_and_contain_no_generation_evidence_or_write():
    a, b = probe.budget("A"), probe.budget("B")
    assert (a["semantic_embeddings"], a["embedding_model_requests"], a["dense_rpc"], a["lexical_rpc"], a["db_calls_total"]) == (3, 6, 3, 3, 6)
    assert (b["semantic_embeddings"], b["embedding_model_requests"], b["dense_rpc"], b["lexical_rpc"], b["db_calls_total"]) == (0, 0, 0, 4, 4)
    for numbers in (a, b):
        assert (numbers["load_evidence_calls"], numbers["gemini_generative_requests"], numbers["writes"], numbers["retries"]) == (0, 0, 0, 0)
    assert a["embedding_cost_usd_worst_case_forecast"] == pytest.approx(6 * 512 * 0.2 / 1e6, abs=1e-6)


def test_the_three_fixed_semantic_queries_and_source_derived_lexical_variants():
    assert list(probe.SEMANTIC.values())[:2] == ["đặt cọc", "hoàn trả tiền đặt cọc khi kết thúc hợp đồng thuê nhà"]
    assert probe.SEMANTIC["S3"] == "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà"
    for sid in probe.SEMANTIC:
        for lid in probe.pairing(sid):
            kind, text = probe.LEXICAL[lid]
            if kind == "phrase":
                assert text in probe.SEMANTIC[sid].lower()              # verbatim from the query source
            if kind == "original_and":
                assert text == probe.SEMANTIC[sid]
    assert probe.pairing("S1") == ["LX_short"]
    assert {lid for p in probe.PLANS.values() for lid in p["lexical"]} == set(probe.LEXICAL)


def test_a_repeated_plan_entry_neither_counts_nor_runs_twice(monkeypatch, tmp_path):
    monkeypatch.setitem(probe.PLANS, "A", {"semantic": ["S1", "S1", "S2"], "lexical": ["LX_short", "LX_short"]})
    assert probe.budget("A")["db_calls_total"] == 3 and probe.budget("A")["embedding_model_requests"] == 4
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    assert (len(fake.calls["embed"]), len(fake.calls["search"]), len(fake.calls["lexical"])) == (2, 2, 1)
    assert result["status"] == "COMPLETE"


def test_the_budget_refuses_a_call_beyond_the_plan_before_it_is_made():
    spend = probe.Budget(probe.budget("A"))
    for _ in range(3):
        spend.spend("embed")
    with pytest.raises(live.LiveStop, match="probe_cap_embed"):
        spend.spend("embed")


# ---- offline default, live authorisation ----------------------------------------------------------
def test_the_default_run_is_offline_and_never_builds_a_client_or_provider(tmp_path, monkeypatch, capsys):
    path, *_ = build_manifest(tmp_path, monkeypatch)
    for name in ("make_supabase_client", "GeminiEmbeddingProvider", "build_runtime"):
        monkeypatch.setattr(live, name, lambda *a, **k: pytest.fail("network object created"))
    monkeypatch.setattr(sys, "argv", ["probe", "--plan", "A", "--manifest", str(path)])
    probe.main()
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "OFFLINE_PLAN_ONLY" and out["budget"]["db_calls_total"] == 6 and out["stop_conditions"]


def test_live_needs_the_flag_an_out_dir_outside_the_repository_and_plan_b_needs_saved_dense(tmp_path, monkeypatch, capsys):
    path, *_ = build_manifest(tmp_path, monkeypatch)
    (tmp_path / "d.jsonl").write_text(json.dumps({"gold": [], "hard_negatives": []}) + "\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["probe", "--plan", "A", "--manifest", str(path), "--execute-probe-authorized"])
    probe.main()
    assert json.loads(capsys.readouterr().out) == {"status": "BLOCKED", "reason": "out_dir_required_for_live"}
    with pytest.raises(ValueError, match="out_dir_must_be_outside_repository"):
        probe.execute("A", path, live.REPO_ROOT / "inside")
    with pytest.raises(ValueError, match="plan_requires_dense_from"):
        probe.execute("B", path, tmp_path / "out")


def test_the_namespace_manifest_is_verified_before_anything_else(tmp_path, monkeypatch):
    path, *_ = build_manifest(tmp_path, monkeypatch, host="other.supabase.co")
    with pytest.raises(ValueError, match="namespace_manifest_mismatch"):
        probe.offline_plan("A", path)
    path2, *_ = build_manifest(tmp_path, monkeypatch)
    data = json.loads(path2.read_text(encoding="utf-8"))
    data["manifest"]["items"].pop()
    path2.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="namespace_manifest_mismatch"):
        probe.offline_plan("A", path2)


# ---- running the plan -----------------------------------------------------------------------------
def test_plan_a_makes_exactly_the_budgeted_calls_and_fusion_is_the_production_fusion(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    assert (len(fake.calls["embed"]), len(fake.calls["search"]), len(fake.calls["lexical"])) == (3, 3, 3)
    assert fake.calls["lexical"][0] == "đặt cọc" and result["spent"] == {"embed": 3, "dense": 3, "lexical": 3}
    assert all(c.limit == 40 and c.approximate is False for c in fake.calls["search"])
    t328 = targets["B328_dat_coc"]
    dense_only = result["configs"]["S2+dense_only"]
    assert dense_only["targets"]["B328_dat_coc"] == {"dense_rank": 29, "lexical_rank": None, "fused_rank": 29}
    combined = result["configs"]["S2+LX_short"]
    direct = fuse_candidates(namespace.namespace_id, {"dense": rows_for(items, fake.dense["S2"]),
                                                      "lexical": rows_for(items, [t328, hexid(103)]), "exact": []})
    assert combined["targets"]["B328_dat_coc"]["fused_rank"] == [c.chunk_id for c in direct].index(t328) + 1 == 2
    assert [e["chunk_id"] for e in combined["top5"]] == [c.chunk_id for c in direct[:5]]
    assert combined["targets"]["B328_dat_coc"]["lexical_rank"] == 1
    assert "S2+LX_orig_S2" in result["configs"] and "S1+LX_orig_S1" not in result["configs"]


def test_displaced_and_entered_chunks_are_reported_against_dense_only_without_a_hard_negative_count(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    fake.lexical_map["đặt cọc"] = [targets["B328_dat_coc"], hexid(150)]      # 150 is lexical-only
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    c = result["configs"]["S2+LX_short"]
    assert "27/2023/QH15 Đ150" in c["entered_top5"] and len(c["displaced_from_dense_only_top5"]) == len(c["entered_top5"])
    assert 0 <= c["top5_jaccard_with_dense_only"] < 1
    assert [e["diagnostic_target"] for e in c["top5"] if e["diagnostic_target"]] == ["B328_dat_coc"]
    base = result["configs"]["S2+dense_only"]
    assert base["entered_top5"] == [] and base["top5_jaccard_with_dense_only"] == 1.0
    dumped = json.dumps(result)
    assert "hard_negative" not in dumped.replace("hard_negative_metrics", "") and result["hard_negative_metrics"].startswith("EXCLUDED")


def test_a_chunk_that_is_a_negative_for_one_query_and_the_target_for_another_is_never_aggregated():
    """The Plan A artifact counted Article 328 as a hard negative because three dataset rows list it as one,
    although seventeen others list it as gold; no aggregated count may exist."""
    source = Path(probe.__file__).read_text(encoding="utf-8")
    assert "_negatives" not in source and "hard_negatives" not in source.replace("hard_negatives are", "")


# ---- failure handling -----------------------------------------------------------------------------
def test_an_embedding_failure_stops_the_run_without_retry_and_keeps_what_was_done(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch, embed_error=(2, RuntimeError("secret detail")))
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    assert result["status"] == "STOPPED" and result["stop"]["stage"] == "S2" and result["stop"]["exception_type"] == "RuntimeError"
    assert "secret detail" not in json.dumps(result)
    assert (len(fake.calls["embed"]), len(fake.calls["search"])) == (2, 1)    # S3 never attempted, S2 never retried
    assert "S1" in result["dense"] and "S2" not in result["dense"] and len(result["lexical"]) == 3


def test_a_database_error_stops_with_a_safe_code_and_one_attempt(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch, search_error=LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED"))
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    assert result["stop"] == {"stage": "S1", "exception_type": "LegalVectorStoreError", "code": "DATABASE_RETRY_EXHAUSTED"}
    assert (len(fake.calls["embed"]), len(fake.calls["search"])) == (1, 1) and result["configs"] == {}


def test_a_lexical_error_stops_before_any_embedding_is_paid_for(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch, lexical_error=TimeoutError("t"))
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    assert result["status"] == "STOPPED" and fake.calls["embed"] == [] and len(fake.calls["lexical"]) == 1


# ---- privacy, labels, scope -----------------------------------------------------------------------
def test_results_hold_no_vector_text_secret_or_query_and_compute_no_quality_metric(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    result = probe.run_plan("A", namespace, items, targets, fake.deps())
    dumped = json.dumps(result, ensure_ascii=False)
    assert SECRET not in dumped and KEY not in dumped and "0.5, 0.5" not in dumped
    assert not any(q in dumped for q in probe.SEMANTIC.values() if len(q) > 12)
    assert not re.search(r"\b(recall|mrr|ndcg)\b", dumped, re.I)
    assert result["metrics"].startswith("NOT_COMPUTED") and "applicability" in result["interpretation_guard"]
    assert not rd_keys(result) & {"vector", "embedding", "payload", "excerpt", "source_text", "query"}


def rd_keys(node):
    if isinstance(node, dict):
        return set(node) | set().union(*[rd_keys(v) for v in node.values()]) if node else set()
    if isinstance(node, list):
        return set().union(*[rd_keys(v) for v in node]) if node else set()
    return set()


def test_no_dataset_label_is_read_so_gold_cannot_be_used():
    source = Path(probe.__file__).read_text(encoding="utf-8")
    assert '["gold"]' not in source and "RETRIEVAL_EVAL_QUERIES" not in source and "--dataset" not in source


def test_the_module_calls_no_generation_evidence_or_write_and_reuses_the_production_fusion():
    source = Path(probe.__file__).read_text(encoding="utf-8")
    for forbidden in ("GeminiLegalQueryGenerator", "GeminiLegalReasoner", "generate_content(", ".load_evidence(",
                      ".exact_lookup(", ".insert(", ".table(", ".rpc(", ".delete(", "upsert", ".stage("):
        assert forbidden not in source, forbidden
    assert probe.fuse is ex.fuse and ex.fuse_candidates is fuse_candidates


# ---- the live path with fakes ---------------------------------------------------------------------
def test_execute_makes_only_the_budgeted_read_only_rpcs_and_writes_an_artifact_outside_the_repo(tmp_path, monkeypatch):
    path, namespace, items = build_manifest(tmp_path, monkeypatch)
    data = tmp_path / "d.jsonl"
    data.write_text(json.dumps({"gold": [], "hard_negatives": [{"chunk_id": hexid(1)}]}) + "\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED", "true")
    monkeypatch.setattr("app.core.config.get_supabase_settings", lambda: SimpleNamespace(
        url=f"https://{live.EXPECTED_HOST}", service_role_key="fake-service-key"))
    supabase = FakeSupabase({"namespace_id": namespace.namespace_id, **namespace.model_dump(mode="json")})

    class EmbeddingModels:
        calls = []

        def count_tokens(self, **_kwargs):
            self.calls.append("count")
            return SimpleNamespace(total_tokens=20)

        def embed_content(self, **_kwargs):
            self.calls.append("embed")
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5] * 768)],
                                   usage_metadata=SimpleNamespace(prompt_token_count=20))

    models = EmbeddingModels()
    real_provider = live.GeminiEmbeddingProvider
    monkeypatch.setattr(live, "GeminiEmbeddingProvider", lambda settings, runtime, on_request: real_provider(
        settings, client=SimpleNamespace(models=models), runtime=runtime, on_request=on_request))
    monkeypatch.setattr(live, "make_supabase_client", lambda url, key: supabase)
    monkeypatch.setattr(live, "build_runtime", lambda ledger, **k: live.GeminiRuntime(
        default_limit=ROOMY.default_limit, event_sink=ledger.observe, max_concurrency=1,
        model_pricing={m: live.PRICES[m] for m in set(ledger.models.values())}))
    summary = probe.execute("A", path, tmp_path / "private")
    assert supabase.rpc_names.count("legal_rag_search") == 3 and supabase.rpc_names.count("legal_rag_lexical_search") == 3
    assert set(supabase.rpc_names) <= {"legal_rag_search", "legal_rag_lexical_search"} and supabase.table_names == []
    assert models.calls.count("count") == 3 and models.calls.count("embed") == 3          # 6 embedding-model requests
    assert summary["db_calls"] == {"search": 3, "lexical_search": 3} and summary["ledger"]["requests_reserved"] == 6
    artifact = Path(summary["artifact_directory"])
    assert live._outside_repo(artifact) and (artifact / "result.json").exists()
    assert "fake-service-key" not in (artifact / "result.json").read_text(encoding="utf-8")


def test_plan_b_reuses_saved_dense_identities_and_makes_no_embedding_or_dense_call(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    saved = probe.run_plan("A", namespace, items, targets, fake.deps())
    saved_path = tmp_path / "a.json"
    saved_path.write_text(json.dumps(saved), encoding="utf-8")
    dense_from = probe._dense_from(saved_path, namespace.namespace_id)
    fake_b = FakeDeps(items, {}, {"tiền đặt cọc": [targets["B328_dat_coc"]]})
    result = probe.run_plan("B", namespace, items, targets, fake_b.deps(), dense_from=dense_from)
    assert fake_b.calls["embed"] == [] and fake_b.calls["search"] == [] and len(fake_b.calls["lexical"]) == 4
    assert result["configs"]["S2+LX_ph_tien_dat_coc"]["targets"]["B328_dat_coc"]["fused_rank"] == 1
    saved["namespace_id"] = "other"
    saved_path.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(ValueError, match="dense_from_namespace_mismatch"):
        probe._dense_from(saved_path, namespace.namespace_id)


def test_replaying_a_saved_result_reproduces_the_configurations_with_the_production_fusion(tmp_path, monkeypatch):
    path, namespace, items, targets, fake = scenario(tmp_path, monkeypatch)
    saved = probe.run_plan("A", namespace, items, targets, fake.deps())
    again = probe.replay(json.loads(json.dumps(saved)), items, targets)
    assert again == saved["configs"] and len(again) >= 5                   # same ranks, same top 5, nothing invented
    saved["dense"]["S1"]["status"] = "STOPPED"
    assert not any(k.startswith("S1") for k in probe.replay(saved, items, targets))
