"""Content-free metadata, parent-only persistence, ACK and worker regressions; no remote I/O."""

import json
import multiprocessing
import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter
from app.integrations.ai.provenance import (
    ComponentMetadata,
    MetadataEvent,
    ProvenanceError,
    generation,
    operation,
    report_digest,
    tracing,
)
from app.services.review_reports import generate_validated_report
from app.tests.test_contract_worker import worker
from app.workers.bounded_ai import BoundedAdapter
from app.workers.workspaces import recover_workspaces


class FakeInstrumentedAdapter:
    """Synthetic transport with no credentials, inference or legal analysis."""

    def __init__(self, model="fake-model-a", marker=None, crash=False):
        self.model, self.marker, self.crash = model, marker, crash

    def analyze(self, context, *, regeneration=False):
        operation_id = uuid4()
        for attempt in (1, 2):
            try:
                with operation(
                    ComponentMetadata(
                        stage="llm_generation",
                        provider="synthetic",
                        requested_model=self.model,
                        prompt_version="fake-regeneration-v1"
                        if regeneration
                        else "fake-initial-v1",
                        pipeline_version="synthetic-test-v1",
                        corpus_version=context.corpus_version,
                    ),
                    operation_id=operation_id,
                    provider_attempt=attempt,
                ) as receipt:
                    if self.marker:
                        Path(self.marker).write_text(
                            "synthetic-operation-started", encoding="utf-8"
                        )
                    if self.crash:
                        os._exit(17)
                    if attempt == 1:
                        raise RuntimeError("synthetic transport interruption")
                    receipt.reported_model = self.model + "-resolved"
                    output = MockAIAdapter()._analyze(context)
            except RuntimeError as exc:
                if isinstance(exc, ProvenanceError) or attempt == 2:
                    raise
            else:
                if not regeneration:
                    output.candidate["unexpected"] = "synthetic rejected candidate"
                return output


class InstrumentedExtractor:
    def extract(self, contract_id, path, content_type):
        from app.tests.test_ocr_review_adapter import CountingExtractor

        with operation(
            ComponentMetadata(
                stage="ocr",
                provider="synthetic",
                requested_model="fake-ocr-model",
                prompt_version="fake-ocr-v1",
                pipeline_version="fake-ocr-v1",
            ),
            shared=True,
        ):
            return CountingExtractor().extract(contract_id, path, content_type)


def context():
    return AnalysisContext(uuid4(), uuid4(), "demo", b"synthetic", "image/png", 15)


@pytest.mark.parametrize(
    "name", ["source", "raw_prompt", "response", "token", "headers", "owner_id"]
)
def test_private_extra_metadata_fields_are_rejected(name):
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="ocr", provider="fake", pipeline_version="test-v1", **{name: "private"}
        )


@pytest.mark.parametrize(
    "value",
    [
        "https://provider.invalid/model",
        "private source text",
        "eyJfake",
        "sk-fake",
        "sb_secret_fake",
        "a\nsecret",
    ],
)
def test_identifier_cannot_carry_url_text_or_credential_shape(value):
    with pytest.raises(ValidationError):
        ComponentMetadata(
            stage="ocr", provider="fake", pipeline_version="test-v1", requested_model=value
        )


def test_embedding_cannot_omit_its_pinned_pipeline():
    with pytest.raises(ValidationError):
        ComponentMetadata(stage="embedding", provider="local", pipeline_version="test-v1")


@pytest.mark.parametrize("kind", ["start", "finish", "reuse"])
def test_incomplete_events_are_rejected(kind):
    with pytest.raises(ValidationError):
        MetadataEvent(kind=kind, call_id=uuid4(), operation_id=uuid4())


def test_rejected_ack_prevents_operation_body_and_does_not_emit_fake_finish():
    events, called = [], []

    def sink(event):
        events.append(event)
        raise ProvenanceError("ACK unavailable")

    with (
        tracing(sink),
        pytest.raises(ProvenanceError),
        operation(
            ComponentMetadata(
                stage="ocr",
                provider="fake",
                pipeline_version="fake-v1",
            )
        ),
    ):
        called.append(True)
    assert not called and [e.kind for e in events] == ["start"]


def test_failure_after_start_is_unknown_and_metadata_contains_no_exception():
    events = []
    with (
        tracing(events.append),
        pytest.raises(ConnectionError),
        operation(
            ComponentMetadata(
                stage="ocr",
                provider="fake",
                pipeline_version="fake-v1",
            )
        ),
    ):
        raise ConnectionError("private raw provider response")
    assert [e.kind for e in events] == ["start", "finish"]
    assert events[-1].outcome == "unknown"
    assert "private" not in json.dumps([e.model_dump(mode="json") for e in events])


def test_regeneration_provider_retry_and_resolved_model_are_separate():
    events = []
    with tracing(events.append):
        report, status = generate_validated_report(
            FakeInstrumentedAdapter(), context(), lambda *_: []
        )
    starts = [e for e in events if e.kind == "start"]
    generations = [e for e in starts if e.metadata.stage == "llm_generation"]
    assert [(e.generation_index, e.provider_attempt) for e in generations] == [
        (0, 1),
        (0, 2),
        (1, 1),
        (1, 2),
    ]
    assert generations[0].operation_id == generations[1].operation_id
    assert generations[0].operation_id != generations[2].operation_id
    validations = [e for e in starts if e.metadata.stage == "backend_validation"]
    receipts = {e.call_id: e for e in events if e.kind == "finish"}
    assert receipts[validations[0].call_id].outcome == "rejected"
    assert receipts[validations[1].call_id].artifact_digest == report_digest(
        report.model_dump(mode="json")
    )
    assert receipts[generations[-1].call_id].reported_model == "fake-model-a-resolved"
    assert receipts[generations[-1].call_id].reported_revision is None
    assert receipts[generations[-1].call_id].revision_status == "not_reported"
    assert status == "needs_attention"


def test_worker_links_only_accepted_candidate_generation():
    runner, repo, _ = worker(FakeInstrumentedAdapter())
    runner.review_once()
    events = [p["p_event"] for name, p in repo.calls if name == "record_review_component_event"]
    validation = [
        e for e in events if e["kind"] == "start" and e["metadata"]["stage"] == "backend_validation"
    ]
    candidates = [
        e for e in events if e["kind"] == "start" and e["metadata"]["stage"] == "llm_generation"
    ]
    assert validation[-1]["candidate_call_id"] == candidates[-1]["call_id"]
    assert validation[-1]["generation_index"] == 1
    assert repo.report is not None


def test_metadata_store_failure_is_pipeline_error_without_candidate_regeneration():
    runner, repo, _ = worker(FakeInstrumentedAdapter())
    rpc = repo.rpc

    def unavailable(name, **params):
        if name == "record_review_component_event":
            return False
        return rpc(name, **params)

    repo.rpc = unavailable
    runner.review_once()
    finish = next(p for name, p in repo.calls if name == "finish_review_job")
    assert finish["p_report"] is None and finish["p_error_code"] == "PIPELINE_ERROR"
    assert not any(name == "retry_review_job" for name, _ in repo.calls)


def test_spawn_parent_ack_precedes_provider_and_all_events_cross_ipc(tmp_path):
    marker = tmp_path / "synthetic-start"
    events = []

    def sink(event):
        if not events:
            assert not marker.exists()
        events.append(event)

    with tracing(sink), generation(1):
        result = BoundedAdapter(FakeInstrumentedAdapter(marker=str(marker))).analyze(
            context(), regeneration=True
        )
    assert result.candidate["findings"] == [] and marker.exists()
    assert len(events) == 4 and events[0].generation_index == 1


def test_spawn_lost_ack_fails_closed_and_joins_child(tmp_path):
    marker = tmp_path / "must-not-start"
    before = {p.pid for p in multiprocessing.active_children()}

    def lost_ack(event):
        raise ProvenanceError("Lost acknowledgement")

    with tracing(lost_ack), pytest.raises(ProvenanceError):
        BoundedAdapter(FakeInstrumentedAdapter(marker=str(marker))).analyze(context())
    assert not marker.exists() and {p.pid for p in multiprocessing.active_children()} == before


def test_spawn_child_crash_leaves_start_receipt_without_fabricated_success(tmp_path):
    events = []
    before = {p.pid for p in multiprocessing.active_children()}
    with tracing(events.append), pytest.raises((EOFError, OSError)):
        BoundedAdapter(FakeInstrumentedAdapter(crash=True)).analyze(context())
    assert [e.kind for e in events] == ["start"]
    assert {p.pid for p in multiprocessing.active_children()} == before


def test_digest_is_stable_for_key_order_and_changes_with_report_content():
    assert report_digest({"a": 1, "b": "synthetic"}) == report_digest({"b": "synthetic", "a": 1})
    assert report_digest({"a": 1}) != report_digest({"a": 2})


def test_delayed_ack_past_deadline_never_starts_provider(tmp_path, monkeypatch):
    import app.workers.bounded_ai as bounded

    marker = tmp_path / "must-not-start"
    clock = {"expired": False}
    original = bounded.time.monotonic

    def late_ack(event):
        clock["expired"] = True

    monkeypatch.setattr(
        bounded.time, "monotonic", lambda: original() + (1000 if clock["expired"] else 0)
    )
    with tracing(late_ack), pytest.raises(TimeoutError):
        BoundedAdapter(FakeInstrumentedAdapter(marker=str(marker))).analyze(context())
    assert not marker.exists()


class OrphanMetadataAdapter:
    def __init__(self, sender):
        self.sender = sender

    def analyze(self, context, *, regeneration=False):
        with operation(
            ComponentMetadata(
                stage="llm_generation",
                provider="synthetic",
                requested_model="fake-model",
                prompt_version="fake-v1",
                pipeline_version="fake-v1",
            )
        ):
            self.sender.send(("provider_started", context.work_dir))
            multiprocessing.Event().wait()


def orphan_metadata_parent(root, sender):
    def sink(event):
        sender.send((event.kind, str(event.call_id)))

    with tracing(sink):
        BoundedAdapter(OrphanMetadataAdapter(sender), workspace_root=Path(root)).analyze(
            replace(context(), timeout_seconds=60)
        )


def test_parent_crash_after_start_ack_never_fabricates_finish_and_child_stops(tmp_path):
    root = tmp_path / "scratch"
    mp = multiprocessing.get_context("spawn")
    receiver, sender = mp.Pipe(duplex=False)
    parent = mp.Process(target=orphan_metadata_parent, args=(str(root), sender))
    parent.start()
    sender.close()
    try:
        assert receiver.poll(25)
        assert receiver.recv()[0] == "start"
        assert receiver.poll(25)
        kind, directory = receiver.recv()
        assert kind == "provider_started" and Path(directory).is_relative_to(root)
        parent.terminate()
        parent.join(10)
        assert receiver.poll(25)
        with pytest.raises(EOFError):
            receiver.recv()
        assert recover_workspaces(root=root, min_age_seconds=0, apply=True)["removed"] == 1
    finally:
        if parent.is_alive():
            parent.kill()
            parent.join(10)
        receiver.close()


def test_duplicate_transport_event_keeps_stable_identity():
    from app.workers.provenance import ProvenanceRecorder

    _, repo, _ = worker()
    from app.workers.contracts import ReviewTask

    recorder = ProvenanceRecorder(repo, ReviewTask.model_validate(repo.task))
    call_id = uuid4()
    event = MetadataEvent(
        kind="start",
        call_id=call_id,
        operation_id=call_id,
        metadata=ComponentMetadata(stage="mock", provider="mock", pipeline_version="mock-demo-v1"),
    )
    recorder(event)
    recorder(MetadataEvent.model_validate(event.model_dump(mode="json")))
    assert repo.calls[-1][1] == repo.calls[-2][1]


def test_ocr_cache_reuse_references_original_call_instead_of_new_provider_request(tmp_path):
    from app.integrations.ai.extraction_adapter import ExtractionReviewAdapter
    from app.tests.test_ocr_review_adapter import RegeneratingCandidate

    events = []
    ctx = context()
    bounded = BoundedAdapter(
        ExtractionReviewAdapter(InstrumentedExtractor, RegeneratingCandidate()),
        workspace_root=tmp_path,
    )
    with tracing(events.append), bounded.session(ctx) as adapter:
        report, _ = generate_validated_report(adapter, ctx, lambda *_: [])
    ocr = [e for e in events if e.kind == "start" and e.metadata.stage == "ocr"]
    reused = [e for e in events if e.kind == "reuse"]
    assert len(ocr) == 1 and len(reused) == 1 and reused[0].reused_from_call_id == ocr[0].call_id
    assert reused[0].generation_index == 1
    assert report is not None
    assert not list(tmp_path.rglob("ocr-result.json"))


def test_retrieval_metadata_pins_index_pipeline_without_claiming_encoder_execution():
    from app.tests.test_legal_corpus import (
        MODEL,
        PIPELINE,
        test_exact_cosine_order_and_pinned_view_query,
    )

    events = []
    with tracing(events.append):
        test_exact_cosine_order_and_pinned_view_query()
    assert len(events) == 2
    metadata = events[0].metadata
    assert metadata.stage == "retrieval" and metadata.requested_model is None
    assert (
        metadata.embedding_model == MODEL and metadata.embedding_revision == PIPELINE.model_revision
    )
    assert metadata.corpus_version == PIPELINE.corpus_version and metadata.dimension == 768
    assert events[1].revision_status == "not_applicable"
    assert "chunk_text" not in json.dumps([e.model_dump(mode="json") for e in events])


def test_duplicate_ack_cannot_admit_a_second_provider_operation(monkeypatch, tmp_path):
    import app.workers.bounded_ai as bounded

    real_context = multiprocessing.get_context("spawn")

    class DuplicateFirstAck:
        def __init__(self, connection):
            self.connection = connection
            self.duplicate = True

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def send_bytes(self, data):
            self.connection.send_bytes(data)
            if self.duplicate:
                self.duplicate = False
                self.connection.send_bytes(data)

    class Context:
        def __getattr__(self, name):
            return getattr(real_context, name)

        def Pipe(self, **kwargs):
            parent, child = real_context.Pipe(**kwargs)
            return DuplicateFirstAck(parent), child

    monkeypatch.setattr(bounded.multiprocessing, "get_context", lambda _: Context())
    events = []
    with tracing(events.append), pytest.raises((RuntimeError, OSError, EOFError)):
        BoundedAdapter(
            FakeInstrumentedAdapter(marker=str(tmp_path / "synthetic-provider"))
        ).analyze(context())
    assert len([e for e in events if e.kind == "start"]) == 1
