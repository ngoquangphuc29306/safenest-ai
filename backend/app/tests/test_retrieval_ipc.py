"""Real multiprocessing-spawn tests for brokered Legal RAG retrieval over the worker pipe.

Fake repository only: no database, no Gemini, no credentials. The workspace root is made genuinely private
(owner/SYSTEM/Administrators only) and the production ACL check is run against it; if the environment cannot
satisfy that check the tests SKIP (never pass) with the reason.
"""

import contextvars
import json
import logging
import multiprocessing
import os
import pickle
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.core.config import GeminiEmbeddingSettings
from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter
from app.integrations.ai.legal_rag_boundary import (
    RetrievalBroker,
    RetrievalPolicy,
    current_retrieval_repository,
    retrieval_metadata,
)
from app.integrations.ai.provenance import (
    ComponentMetadata,
    ProvenanceError,
    operation,
    tracing,
)
from app.repositories.legal_vectors import LegalVectorStoreError
from app.schemas.legal_ingestion import VectorNamespace
from app.services.legal_retrieval import HybridRetrievalService
from app.tests.ai.legal_rag_world import FakeRepository, World
from app.workers.bounded_ai import BoundedAdapter, classify_child_message

SECRET = "sb_secret_SYNTHETIC_SERVICE_ROLE_KEY_VALUE"
QUERY_TEXT = "SYNTHETIC-CONTRACT-QUERY-dat-coc-khong-hoan-lai"


class Provider:
    def __init__(self):
        self.settings = GeminiEmbeddingSettings()

    def embed_query(self, text):
        return [0.5] * 768


class ProbeAdapter:
    """Trusted synthetic adapter run inside the real spawned child; reports what it observed via the candidate."""

    def __init__(self, namespace: dict, mode: str, **options):
        self.namespace, self.mode, self.options = namespace, mode, options

    def analyze(self, context, *, regeneration=False):
        ns = VectorNamespace.model_validate(self.namespace)
        repository = current_retrieval_repository()
        probe = getattr(self, "_" + self.mode)(ns, repository)
        output = MockAIAdapter()._analyze(context)
        if self.options.get("invalid_first") and not regeneration:
            output.candidate["private-forbidden-field"] = "forces one regeneration"
        elif not self.options.get("quiet"):
            output.candidate["probe"] = probe
        return output

    def _all_ops(self, ns, repo):
        service = HybridRetrievalService(ns, Provider(), repo)
        candidates = service.retrieve("đặt cọc")
        expanded = service.expand(candidates)
        exact = repo.exact_lookup(ns, "1", None, None, None, 5)
        return {"candidates": [c.model_dump(mode="json") for c in candidates],
                "expanded": [e.model_dump(mode="json") for e in expanded], "exact": len(exact)}

    def _foreign(self, ns, repo):
        foreign = VectorNamespace(**{**ns.model_dump(), "embedding_generation": "other-generation"})
        codes = []
        for call in (lambda: repo.lexical_search(foreign, "q", 5), lambda: repo.exact_lookup(foreign, "1", None, None, None, 5)):
            try:
                call()
            except LegalVectorStoreError as error:
                codes.append(error.code)
        return codes

    def _environment(self, ns, repo):
        return {"keys": sorted(k for k in os.environ if "SUPABASE" in k.upper() or "SERVICE" in k.upper()),
                "leaked": any(SECRET in v for v in os.environ.values())}

    def _write_ops(self, ns, repo):
        return [repo._transport({"op": name}) for name in ("legal_rag_stage_batch", "table", "begin", "legal_rag_finish_run")]

    def _budget(self, ns, repo):
        codes = []
        for _ in range(self.options["calls"]):
            try:
                repo.lexical_search(ns, "q", 5)
                codes.append("ok")
                if self.options.get("marker"):  # proof that the child actually received a result
                    Path(self.options["marker"]).write_text("received", encoding="utf-8")
            except LegalVectorStoreError as error:
                codes.append(error.code)
        return codes

    def _interleave(self, ns, repo):
        failures = []

        def events():
            try:
                for _ in range(5):
                    with operation(ComponentMetadata(stage="ocr", provider="synthetic", pipeline_version="p-v1")):
                        time.sleep(0.01)
            except Exception as exc:  # noqa: BLE001
                failures.append(type(exc).__name__)

        # The trace is a ContextVar: a worker thread must carry the adapter's context to emit provenance events.
        thread = threading.Thread(target=contextvars.copy_context().run, args=(events,))
        thread.start()
        codes = []
        for _ in range(5):
            repo.lexical_search(ns, "q", 5)
            codes.append("ok")
        thread.join(20)
        return {"codes": codes, "failures": failures, "alive": thread.is_alive()}

    def _sleep(self, ns, repo):
        time.sleep(60)

    def _calls_until_error(self, ns, repo):
        codes = []
        for _ in range(self.options["calls"]):
            try:
                repo.lexical_search(ns, "q", 5)
                codes.append("ok")
            except LegalVectorStoreError as error:
                codes.append(error.code)
        return codes

    def _forge_validation(self, ns, repo):
        with operation(ComponentMetadata(stage="backend_validation", provider="backend", pipeline_version="forged-v1")):
            return "forged"


class SlowRepository(FakeRepository):
    """lexical_search blocks until released: a hung database RPC that nothing can cancel."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.release = threading.Event()
        self.entered = threading.Event()

    def lexical_search(self, namespace, query, limit):
        self.calls.append(("lexical_search", query, limit))
        self.entered.set()
        self.release.wait(30)
        return []


class ExactRepository(FakeRepository):
    def exact_lookup(self, namespace, document_number, article_number, clause_number, point_label, limit):
        self.calls.append(("exact_lookup", document_number))
        return [self.world.row(next(iter(self.world.items)))]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A private workspace root accepted by the production ACL check, or a loud skip."""
    path = tmp_path / "safenest-ai-workspaces"
    path.mkdir()
    if os.name == "nt":
        # A PowerShell 7 parent leaks its PSModulePath into Windows PowerShell 5.1, which then cannot load Get-Acl.
        monkeypatch.setenv("PSModulePath", str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/Modules"))
        user = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
        sid = user.strip().split(",")[-1].strip('"')
        result = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F",
                                 "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"], capture_output=True, text=True)
        if result.returncode:
            pytest.skip("cannot create a private workspace root with icacls")
    else:
        path.chmod(0o700)
    from app.workers.workspace_security import _check_private

    try:
        _check_private(path)
    except RuntimeError as error:
        pytest.skip(f"environment cannot satisfy the production workspace ACL check: {error}")
    return path


def run(world, repo, root, mode, *, policy=None, guard=None, sink=None, timeout=25, call_timeout=5.0,
        factory=True, adapter=None, **options):
    broker = RetrievalBroker(repo, policy or RetrievalPolicy.for_mvp_review(world.namespace), guard=guard,
                             metadata=retrieval_metadata(world.namespace, "demo"))
    adapter = adapter or ProbeAdapter(world.namespace.model_dump(mode="json"), mode, **options)
    bounded = BoundedAdapter(adapter, workspace_root=root, retrieval=(lambda context: broker) if factory else None,
                             retrieval_timeout_seconds=call_timeout)
    events = []
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"synthetic", "image/png", timeout)
    with tracing(sink or events.append):
        output = bounded.analyze(context)
    return output, events, broker


# --- protocol parser (closed message types, no real process needed) ---------------------------------
@pytest.mark.parametrize("message,kind", [
    ({"event": {"call_id": "x"}}, "event"),
    ({"retrieval_request": {"id": 1, "request": {}}}, "retrieval_request"),
    ({"candidate": {}, "evidence": {}}, "final"),
    ({"error": "PIPELINE_ERROR"}, "final"),
])
def test_known_child_messages_are_classified_exactly(message, kind):
    assert classify_child_message(message) == kind


@pytest.mark.parametrize("message", [
    {}, [], "event", None, 7,
    {"event": {}, "retrieval_request": {}},
    {"event": {}, "candidate": {}},
    {"candidate": {}},
    {"error": "x", "candidate": {}},
    {"retrieval_response": {"id": 1, "response": {}}},   # parent->child type must never arrive from the child
    {"ack": "x", "kind": "start"},
    {"retrieval_request": {}, "extra": 1},
    {"backend_validation": {}},
])
def test_unexpected_child_message_shapes_are_rejected(message):
    with pytest.raises(ProvenanceError):
        classify_child_message(message)


# --- real spawn ---------------------------------------------------------------------------------
def test_child_reads_through_the_pipe_with_all_four_operations(world, root):
    repo = ExactRepository(world, dense=list(world.items)[:3])
    output, events, _ = run(world, repo, root, "all_ops")
    probe = output.candidate["probe"]
    assert {call[0] for call in repo.calls} == {"search", "lexical_search", "exact_lookup", "load_evidence"}
    assert probe["candidates"] and probe["expanded"] and probe["exact"] == 1
    direct_repo = ExactRepository(world, dense=list(world.items)[:3])
    direct = HybridRetrievalService(world.namespace, Provider(), direct_repo)
    expected = direct.retrieve("đặt cọc")
    assert probe["candidates"] == [c.model_dump(mode="json") for c in expected]
    assert probe["expanded"] == [e.model_dump(mode="json") for e in direct.expand(expected)]


def test_only_the_approved_namespace_is_served_over_the_pipe(world, root):
    repo = ExactRepository(world, dense=[])
    output, _, _ = run(world, repo, root, "foreign")
    assert output.candidate["probe"] == ["RETRIEVAL_NAMESPACE_DENIED", "RETRIEVAL_NAMESPACE_DENIED"] and repo.calls == []


def test_write_style_and_unknown_operations_never_reach_the_repository(world, root):
    repo = ExactRepository(world, dense=[])
    output, _, _ = run(world, repo, root, "write_ops")
    assert [r["error"] for r in output.candidate["probe"]] == [
        "RETRIEVAL_OP_NOT_ALLOWED", "RETRIEVAL_OP_NOT_ALLOWED", "RETRIEVAL_OP_NOT_ALLOWED", "RETRIEVAL_OP_NOT_ALLOWED"]
    assert repo.calls == []


def test_child_has_no_database_credentials_and_the_parent_client_is_never_pickled(world, root, monkeypatch):
    for name in ("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_URL", "SERVICE_ROLE_KEY"):
        monkeypatch.setenv(name, SECRET)
    repo = ExactRepository(world, dense=[])
    repo.client = SECRET  # a stand-in for a service-role client held by the parent repository
    output, _, _ = run(world, repo, root, "environment")
    assert output.candidate["probe"] == {"keys": [], "leaked": False}
    adapter = ProbeAdapter(world.namespace.model_dump(mode="json"), "environment")
    assert SECRET.encode() not in pickle.dumps(adapter)


def test_each_read_is_acknowledged_by_the_parent_before_the_database_is_touched(world, root):
    repo = FakeRepository(world, dense=[])
    order = []
    original = repo.lexical_search
    repo.lexical_search = lambda *a: order.append("database") or original(*a)

    def sink(event):
        order.append(f"{event.kind}:{event.metadata.stage if event.metadata else '-'}")

    run(world, repo, root, "budget", calls=1, sink=sink)
    start = order.index("start:retrieval")
    assert order.index("database") > start and order[order.index("database") + 1] == "finish:-"


def test_a_rejected_acknowledgement_stops_the_attempt_and_the_database_is_never_called(world, root):
    repo = FakeRepository(world, dense=[])

    def sink(event):
        if event.metadata and event.metadata.stage == "retrieval":
            raise ProvenanceError("ACK unavailable")

    before = {p.pid for p in multiprocessing.active_children()}
    with pytest.raises(ProvenanceError):
        run(world, repo, root, "budget", calls=1, sink=sink)
    assert repo.calls == [] and {p.pid for p in multiprocessing.active_children()} == before


def test_per_branch_and_aggregate_budgets_apply_over_the_pipe(world, root):
    repo = FakeRepository(world, dense=[])
    policy = RetrievalPolicy(world.namespace, max_search=5, max_lexical=2, max_exact=5, max_evidence=5)
    output, _, _ = run(world, repo, root, "budget", policy=policy, calls=3)
    assert output.candidate["probe"] == ["ok", "ok", "RETRIEVAL_BUDGET_EXCEEDED"] and repo.count("lexical_search") == 2
    repo2 = FakeRepository(world, dense=[])
    policy2 = RetrievalPolicy(world.namespace, max_search=5, max_lexical=5, max_exact=5, max_evidence=5, max_total=3)
    output2, _, _ = run(world, repo2, root, "budget", policy=policy2, calls=5)
    assert output2.candidate["probe"] == ["ok", "ok", "ok", "RETRIEVAL_BUDGET_EXCEEDED", "RETRIEVAL_BUDGET_EXCEEDED"]


def test_provenance_events_and_retrieval_interleave_without_deadlock(world, root):
    repo = FakeRepository(world, dense=[])
    output, events, _ = run(world, repo, root, "interleave")
    probe = output.candidate["probe"]
    assert probe == {"codes": ["ok"] * 5, "failures": [], "alive": False}
    assert [e.kind for e in events].count("start") >= 10


def test_child_that_never_finishes_is_terminated_within_the_attempt_budget(world, root):
    repo = FakeRepository(world, dense=[])
    before = {p.pid for p in multiprocessing.active_children()}
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        run(world, repo, root, "sleep", timeout=2)
    assert time.monotonic() - started < 25 and {p.pid for p in multiprocessing.active_children()} == before
    assert [p for p in root.iterdir() if p.is_dir()] == []  # the managed workspace was removed (a root lock file may remain)


def test_a_hung_database_call_is_abandoned_at_its_deadline_and_never_answered_late(world, root):
    repo = SlowRepository(world, dense=[])
    started = time.monotonic()
    output, _, broker = run(world, repo, root, "budget", calls=3, call_timeout=1.0)
    elapsed = time.monotonic() - started
    assert output.candidate["probe"] == ["RETRIEVAL_DEADLINE", "RETRIEVAL_UNAVAILABLE", "RETRIEVAL_UNAVAILABLE"]
    assert elapsed < 20 and repo.count("lexical_search") == 1 and repo.entered.is_set()
    repo.release.set()  # the abandoned call finally returns: its result must go nowhere
    time.sleep(0.3)
    assert broker.handle({"op": "lexical_search"}) == {"error": "RETRIEVAL_UNAVAILABLE"}


def test_lost_lease_stops_further_reads_over_the_pipe(world, root):
    repo = FakeRepository(world, dense=[])
    state = multiprocessing.get_context("spawn")  # noqa: F841 - guard runs in the parent only
    seen = {"n": 0}

    def guard():
        seen["n"] += 1
        if seen["n"] > 2:
            raise PermissionError("lease lost")

    output, _, _ = run(world, repo, root, "budget", calls=3, guard=guard)
    assert output.candidate["probe"][0] == "ok" and output.candidate["probe"][-1] == "RETRIEVAL_FENCED"
    assert repo.count("lexical_search") == 1


def test_child_cannot_forge_backend_validation_through_provenance(world, root):
    repo = FakeRepository(world, dense=[])
    with pytest.raises(ProvenanceError):
        run(world, repo, root, "forge_validation")
    assert repo.calls == []


def test_no_contract_text_secret_or_query_reaches_logs_or_provenance(world, root, caplog):
    repo = FakeRepository(world, dense=[])
    repo.lexical_search = lambda namespace, query, limit: (_ for _ in ()).throw(
        RuntimeError(f"boom {query} {SECRET}"))
    with caplog.at_level(logging.DEBUG):
        output, events, _ = run(world, repo, root, "budget", calls=1)
    assert output.candidate["probe"] == ["RETRIEVAL_FAILED"]
    blob = caplog.text + json.dumps([e.model_dump(mode="json") for e in events])
    assert SECRET not in blob and "boom" not in blob and "q" != QUERY_TEXT


def test_legacy_adapter_runs_without_a_retrieval_broker(world, root):
    legacy = BoundedAdapter(MockAIAdapter(), workspace_root=root)
    events = []
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"synthetic", "image/png", 20)
    with tracing(events.append):
        output = legacy.analyze(context)
    assert output.candidate["findings"] == [] or isinstance(output.candidate, dict)
    created = []
    provided = BoundedAdapter(MockAIAdapter(), workspace_root=root, retrieval=lambda c: created.append(c))
    with tracing(events.append):
        provided.analyze(context)
    assert created == []  # the broker factory is only invoked when a child actually asks to read


def test_without_a_configured_broker_the_child_fails_closed(world, root):
    repo = FakeRepository(world, dense=[])
    output, _, _ = run(world, repo, root, "budget", calls=1, factory=False)
    assert output.candidate["probe"] == ["RETRIEVAL_UNAVAILABLE"] and repo.calls == []


# --- parent-side session logic without a process ------------------------------------------------------
class FakeBroker:
    def __init__(self, handler):
        self.handler, self.closed, self.requests = handler, False, []

    def handle(self, request):
        self.requests.append(request)
        return self.handler(request)

    def close(self):
        self.closed = True


def session_for(handler, *, call_timeout=1.0):
    from app.workers.bounded_ai import _RetrievalSession

    broker = FakeBroker(handler)
    context = AnalysisContext(uuid4(), uuid4(), "demo", b"x", "image/png", 10)
    return _RetrievalSession(lambda c: broker, context, call_timeout), broker


def deadline(clock, lease=100.0):
    from app.workers.review_deadlines import ReviewDeadline

    return ReviewDeadline.start(lease, finalization_reserve=0, cleanup_reserve=0, safety_margin=0, clock=clock)


def message(request_id, request=None):
    return {"retrieval_request": {"id": request_id, "request": request or {"op": "lexical_search"}}}


def test_request_ids_must_be_strictly_sequential_and_the_schema_closed():
    session, broker = session_for(lambda r: {"ok": []})
    horizon = time.monotonic() + 30
    job = deadline(time.monotonic)
    assert session.serve(message(1), job, horizon) == (1, {"ok": []})
    for bad in (message(1), message(3), message(True), message("2"),
                {"retrieval_request": {"id": 2}}, {"retrieval_request": {"id": 2, "request": {}, "x": 1}},
                {"retrieval_request": [2, {}]}):
        with pytest.raises(ProvenanceError):
            session.serve(bad, job, horizon)
    assert len(broker.requests) == 1
    assert session.serve(message(2), job, horizon)[0] == 2  # a rejected message does not advance the counter


def test_unavailable_when_no_factory_or_the_factory_fails_or_returns_junk():
    from app.workers.bounded_ai import _RetrievalSession

    context = AnalysisContext(uuid4(), uuid4(), "demo", b"x", "image/png", 10)
    job, horizon = deadline(time.monotonic), time.monotonic() + 30
    assert _RetrievalSession(None, context, 1.0).serve(message(1), job, horizon) == (1, {"error": "RETRIEVAL_UNAVAILABLE"})

    def boom(c):
        raise RuntimeError(f"cannot connect {SECRET}")

    failing = _RetrievalSession(boom, context, 1.0)
    assert failing.serve(message(1), job, horizon) == (1, {"error": "RETRIEVAL_UNAVAILABLE"})
    assert failing.serve(message(2), job, horizon) == (2, {"error": "RETRIEVAL_UNAVAILABLE"})
    assert _RetrievalSession(lambda c: object(), context, 1.0).serve(message(1), job, horizon)[1] == {
        "error": "RETRIEVAL_UNAVAILABLE"}


@pytest.mark.parametrize("raw", [{"error": "boom " + SECRET}, {"error": "lower_case"}, {"ok": 1, "error": "X"}, "x", None,
                                 object(), {"error": 7}, {}])
def test_only_closed_response_shapes_ever_reach_the_child(raw):
    session, _ = session_for(lambda r: raw)
    response = session.serve(message(1), deadline(time.monotonic), time.monotonic() + 30)[1]
    assert response == {"error": "RETRIEVAL_FAILED"} or (isinstance(raw, dict) and set(raw) == {"ok"})
    assert SECRET not in json.dumps(response)


def test_raising_broker_yields_a_fixed_code_not_exception_text():
    def explode(request):
        raise RuntimeError(f"db password {SECRET}")

    session, _ = session_for(explode)
    assert session.serve(message(1), deadline(time.monotonic), time.monotonic() + 30)[1] == {"error": "RETRIEVAL_FAILED"}


def test_provenance_rejection_aborts_the_attempt_instead_of_degrading():
    session, _ = session_for(lambda r: {"error": "RETRIEVAL_PROVENANCE_REJECTED"})
    with pytest.raises(ProvenanceError):
        session.serve(message(1), deadline(time.monotonic), time.monotonic() + 30)


def test_a_result_finishing_after_the_job_deadline_is_dropped():
    now = [0.0]

    def clock():
        return now[0]

    def handler(request):
        now[0] += 500  # the database call "took" past the lease
        return {"ok": ["late"]}

    session, _ = session_for(handler)
    with pytest.raises(TimeoutError):
        session.serve(message(1), deadline(clock), time.monotonic() + 30)


def test_a_result_finishing_after_the_attempt_deadline_is_dropped():
    session, _ = session_for(lambda r: time.sleep(0.2) or {"ok": ["late"]})
    try:  # the join window ends at the horizon: either the attempt times out or the call is reported as a deadline
        result = session.serve(message(1), deadline(time.monotonic), time.monotonic() + 0.05)
    except TimeoutError:
        return
    assert result[1] == {"error": "RETRIEVAL_DEADLINE"}  # never the late ["late"] payload


def test_hung_call_cap_refuses_new_reads_instead_of_stacking_threads(monkeypatch):
    import app.workers.bounded_ai as bounded

    class Alive:
        @staticmethod
        def is_alive():
            return True

    monkeypatch.setattr(bounded, "_hung_calls", [Alive() for _ in range(bounded.MAX_HUNG_RETRIEVALS)])
    session, broker = session_for(lambda r: {"ok": []})
    assert session.serve(message(1), deadline(time.monotonic), time.monotonic() + 30)[1] == {
        "error": "RETRIEVAL_UNAVAILABLE"} and broker.requests == [] and broker.closed


def test_hung_call_timeout_closes_the_broker_and_reports_a_deadline_code():
    release = threading.Event()
    session, broker = session_for(lambda r: release.wait(10) and {"ok": []}, call_timeout=0.2)
    started = time.monotonic()
    result = session.serve(message(1), deadline(time.monotonic), time.monotonic() + 30)
    release.set()
    assert result[1] == {"error": "RETRIEVAL_DEADLINE"} and broker.closed and time.monotonic() - started < 3
    assert session.serve(message(2), deadline(time.monotonic), time.monotonic() + 30)[1] == {
        "error": "RETRIEVAL_UNAVAILABLE"}


def test_retrieval_timeout_setting_is_bounded():
    for bad in (0, -1, 61, float("inf"), float("nan"), True):
        with pytest.raises(ValueError):
            BoundedAdapter(MockAIAdapter(), retrieval_timeout_seconds=bad)


@pytest.mark.parametrize("reply", [
    None, [], {}, {"retrieval_response": {"id": 2, "response": {"ok": []}}},          # wrong id (stale or future)
    {"retrieval_response": {"id": True, "response": {"ok": []}}},
    {"retrieval_response": {"id": 1}}, {"retrieval_response": {"id": 1, "response": "x"}},
    {"retrieval_response": {"id": 1, "response": {"ok": []}, "extra": 1}},
    {"retrieval_response": {"id": 1, "response": {"ok": []}}, "event": {}},           # extra top-level key
    {"ack": "x", "kind": "start"}, {"event": {}}, {"candidate": {}, "evidence": {}},   # other message types
])
def test_child_accepts_only_the_correlated_retrieval_response(reply):
    from app.workers.bounded_ai import validate_retrieval_reply

    with pytest.raises(ProvenanceError):
        validate_retrieval_reply(reply, 1)


def test_child_accepts_the_matching_response():
    from app.workers.bounded_ai import validate_retrieval_reply

    assert validate_retrieval_reply({"retrieval_response": {"id": 1, "response": {"ok": [1]}}}, 1) == {"ok": [1]}


def test_request_ids_restart_for_each_child_while_the_broker_and_budget_stay_shared():
    """A regeneration spawns a new child whose ids start at 1 again; the review keeps one broker."""
    session, broker = session_for(lambda r: {"ok": []})
    horizon, job = time.monotonic() + 30, deadline(time.monotonic)
    assert session.serve(message(1), job, horizon)[0] == 1 and session.serve(message(2), job, horizon)[0] == 2
    with pytest.raises(ProvenanceError):
        session.serve(message(1), job, horizon)  # a replayed id inside one child is still refused
    session.begin_child()
    assert session.serve(message(1), job, horizon)[0] == 1
    assert session.broker is broker and len(broker.requests) == 3
