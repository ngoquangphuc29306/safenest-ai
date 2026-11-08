"""Retrieval diagnostics: identities, ranks and raw scores per layer. Fakes only, no network.

The observer must show what each layer returned without inventing a rank or a score, without keeping any
text, and without changing a single request, row or result of the retrieval it watches.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import httpx
import pytest

from app.schemas.legal_retrieval import RetrievedCandidate
from app.schemas.mvp_contract_review import MvpReferenceContext
from app.services import mvp_contract_review as mvp_module
from app.services.legal_retrieval import fuse_candidates
from app.tests.ai.test_phase3_live_runner import (
    BIG,
    GOOD_Q1,
    KEY,
    FakeGemini,
    Ledger,
    cases,
    live,
    pipeline_for,
)
from scripts import phase3_retrieval_diagnostics as rd

NS = "ns-A"
T328, T329, X1, X2, X3, X4, X5, X6, X7 = (f"{n:0>64}" for n in ("c328", "c329", "a1", "a2", "a3", "a4", "a5", "a6", "a7"))
TARGETS = {rd.TARGET_328: {"namespace_id": NS, "chunk_id": T328}, "B329_ky_cuoc": {"namespace_id": NS, "chunk_id": T329}}
SECRET_TEXT = "SECRET LEGAL TEXT"
QUERY = "Quyền trừ tiền đặt cọc để bồi thường thiệt hại của bên cho thuê"


def row(chunk_id, *, doc="91/2015/QH13", scope="main", article=None, distance=None, score=None):
    chunk = {"chunk_id": chunk_id, "document_id": doc, "source_sha256": "a" * 64, "scope_id": scope,
             "scope_category": "document", "amendment_roles": [], "article_number": article,
             "source_text": SECRET_TEXT}
    out = {"chunk_id": chunk_id, "document_id": doc, "scope_id": scope,
           "payload": {"chunk": chunk, "request": {"activation_decision": {
               "chunk_id": chunk_id, "document_id": doc, "source_sha256": "a" * 64, "scope_id": scope,
               "retrieval_candidate_eligible": True}}}}
    if distance is not None:
        out["distance"] = distance
    if score is not None:
        out["score"] = score
    return out


class FakeRepo:
    def __init__(self, dense=(), lexical=(), error=None):
        self.dense, self.lexical, self.error, self.calls = list(dense), list(lexical), error, []

    def search(self, request=None):
        self.calls.append("search")
        if self.error:
            raise self.error
        return self.dense

    def lexical_search(self, namespace=None, query="", limit=40):
        self.calls.append("lexical_search")
        return self.lexical

    def stage(self, *_a):
        raise AssertionError("write")


class Mini:
    """Same shape as HybridRetrievalService.retrieve/expand: two branches, real fuse_candidates."""

    def __init__(self, repo, codes=()):
        self.repo, self.codes = repo, list(codes)

    def retrieve(self, query):
        return fuse_candidates(NS, {"dense": self.repo.search(None), "lexical": self.repo.lexical_search(None, query, 40),
                                    "exact": []})

    def expand(self, candidates):
        return [SimpleNamespace(candidate=c, blocked_reason_codes=list(self.codes)) for c in candidates]


def harness(dense=(), lexical=(), *, error=None, codes=(), observe=True, targets=TARGETS, max_calls=None):
    repo = FakeRepo(dense, lexical, error)
    diag = live.Diagnostics()
    diag.case_id = "C"
    diag.retrieval = rd.RetrievalObserver(NS, targets) if observe else None
    proxy = live.ReadOnlyRepository(repo, max_calls=max_calls, on_timing=diag.record_db, on_result=diag.record_branch)
    retrieval = live.TimedRetrieval(Mini(proxy, codes), diag)
    return repo, proxy, diag, retrieval


def attempt(dense=(), lexical=(), **kw):
    repo, proxy, diag, retrieval = harness(dense, lexical, **kw)
    candidates = retrieval.retrieve(QUERY)
    contexts = retrieval.expand(candidates[:5])
    return diag.retrieval.export("C")[0], candidates, contexts, repo, proxy


def fused(a, chunk_id):
    return next(e for e in a["fused"]["candidates"] if e["chunk_id"] == chunk_id)


# 1-3 ----------------------------------------------------------------------------------------------
def test_dense_only_candidate_keeps_its_rank_and_raw_distance():
    a, *_ = attempt([row(X1, distance=0.12), row(T328, article="328", distance=0.2)])
    assert [(c["rank"], c["chunk_id"], c["score"]) for c in a["dense"]["candidates"]] == [(1, X1, 0.12), (2, T328, 0.2)]
    assert a["dense"]["score_field"] == "distance" and a["dense"]["score_direction"] == "lower_is_better"
    e = fused(a, T328)
    assert (e["dense_rank"], e["lexical_rank"]) == (2, None)
    assert a["targets"][rd.TARGET_328]["lexical"]["status"] == rd.NOT_RETURNED_WITHIN_K


def test_lexical_only_candidate_keeps_its_rank_and_raw_score():
    a, *_ = attempt([], [row(T328, article="328", score=0.4)])
    assert a["lexical"]["score_field"] == "score" and a["lexical"]["score_direction"] == "higher_is_better"
    e = fused(a, T328)
    assert (e["dense_rank"], e["lexical_rank"]) == (None, 1)
    assert a["targets"][rd.TARGET_328]["dense"] == {"status": rd.NOT_RETURNED_WITHIN_K, "returned_count": 0, "limit": 40,
                                                    "branch_exhausted": True}


def test_candidate_in_both_branches_has_both_ranks_and_exact_rrf_components():
    a, *_ = attempt([row(X1), row(T328)], [row(T328), row(X2)])
    e = fused(a, T328)
    assert (e["dense_rank"], e["lexical_rank"]) == (2, 1)
    assert e["rrf_components"] == {"dense": 1 / 62, "lexical": 1 / 61} and e["components_match_score"] is True
    assert a["rrf"]["k"] == 60 and a["rrf"]["rank_base"] == 1


# 4-6 ----------------------------------------------------------------------------------------------
def test_deduplication_one_fused_entry_per_chunk_and_ids_equal_the_union():
    a, cands, *_ = attempt([row(X1), row(X2)], [row(X2), row(X3)])
    assert a["fused"]["count"] == len(cands) == 3
    assert sorted(e["chunk_id"] for e in a["fused"]["candidates"]) == sorted([X1, X2, X3])
    assert a["fused"]["ids_equal_union_of_observed_branches"] is True and a["fused"]["branch_rank_mismatches"] == 0


def test_rrf_order_follows_the_formula():
    a, *_ = attempt([row(X1), row(X2), row(X3)], [row(X3), row(X2)])
    # X3: 1/63+1/61, X2: 1/62+1/62, X1: 1/61 only
    assert [e["chunk_id"] for e in a["fused"]["candidates"]] == [X3, X2, X1]
    scores = [e["rrf_score"] for e in a["fused"]["candidates"]]
    assert scores == sorted(scores, reverse=True)


def test_equal_scores_are_ordered_by_chunk_id_and_reported_as_a_tie_group():
    a, *_ = attempt([row(X2), row(X1)], [row(X1), row(X2)])
    assert [e["chunk_id"] for e in a["fused"]["candidates"]] == [X1, X2]
    assert {e["tie_group_size"] for e in a["fused"]["candidates"]} == {2}


# 7, 10, 11 ----------------------------------------------------------------------------------------
def test_candidates_beyond_top_k_are_flagged_and_328_is_reported_with_its_rank():
    dense = [row(c) for c in (X1, X2, X3, X4, X5, X6)] + [row(T328, article="328"), row(X7)]
    a, cands, ctx, *_ = attempt(dense)
    assert [e["selected_for_expansion"] for e in a["fused"]["candidates"]] == [True] * 5 + [False] * 3
    assert a["expansion"]["selected_chunk_ids"] == [X1, X2, X3, X4, X5] and len(ctx) == 5
    assert a["expansion"]["selected_equal_first_k_of_fused"] is True
    assert a["summary"] == {"target_chunk_328_present": True, "target_chunk_328_rank": 7,
                            "observation": "fused_rank_7_outside_top_5"}


def test_328_inside_top_5_is_reported_as_selected():
    a, *_ = attempt([row(X1), row(T328)])
    assert a["summary"] == {"target_chunk_328_present": True, "target_chunk_328_rank": 2,
                            "observation": "fused_rank_2_inside_top_5"}
    assert a["targets"][rd.TARGET_328]["fused"]["selected_for_expansion"] is True


# 8, 9 ---------------------------------------------------------------------------------------------
def test_328_in_dense_but_not_in_lexical():
    a, *_ = attempt([row(T328, distance=0.3)], [row(X1, score=0.1)])
    t = a["targets"][rd.TARGET_328]
    assert t["dense"]["status"] == rd.OBSERVED and t["dense"]["rank"] == 1 and t["dense"]["score"] == 0.3
    assert t["lexical"]["status"] == rd.NOT_RETURNED_WITHIN_K and t["lexical"]["branch_exhausted"] is True
    assert t["fused"]["status"] == rd.OBSERVED


def test_328_in_lexical_but_not_in_dense_and_a_full_branch_is_not_called_exhausted():
    dense = [row(f"{n:0>64x}") for n in range(1, 41)]            # a full 40-row branch without the target
    a, *_ = attempt(dense, [row(T328, score=0.9)])
    t = a["targets"][rd.TARGET_328]
    assert t["lexical"]["status"] == rd.OBSERVED and t["dense"]["status"] == rd.NOT_RETURNED_WITHIN_K
    assert t["dense"]["branch_exhausted"] is False and t["dense"]["returned_count"] == 40


# 12, 13, 14 ---------------------------------------------------------------------------------------
def test_empty_repository_is_not_returned_not_absent_from_db():
    a, cands, ctx, *_ = attempt([], [])
    assert cands == [] and ctx == [] and a["fused"]["count"] == 0
    assert a["targets"][rd.TARGET_328]["fused"]["status"] == rd.NOT_RETURNED_WITHIN_K
    assert "ABSENT" not in json.dumps(a) and a["summary"]["target_chunk_328_present"] is False


@pytest.mark.parametrize("exc", [httpx.ReadTimeout("t"), TimeoutError("t"), ValueError("bad")])
def test_repository_errors_propagate_unchanged_and_leave_layers_unavailable(exc):
    _, _, diag, retrieval = harness([row(X1)], error=exc)
    with pytest.raises(type(exc)) as raised:
        retrieval.retrieve(QUERY)
    assert raised.value is exc
    a = diag.retrieval.export("C")[0]
    assert a["error"] == {"stage": "retrieve", "exception_type": type(exc).__name__}
    t = a["targets"][rd.TARGET_328]
    assert (t["dense"]["status"], t["lexical"]["status"], t["fused"]["status"]) == (rd.UNAVAILABLE,) * 3
    assert a["summary"]["target_chunk_328_present"] is None


def test_context_source_check_rejections_are_counted_by_reason():
    a, *_ = attempt([row(X1), row(X2)], codes=["SOURCE_HASH_MISMATCH", "SOURCE_HASH_MISMATCH", "PARENT_MISSING"])
    assert a["expansion"]["blocked_reason_code_counts"] == {"SOURCE_HASH_MISMATCH": 2, "PARENT_MISSING": 2}
    assert a["expansion"]["expanded_candidate_count"] == 2 and a["expansion"]["expanded_ids_equal_selected"] is True


# 15, 16 -------------------------------------------------------------------------------------------
def test_missing_scores_are_recorded_as_missing_never_made_up():
    a, *_ = attempt([row(X1), row(T328)], [row(X2)])
    assert all(c["score"] is None for c in a["dense"]["candidates"]) and a["dense"]["scores_available"] is False
    assert a["targets"][rd.TARGET_328]["dense"]["score"] is None


def test_an_unobserved_branch_is_unavailable_and_contradicting_ranks_are_counted_not_repaired():
    obs = rd.RetrievalObserver(NS, TARGETS)
    obs.begin("C", "q")
    obs.record_branch("search", [row(T328, distance=0.1)])                 # lexical never observed
    cand = RetrievedCandidate(namespace_id=NS, chunk_id=T328, document_id="d", source_sha256="a" * 64, scope_id="s",
                              scope_category="document", amendment_roles=[], branch_ranks={"dense": 3},
                              rrf_score=1 / 63)
    obs.record_fused([cand])
    a = obs.export("C")[0]
    assert a["targets"][rd.TARGET_328]["lexical"]["status"] == rd.UNAVAILABLE
    assert a["fused"]["branch_rank_mismatches"] == 1 and a["fused"]["candidates"][0]["dense_rank"] == 3   # kept as reported
    assert a["fused"]["ids_equal_union_of_observed_branches"] is None


def _keys(node):
    if isinstance(node, dict):
        return set(node) | set().union(*[_keys(v) for v in node.values()]) if node else set()
    if isinstance(node, list):
        return set().union(*[_keys(v) for v in node]) if node else set()
    return set()


# 17 -----------------------------------------------------------------------------------------------
def test_telemetry_has_no_text_query_vector_or_secret_and_unsafe_ids_are_dropped():
    bad = row("not an id with spaces", article="a very long label with spaces that is not an article number")
    a, *_ = attempt([row(X1, article="328", distance=0.1), bad], [row(X2, score=0.5)])
    dumped = json.dumps(a, ensure_ascii=False)
    for forbidden in (SECRET_TEXT, QUERY, KEY):
        assert forbidden not in dumped, forbidden
    assert not _keys(a) & {"vector", "embedding", "payload", "query", "text", "excerpt", "source_text"}
    assert a["dense"]["candidates"][1]["chunk_id"] is None and a["dense"]["candidates"][1]["article_number"] is None
    assert len(a["query_sha256"]) == 64


# 18-22 --------------------------------------------------------------------------------------------
def test_observing_changes_neither_the_rows_nor_the_fused_result_nor_the_db_calls():
    dense, lexical = [row(X1, distance=0.1), row(T328)], [row(T328, score=0.2)]
    snapshot = copy.deepcopy((dense, lexical))
    repo_a, _, _, ret_a = harness(dense, lexical, observe=True)
    repo_b, _, _, ret_b = harness(copy.deepcopy(dense), copy.deepcopy(lexical), observe=False)
    out_a, out_b = ret_a.retrieve(QUERY), ret_b.retrieve(QUERY)
    assert [c.model_dump() for c in out_a] == [c.model_dump() for c in out_b]
    assert (dense, lexical) == snapshot                                    # rows untouched
    assert repo_a.calls == repo_b.calls == ["search", "lexical_search"]    # no extra DB method call


def test_limits_stay_read_only_and_capped_with_the_observer_on():
    repo, proxy, diag, _ = harness([row(X1)], max_calls=1)
    proxy.search(None)
    with pytest.raises(live.LiveStop, match="database_call_cap"):
        proxy.lexical_search(None, "q", 40)
    with pytest.raises(live.LiveStop, match="repository_write_forbidden"):
        proxy.stage(None)
    assert repo.calls == ["search"] and proxy.calls == {"search": 1}


def test_a_failing_observer_never_breaks_the_pipeline_and_the_result_is_identical():
    class Broken(rd.RetrievalObserver):
        def record_branch(self, *_a):
            raise ValueError("diagnostic bug")

        def record_fused(self, *_a):
            raise ValueError("diagnostic bug")

        def record_expansion(self, *_a):
            raise ValueError("diagnostic bug")

    repo, _, diag, retrieval = harness([row(X1), row(T328)], [row(X2)])
    diag.retrieval = Broken(NS, TARGETS)
    plain = harness([row(X1), row(T328)], [row(X2)], observe=False)[3].retrieve(QUERY)
    out = retrieval.retrieve(QUERY)
    retrieval.expand(out[:5])
    assert [c.model_dump() for c in out] == [c.model_dump() for c in plain]


def test_a_review_makes_the_same_gemini_requests_with_or_without_the_observer(monkeypatch):
    results = []
    for observe in (False, True):
        monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
        ledger = Ledger(BIG)
        pipeline = pipeline_for(FakeGemini(query_issues=["deposit"], query_queries=[GOOD_Q1]), ledger)
        pipeline.diagnostics.retrieval = rd.RetrievalObserver(NS, TARGETS) if observe else None
        pipeline.live_retrieval = live.TimedRetrieval(ServiceLike(), pipeline.diagnostics)
        session = live.run_session(cases("P3-C05", tier=2), tier=2, pipeline=pipeline, ledger=ledger)
        results.append((ledger.operations, ledger.requests, session["verdict"], session["cases"][0]["status"], session))
    assert results[0][:4] == results[1][:4]
    diag = results[1][4]["cases"][0]["retrieval_diagnostics"]
    assert len(diag["attempts"]) == 1 and diag["report_attempts"][0]["retrieved_candidate_count"] >= 1
    assert "source_checked_context_count" in diag["report_attempts"][0]
    assert results[0][4]["cases"][0]["retrieval_diagnostics"]["attempts"] == []
    assert SECRET_TEXT not in json.dumps(results[1][4], ensure_ascii=False) and GOOD_Q1 not in json.dumps(diag)


class ServiceLike:
    """Stands in for the retrieval service in a whole review (the contexts come from the live-runner fixtures)."""

    def __init__(self):
        from app.tests.ai.test_phase3_live_runner import FakeRetrieval, deposit_context

        self.inner = FakeRetrieval([deposit_context()])

    def retrieve(self, query):
        return self.inner.retrieve(query)

    def expand(self, candidates):
        return self.inner.expand(candidates)


# 23 -----------------------------------------------------------------------------------------------
def test_the_same_chunk_id_in_another_namespace_is_never_credited_to_the_target():
    obs = rd.RetrievalObserver(NS, {rd.TARGET_328: {"namespace_id": "ns-B", "chunk_id": T328}})
    obs.begin("C", "q")
    obs.record_branch("search", [row(T328)])
    assert obs.export("C")[0]["targets"][rd.TARGET_328] == {"status": rd.INCONCLUSIVE, "reason": "namespace_mismatch"}
    other = RetrievedCandidate(namespace_id="ns-B", chunk_id=T328, document_id="d", source_sha256="a" * 64, scope_id="s",
                               scope_category="document", amendment_roles=[], branch_ranks={"dense": 1}, rrf_score=1 / 61)
    obs2 = rd.RetrievalObserver(NS, TARGETS)
    obs2.begin("C", "q")
    obs2.record_fused([other])
    e = obs2.export("C")[0]
    assert e["fused"]["candidates"][0]["namespace_matches"] is False
    assert e["targets"][rd.TARGET_328]["fused"]["status"] == rd.NOT_RETURNED_WITHIN_K


# 24 -----------------------------------------------------------------------------------------------
def _span(block):
    return {"block_index": block, "start": block * 100, "end": block * 100 + 90}


def _ref(chunk, block, text, doc="doc"):
    return MvpReferenceContext(namespace_id=NS, chunk_id=chunk, document_id=doc, source_sha256="b" * 64,
                               scope_id="main", source_span=_span(block), excerpt=text)


def test_oracle_replay_with_the_deposit_article_in_the_pool_selects_it_and_without_it_keeps_the_old_behaviour():
    deposit = [
        _ref("c328", 1, "1. Đặt cọc là việc một bên giao cho bên kia một khoản tiền để bảo đảm thực hiện hợp đồng."),
        _ref("c328", 2, "2. Khi hợp đồng được thực hiện thì tài sản đặt cọc được trả lại hoặc được trừ để thực hiện nghĩa vụ trả tiền."),
    ]
    other = [_ref("cx", 5, "Bên cho thuê có quyền yêu cầu bên thuê bồi thường thiệt hại do làm hư hỏng tài sản thuê.")]

    def pick(pool):
        return mvp_module._select_reasoning_references([(QUERY, r) for r in pool], pool)

    with_328 = pick(deposit + other)
    assert with_328[0].chunk_id == "c328" and with_328[0].source_span.block_index == 2   # the deposit rule is read first
    without = pick(other)
    assert {r.chunk_id for r in without} == {"cx"}                          # what the live run did without 328


# the observer's contract with the runner ------------------------------------------------------------
def test_targets_resolve_to_full_manifest_ids_or_fail_closed(tmp_path):
    items = [{"chunk_id": "e" * 64, "document_id": d, "article_number": a, "clause_number": c, "point_label": p,
              "chunk_type": "article" if c is None else ("point" if p else "clause")}
             for _, d, a, c, p in rd.TARGET_REFS]
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"manifest": {"items": items}}), encoding="utf-8")
    targets = rd.resolve_targets(path, NS)
    assert set(targets) == {t[0] for t in rd.TARGET_REFS} and all(len(t["chunk_id"]) == 64 for t in targets.values())
    path.write_text(json.dumps({"manifest": {"items": items + [items[0]]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="diagnostic_target_not_unique"):
        rd.resolve_targets(path, NS)
