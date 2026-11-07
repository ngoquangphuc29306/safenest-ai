"""Cancellable local HTTP transport + synthetic SQL outcomes. No remote services."""

import asyncio
import json
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.integrations.ai.provenance import (
    ComponentMetadata,
    MetadataEvent,
    ProvenanceError,
    tracing,
)
from app.integrations.supabase.review_ack import (
    BoundedMetadataRepository,
    LocalAckTarget,
    UnknownAckOutcome,
    _admitted_target,
)
from app.services.review_citations import generate_citation_review
from app.tests.test_review_citation_bridge import SyntheticAdapter, inputs
from app.workers.provenance import ProvenanceRecorder
from app.workers.review_deadlines import ReviewDeadline


def event():
    key = uuid4()
    return MetadataEvent(
        call_id=key,
        operation_id=key,
        kind="start",
        generation_index=0,
        metadata=ComponentMetadata(stage="mock", provider="synthetic", pipeline_version="test-v1"),
    )


def repository(handler, *, clock=None, cap=2, statement_ms=50):
    target = _admitted_target(
        "http://127.0.0.1:12345",
        "SYNTHETIC_LOCAL_KEY",
        "safenest_mvp_validation_" + "a" * 32,
        statement_ms,
    )
    deadline = ReviewDeadline.start(
        180, finalization_reserve=10, cleanup_reserve=15, safety_margin=5, clock=clock
    )
    return BoundedMetadataRepository(
        target, deadline, request_seconds=cap, transport=httpx.MockTransport(handler)
    )


def parameters(item=None):
    return dict(
        p_job_id=str(uuid4()),
        p_lease_token=str(uuid4()),
        p_event=(item or event()).model_dump(mode="json"),
    )


def test_exact_ack_replay_keeps_identity_and_rechecks_database_fence():
    rows, requests = {}, []

    def handler(request):
        data = json.loads(request.content)
        key = (data["p_event"]["call_id"], data["p_event"]["kind"])
        requests.append(data)
        rows.setdefault(key, data)
        return httpx.Response(200, json=len(requests) < 3)

    repo = repository(handler)
    args = parameters()
    assert repo.rpc("record_review_component_event", **args) is True
    assert repo.rpc("record_review_component_event", **args) is True
    assert len(rows) == 1 and requests[0] == requests[1]
    assert repo.rpc("record_review_component_event", **args) is False  # revoked after original ACK
    assert len(requests) == 3 and not repo.pending_identities


def test_unknown_commit_is_not_failure_and_explicit_reconciliation_reuses_exact_event():
    requests, rows = [], {}

    def handler(request):
        data = json.loads(request.content)
        requests.append(data)
        rows.setdefault(data["p_event"]["call_id"], data)
        if len(requests) == 1:
            raise httpx.ReadTimeout("synthetic response lost after commit")
        return httpx.Response(200, json=True)

    item = event()
    repo = repository(handler)
    with pytest.raises(UnknownAckOutcome) as failure:
        repo.rpc("record_review_component_event", **parameters(item))
    assert failure.value.reason == "timeout" and len(repo.pending_identities) == 1
    assert repo.reconcile(item.call_id, item.kind) is True
    assert requests[0] == requests[1] and len(rows) == 1 and not repo.pending_identities


def test_actual_cancellation_stops_blocked_async_io_without_a_late_writer_thread():
    state = {"cancelled": False, "late_write": False}

    async def blocked(request):
        try:
            await asyncio.Event().wait()
            state["late_write"] = True
        finally:
            state["cancelled"] = True

    repo = repository(blocked, cap=0.08, statement_ms=1)
    before = time.monotonic()
    with pytest.raises(UnknownAckOutcome):
        repo.rpc("record_review_component_event", **parameters())
    assert time.monotonic() - before < 2
    assert state == {"cancelled": True, "late_write": False}
    assert len(repo.pending_identities) == 1


@pytest.mark.parametrize("phase", ["before", "after"])
def test_expiry_never_creates_an_accepted_ack_or_permits_late_reconciliation(phase):
    clock, requests = [0.0], []

    def handler(request):
        requests.append(request.content)
        clock[0] = 150
        return httpx.Response(200, json=True)

    repo = repository(handler, clock=lambda: clock[0])
    item = event()
    if phase == "before":
        clock[0] = 150
        with pytest.raises(TimeoutError):
            repo.rpc("record_review_component_event", **parameters(item))
        assert not requests
    else:
        with pytest.raises(UnknownAckOutcome) as failure:
            repo.rpc("record_review_component_event", **parameters(item))
        assert failure.value.reason == "late" and len(repo.pending_identities) == 1
        with pytest.raises(TimeoutError):
            repo.reconcile(item.call_id, item.kind)
        assert len(requests) == 1


@pytest.mark.parametrize(
    "status,value", [(503, {}), (400, {"code": "57014"}), (200, {}), (200, "true"), (200, None)]
)
def test_http_or_malformed_ack_is_unknown_not_empty_success(status, value):
    repo = repository(lambda _: httpx.Response(status, json=value))
    with pytest.raises(UnknownAckOutcome):
        repo.rpc("record_review_component_event", **parameters())
    assert len(repo.pending_identities) == 1


def test_false_ack_is_explicit_rejection_without_claiming_commit_success():
    repo = repository(lambda _: httpx.Response(200, json=False))
    assert repo.rpc("record_review_component_event", **parameters()) is False
    assert not repo.pending_identities


def test_conflicting_event_or_cross_job_is_rejected_before_http():
    calls = []
    repo = repository(lambda request: calls.append(request) or httpx.Response(200, json=True))
    args = parameters()
    repo.rpc("record_review_component_event", **args)
    with pytest.raises(ProvenanceError):
        repo.rpc("record_review_component_event", **(args | {"p_job_id": str(uuid4())}))
    changed = dict(args["p_event"], operation_id=str(uuid4()))
    with pytest.raises(ProvenanceError):
        repo.rpc("record_review_component_event", **(args | {"p_event": changed}))
    assert len(calls) == 1


def test_no_lifecycle_rpc_or_unknown_reconcile_can_be_sent():
    repo = repository(lambda _: pytest.fail("unexpected HTTP"))
    with pytest.raises(ProvenanceError):
        repo.rpc("finish_review_job", **parameters())
    with pytest.raises(ProvenanceError):
        repo.reconcile(uuid4(), "finish")
    with pytest.raises(ProvenanceError):
        LocalAckTarget()


def test_missing_measured_sql_bound_or_too_little_io_reserve_fails_before_http():
    with pytest.raises(ProvenanceError):
        _admitted_target("http://127.0.0.1:12345", "synthetic", "wrong", 0)
    with pytest.raises(ValueError):
        repository(lambda _: pytest.fail("HTTP without reserve"), cap=0.06, statement_ms=50)


def test_parent_receipt_uses_actual_persisted_validation_call_and_generation():
    rows = []
    repo = repository(
        lambda request: rows.append(json.loads(request.content)) or httpx.Response(200, json=True)
    )
    identity, analysis, snapshot = inputs()
    task = SimpleNamespace(
        **{
            name: getattr(identity, name)
            for name in (
                "job_id",
                "lease_token",
                "review_id",
                "run_id",
                "contract_id",
            )
        },
        corpus_version=analysis.corpus_version,
    )
    with tracing(ProvenanceRecorder(repo, task, citation_context=identity.context)):
        result = generate_citation_review(SyntheticAdapter(), analysis, identity, snapshot)
    call = str(result.validation.call_id)
    persisted = [row["p_event"] for row in rows if row["p_event"]["call_id"] == call]
    assert [row["kind"] for row in persisted] == ["start", "finish"]
    assert persisted[0]["metadata"]["stage"] == "backend_validation"
    assert persisted[1]["artifact_digest"] == result.bundle.report_digest
    assert result.accepted_generation == result.validation.generation_index == 0
