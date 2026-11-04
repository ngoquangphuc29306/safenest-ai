"""Runner telemetry (timings, reference identity, pairing, rejection cause) observes the run and never
changes it: same requests, same budget, same read-only limits, same PASS/FAIL, no text, no secrets."""

from __future__ import annotations

import json
import time

import httpx
import pytest

from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.mvp_contract_review import MvpReferenceContext
from app.services import mvp_contract_review as mvp_module
from app.tests.ai.test_phase3_live_runner import (
    BIG,
    GOOD_Q1,
    KEY,
    FakeGemini,
    FakeRetrieval,
    Ledger,
    cases,
    live,
    pipeline_for,
)
from app.tests.ai.test_retrieval_malformed_context import _context, _fragment

LEAD = "2. Bên cho thuê nhà ở có các quyền sau đây:"
POINT = "d) Bên thuê được hoàn trả tiền đặt cọc khi kết thúc hợp đồng;"
CLAUSE_TEXT_FRAGMENT = "Hoàn trả tiền đặt cọc"


def texts_context(texts):
    return _context([_fragment(text=t, source_span={"block_index": i, "start": i * 100,
                                                    "end": i * 100 + len(t)}) for i, t in enumerate(texts)])


def list_context():
    return texts_context(["Điều 18. Quyền", LEAD, "a) giữ chỗ;", "b) nhận tiền;", "c) kiểm tra;", POINT])


def plain_context():
    return texts_context(["Tiền đặt cọc được hoàn trả khi kết thúc hợp đồng thuê, sau khi trừ bồi thường.",
                          "Tiền đặt cọc có được hoàn trả đầy đủ khi kết thúc hợp đồng không."])


def run_c05(monkeypatch, inner, *, timed=True, sdk=None):
    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    ledger = Ledger(BIG)
    pipeline = pipeline_for(sdk or FakeGemini(query_issues=["deposit"], query_queries=[GOOD_Q1]), ledger)
    pipeline.live_retrieval = live.TimedRetrieval(inner, pipeline.diagnostics) if timed else inner
    session = live.run_session(cases("P3-C05", tier=2), tier=2, pipeline=pipeline, ledger=ledger)
    return session, ledger, pipeline


class Inner:
    def __init__(self, sleep=0.0):
        self.sleep, self.calls = sleep, []

    def _do(self, name):
        self.calls.append(name)
        time.sleep(self.sleep)
        return []

    def search(self, *_a, **_k):
        return self._do("search")

    def lexical_search(self, *_a, **_k):
        return self._do("lexical_search")

    def load_evidence(self, *_a, **_k):
        return self._do("load_evidence")

    def preflight(self):
        return self._do("preflight")

    def stage(self, *_a):          # a write: must never be reachable
        self.calls.append("WRITE")


# ---- repository timings ---------------------------------------------------------------------------

def test_a_timing_appears_for_each_repository_method_that_was_called_and_for_no_other():
    diag = live.Diagnostics()
    proxy = live.ReadOnlyRepository(Inner(sleep=0.05), on_timing=diag.record_db)
    proxy.search(None)
    proxy.preflight()
    assert [t["method"] for t in diag.db_timings] == ["search", "preflight"]
    assert all(t["outcome"] == "ok" and t["elapsed_ms"] >= 40 for t in diag.db_timings)
    assert proxy.calls == {"search": 1, "preflight": 1}               # counts unchanged by the timing
    assert "lexical_search" not in {t["method"] for t in diag.db_timings}   # no invented timing


@pytest.mark.parametrize("exc", [LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED"), TimeoutError("t"),
                                 httpx.ReadTimeout("x"), ValueError("bad")])
def test_exceptions_pass_through_the_timed_proxy_unchanged_and_are_timed_as_errors(exc):
    class Failing(Inner):
        def search(self, *_a, **_k):
            raise exc

    diag = live.Diagnostics()
    proxy = live.ReadOnlyRepository(Failing(), on_timing=diag.record_db)
    with pytest.raises(type(exc)) as raised:
        proxy.search(None)
    assert raised.value is exc                                          # the very same object
    assert [(t["method"], t["outcome"]) for t in diag.db_timings] == [("search", "error")]


def test_read_only_and_call_cap_limits_are_unchanged_by_the_timing():
    inner, diag, exceeded = Inner(), live.Diagnostics(), []
    proxy = live.ReadOnlyRepository(inner, max_calls=2, on_exceeded=lambda: exceeded.append(1),
                                    on_timing=diag.record_db)
    proxy.search(None)
    proxy.lexical_search(None)
    with pytest.raises(live.LiveStop, match="database_call_cap"):
        proxy.search(None)
    with pytest.raises(live.LiveStop, match="repository_write_forbidden"):
        proxy.stage(None)
    assert inner.calls == ["search", "lexical_search"] and exceeded == [1]   # nothing extra reached the inner
    assert len(diag.db_timings) == 2                                   # blocked calls are not timed


# ---- retrieval stage timings ----------------------------------------------------------------------

def test_stage_timings_are_recorded_for_retrieve_and_expand_and_do_not_change_the_result(monkeypatch):
    plain = FakeRetrieval([plain_context()])
    wrapped = FakeRetrieval([plain_context()])
    base, _, _ = run_c05(monkeypatch, plain, timed=False)
    timed, _, pipeline = run_c05(monkeypatch, wrapped, timed=True)
    assert [s["stage"] for s in pipeline.diagnostics.stage_timings] == ["retrieve", "expand"]
    assert all(s["outcome"] == "ok" and s["case"] == "P3-C05" for s in pipeline.diagnostics.stage_timings)
    keys = ("status", "contexts_retrieved", "references_passed_to_selection", "references_in_report",
            "validated_references", "source_checked_references", "query_gate", "review_flags",
            "retrieval_verification", "screening_completeness", "ai_risks")
    assert {k: timed["cases"][0][k] for k in keys} == {k: base["cases"][0][k] for k in keys}
    assert wrapped.queries == plain.queries and timed["verdict"] == base["verdict"]


@pytest.mark.parametrize(("exc", "flag"), [
    (LegalVectorStoreError("DATABASE_RETRY_EXHAUSTED"), "RETRIEVAL_SERVICE_UNAVAILABLE"),
    (httpx.ReadTimeout("x"), "RETRIEVAL_SERVICE_UNAVAILABLE"),
    (ValueError("bad row"), "RETRIEVAL_DATA_INVALID"),
])
def test_retrieval_errors_are_still_classified_and_the_stage_is_timed_as_an_error(monkeypatch, exc, flag):
    class Failing(FakeRetrieval):
        def retrieve(self, query):
            raise exc

    session, _, pipeline = run_c05(monkeypatch, Failing([]))
    assert flag in session["cases"][0]["review_flags"]
    assert session["cases"][0]["screening_completeness"] == "COMPLETE"      # contract-only report intact
    assert [(s["stage"], s["outcome"]) for s in pipeline.diagnostics.stage_timings] == [("retrieve", "error")]


# ---- reference identity and pairing ---------------------------------------------------------------

def sent_refs(*specs):
    return [MvpReferenceContext(
        namespace_id="ns", chunk_id=chunk, document_id=doc, source_sha256="d" * 64, scope_id="scope",
        source_span={"block_index": block, "start": block * 10, "end": block * 10 + 5}, excerpt=text)
        for chunk, doc, block, text in specs]


def test_recorded_identities_are_exactly_the_references_given_to_the_model():
    refs = sent_refs(("c-1", "91/2015/QH13", 176, LEAD), ("c-1", "91/2015/QH13", 181, POINT))
    seen = []

    class Inner2:
        def generate_selection(self, _clause, _topics, references, **_kwargs):
            seen.append(list(references))
            raise RuntimeError("stop")

    diag = live.Diagnostics()
    recorder = live.RecordingReasoner(Inner2(), diag)
    with pytest.raises(RuntimeError):
        recorder.generate_selection(object(), [], refs)
    record = diag.selections[0]
    assert seen[0] == refs                                              # nothing altered on the way
    assert [(r["document_id"], r["chunk_id"], r["block_index"]) for r in record["reference_identity"]] == [
        (r.document_id, r.chunk_id, r.source_span.block_index) for r in refs]
    assert [r["kind"] for r in record["reference_identity"]] == ["lead_in", "list_item"]
    assert (record["pairs_sent"], record["orphan_points_sent"]) == (1, 0)
    assert set(record["reference_identity"][0]) == {"document_id", "chunk_id", "block_index", "kind"}


def test_block_kinds_and_the_orphan_invariant_are_reported_without_text():
    kinds = live.describe_references(sent_refs(
        ("c", "d", 1, "## Chương II"), ("c", "d", 2, "Bên thuê phải trả tiền thuê đúng hạn."),
        ("c", "d", 3, "d) một mục con;")))
    assert [r["kind"] for r in kinds["reference_identity"]] == ["heading", "paragraph", "list_item"]
    assert kinds["orphan_points_sent"] == 1 and kinds["pairs_sent"] == 0 and kinds["pairing_triggered"] is False
    assert "excerpt" not in json.dumps(kinds) and "Bên thuê" not in json.dumps(kinds)


def test_pairing_is_recorded_when_the_lead_in_is_sent_with_its_point(monkeypatch):
    session, _, _ = run_c05(monkeypatch, FakeRetrieval([list_context()]))
    diag = session["cases"][0]["selection_diagnostics"]
    assert diag["p1_pairing"] == {"triggered": True, "pairs_sent": 1, "orphan_points_sent": 0}
    call = diag["reference_calls"][0]
    assert [(r["block_index"], r["kind"]) for r in call["references"]] == [(1, "lead_in"), (5, "list_item")]
    assert all(r["document_id"] == "test-document" and r["chunk_id"] == "test-chunk" for r in call["references"])


def test_no_pairing_is_recorded_explicitly_when_no_list_item_is_sent(monkeypatch):
    session, _, _ = run_c05(monkeypatch, FakeRetrieval([plain_context()]))
    diag = session["cases"][0]["selection_diagnostics"]
    assert diag["p1_pairing"] == {"triggered": False, "pairs_sent": 0, "orphan_points_sent": 0}
    assert {r["kind"] for r in diag["reference_calls"][0]["references"]} == {"paragraph"}
    tier1 = live.run_session(cases("P3-C02"), tier=1, ledger=Ledger(BIG),
                             pipeline=pipeline_for(FakeGemini(), Ledger(BIG)))
    assert tier1["cases"][0]["selection_diagnostics"]["reference_calls"][0]["references"] == []


# ---- rejection cause ------------------------------------------------------------------------------

def test_the_rejection_branch_is_reported_unavailable_rather_than_guessed():
    run = live.run_session(cases("P3-C01"), tier=1, ledger=Ledger(BIG),
                           pipeline=pipeline_for(FakeGemini(bad_item=("đặt cọc", [])), Ledger(BIG)))
    diag = run["cases"][0]["selection_diagnostics"]
    assert diag["rejection_codes"] == {"quote_unmatched_or_ambiguous": 1}      # the stable code that exists
    assert diag["rejection_branch"] == "UNAVAILABLE"
    clean = live.run_session(cases("P3-C02"), tier=1, ledger=Ledger(BIG),
                             pipeline=pipeline_for(FakeGemini(), Ledger(BIG)))
    assert clean["cases"][0]["selection_diagnostics"]["rejection_branch"] is None


# ---- latency breakdown ----------------------------------------------------------------------------

def test_latency_breakdown_attributes_each_part_and_reports_the_remainder():
    events = [{"operation": op, "latency_ms": ms} for op, ms in (
        ("legal_query_count_tokens", 100), ("legal_query_generation", 900), ("count_tokens", 50),
        ("embedding", 150), ("risk_selection_count_tokens", 20), ("risk_selection_generation", 300))]
    trace = {"db_timings": [{"method": "search", "elapsed_ms": 40, "outcome": "ok"},
                            {"method": "lexical_search", "elapsed_ms": 30, "outcome": "ok"},
                            {"method": "load_evidence", "elapsed_ms": 70, "outcome": "error"}],
             "stage_timings": [{"stage": "retrieve", "elapsed_ms": 400, "outcome": "ok"},
                               {"stage": "expand", "elapsed_ms": 120, "outcome": "ok"}]}
    out = live.latency_breakdown(2200, events, trace)
    assert (out["gemini_query_ms"], out["gemini_selection_ms"], out["embedding_ms"]) == (1000, 320, 200)
    assert (out["retrieve_ms"], out["expand_ms"], out["elapsed_ms"]) == (400, 120, 2200)
    assert out["residual_ms"] == 2200 - (1000 + 320 + 400 + 120)
    assert out["expand_non_db_ms"] == 120 - 70 and out["retrieve_other_ms"] == 400 - 70 - 200
    assert out["db_ms"]["load_evidence"] == {"calls": 1, "total_ms": 70, "max_ms": 70, "errors": 1}
    assert out["local_ranking_selection"].startswith("UNAVAILABLE")
    empty = live.latency_breakdown(100, [], {"db_timings": [], "stage_timings": []})
    assert empty["db_ms"] == {} and empty["retrieve_ms"] == 0 and empty["residual_ms"] == 100


# ---- nothing leaks, nothing changes ---------------------------------------------------------------

def test_telemetry_holds_no_contract_text_no_excerpt_no_query_no_secret(monkeypatch):
    session, _, _ = run_c05(monkeypatch, FakeRetrieval([list_context()]))
    dumped = json.dumps(session, ensure_ascii=False)
    for forbidden in (KEY, CLAUSE_TEXT_FRAGMENT, "Khi hợp đồng kết thúc", LEAD, POINT, GOOD_Q1,
                      "giữ chỗ", "service-role"):
        assert forbidden not in dumped, forbidden
    case = session["cases"][0]
    assert set(case["latency_breakdown_ms"]) >= {"elapsed_ms", "gemini_query_ms", "residual_ms", "db_ms"}


def test_the_run_makes_the_same_requests_and_the_same_verdict_with_or_without_the_timing(monkeypatch):
    one, ledger_one, _ = run_c05(monkeypatch, FakeRetrieval([list_context()]), timed=False)
    two, ledger_two, _ = run_c05(monkeypatch, FakeRetrieval([list_context()]), timed=True)
    assert ledger_one.operations == ledger_two.operations and ledger_one.requests == ledger_two.requests
    assert (one["verdict"], one["reasons"]) == (two["verdict"], two["reasons"])
    assert one["cases"][0]["status"] == two["cases"][0]["status"]


def test_a_failing_diagnostic_never_stops_the_pipeline(monkeypatch):
    class Broken(live.Diagnostics):
        def record_stage(self, *_a, **_k):
            raise ValueError("diagnostic bug")

    monkeypatch.setattr(mvp_module, "validate_expanded_evidence", lambda _item: None)
    ledger = Ledger(BIG)
    pipeline = pipeline_for(FakeGemini(query_issues=["deposit"], query_queries=[GOOD_Q1]), ledger)
    pipeline.diagnostics = Broken()
    pipeline.live_retrieval = live.TimedRetrieval(FakeRetrieval([plain_context()]), pipeline.diagnostics)
    session = live.run_session(cases("P3-C05", tier=2), tier=2, pipeline=pipeline, ledger=ledger)
    assert session["cases"][0]["status"] == live.RETRIEVAL_VERIFIED       # the run itself was unaffected


def test_the_namespace_select_and_database_timings_reach_the_session_database_block():
    diag = live.Diagnostics()
    diag.record_db("preflight", 12, "ok")
    diag.record_db("search", 30, "ok")
    diag.record_db("search", 50, "error")
    summary = live.database_timing_summary(diag.db_timings, namespace_select_ms=7)
    assert summary["search"] == {"calls": 2, "total_ms": 80, "max_ms": 50, "errors": 1}
    assert summary["preflight"]["calls"] == 1 and summary["namespace_select"] == {"calls": 1, "total_ms": 7, "max_ms": 7, "errors": 0}
    assert "lexical_search" not in summary


def test_an_error_the_service_does_not_contain_still_propagates_the_same_way_with_the_timing(monkeypatch):
    """A bare TimeoutError is neither a service nor a data error of the retrieval boundary; it escapes the
    review in both cases, and the runner stops the run (ABORTED). The wrapper changes none of that."""
    class Escaping(FakeRetrieval):
        def retrieve(self, query):
            raise TimeoutError("socket timeout")

    results = []
    for timed in (False, True):
        session, ledger, pipeline = run_c05(monkeypatch, Escaping([]), timed=timed)
        results.append((session["cases"][0]["status"], session["cases"][0]["stop"], ledger.stop_reason))
        if timed:
            assert [(s["stage"], s["outcome"]) for s in pipeline.diagnostics.stage_timings] == [("retrieve", "error")]
    assert results[0] == results[1] == (live.ABORTED, "review_raised_TimeoutError", "review_raised_TimeoutError")
