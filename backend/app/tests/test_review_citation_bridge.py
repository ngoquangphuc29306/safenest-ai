"""B1 synthetic trusted snapshots and fake parent ACKs; no DB/provider/network."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.integrations.ai.adapter import AnalysisContext, MockAIAdapter, PipelineOutput
from app.integrations.ai.provenance import (
    ComponentMetadata,
    MetadataEvent,
    ParentValidationReceipt,
    ProvenanceError,
    event_sink,
    generation,
    operation,
    report_digest,
    tracing,
)
from app.repositories.citation_ledger import CitationLedgerRepository
from app.schemas.citation_evidence import FrozenCitationContext
from app.schemas.legal_resolution import CorpusChunk, RetrievalRequest, ReviewedChunk
from app.schemas.review_bridge import FrozenReviewIdentity, ReviewedSourceApproval
from app.services.citation_evidence import (
    MAX_EVIDENCE_BYTES,
    CitationEvidenceError,
    canonical_evidence,
    evidence_digest,
)
from app.services.review_citations import ReviewedResolverSnapshot, generate_citation_review
from app.services.review_reports import InvalidCandidate
from app.tests.test_legal_resolver import HINTS, PIPELINE, demo_policy, demo_source
from app.tests.test_legal_resolver_worker import legal_candidate
from app.tests.test_review_models import candidate, evidence
from app.workers.bounded_ai import BoundedAdapter
from app.workers.provenance import ProvenanceRecorder


def inputs(*, configured=True, count=1):
    context = FrozenCitationContext(corpus_version=PIPELINE.corpus_version, **({
        "manifest_id": uuid4(), "manifest_epoch": 2, "manifest_digest": "a" * 64,
        "policy_id": uuid4(), "policy_epoch": 3, "policy_digest": "b" * 64,
    } if configured else {}))
    identity = FrozenReviewIdentity(
        job_id=uuid4(), lease_token=uuid4(), review_id=uuid4(), run_id=uuid4(),
        contract_id=uuid4(), context=context,
    )
    analysis = AnalysisContext(identity.review_id, identity.contract_id, context.corpus_version,
                               b"synthetic-only", "image/png", 15, run_id=identity.run_id)
    snapshot = None
    if configured:
        rows, citations = zip(*(demo_source(i) for i in range(1, count + 1)), strict=True)
        snapshot = ReviewedResolverSnapshot(
            context, PIPELINE, demo_policy(rows, citations),
            tuple(CorpusChunk.model_validate(row) for row in rows),
            tuple(ReviewedSourceApproval(
                legal_document_id=c.legal_document_id, corpus_version=c.corpus_version,
                source_sha256=c.source_sha256, approval_epoch=5 + i,
            ) for i, c in enumerate(citations)),
        )
    return identity, analysis, snapshot


class SyntheticAdapter:
    def __init__(self, candidates=None, *, stage="llm_generation", unreadable=False):
        self.candidates = candidates or [legal_candidate()]
        self.calls = []
        self.stage = stage
        self.unreadable = unreadable

    def analyze(self, context, *, regeneration=False):
        self.calls.append(regeneration)
        with operation(ComponentMetadata(
            stage=self.stage, provider="synthetic", pipeline_version="b1-fixture-v1",
            corpus_version=context.corpus_version,
        )):
            return PipelineOutput(
                deepcopy(self.candidates[min(len(self.calls) - 1, len(self.candidates) - 1)]),
                evidence(quality="unreadable" if self.unreadable else "acceptable"),
            )


class Acknowledgements:
    def __init__(self, reject=None):
        self.events = []
        self.reject = reject

    def rpc(self, name, **params):
        assert name == "record_review_component_event"  # NOT record_citation_validation/finish v3.
        event = params["p_event"]
        self.events.append(event)
        if self.reject and self.reject(event, self.events):
            return False
        return True


def run(identity, analysis, snapshot, adapter=None, *, repo=None):
    adapter = adapter or SyntheticAdapter()
    repo = repo or Acknowledgements()
    task = SimpleNamespace(**{name: getattr(identity, name) for name in (
        "job_id", "lease_token", "review_id", "run_id", "contract_id",
    )}, corpus_version=identity.context.corpus_version)
    recorder = ProvenanceRecorder(repo, task, citation_context=identity.context)
    with tracing(recorder):
        result = generate_citation_review(adapter, analysis, identity, snapshot)
    return result, repo, adapter


def test_same_admission_snapshot_supplies_report_full_context_and_approval_without_io(monkeypatch):
    identity, analysis, snapshot = inputs(count=2)
    monkeypatch.setattr("app.repositories.legal_corpus.LegalCorpusRepository.read_verified_chunks",
                        lambda *_: pytest.fail("B1 must not read a corpus per finding"))
    result, repo, _ = run(identity, analysis, snapshot)
    result.validate()
    assert result.status == "completed" and result.accepted_generation == 0
    assert result.report.schema_version == "1.0"
    assert result.bundle.context == identity.context
    resolved, = result.resolutions
    for index, (reference, reviewed, proof) in enumerate(zip(
        result.report.findings[0].legal_references, resolved.reviewed_citations,
        result.bundle.findings[0].references, strict=True,
    ), 1):
        assert reference.legal_document_id == reviewed.legal_document_id == proof.legal_document_id
        assert proof.reference_ordinal == index and proof.source_sha256 == reviewed.source_sha256
        assert proof.chunks[0].model_dump() == reviewed.chunks[0].model_dump()
        assert proof.approval_epoch == snapshot.approvals[index - 1].approval_epoch
        assert proof.clause_number is None and proof.article_number == "Điều 1"
    validation = next(e for e in repo.events if e["kind"] == "start"
                      and e["metadata"]["stage"] == "backend_validation")
    assert str(result.validation.call_id) == validation["call_id"]
    assert str(result.validation.candidate_call_id) == validation["candidate_call_id"]
    assert repo.events[-1]["call_id"] == validation["call_id"]
    assert repo.events[-1]["artifact_digest"] == result.bundle.report_digest
    assert result.digest == evidence_digest(result.bundle)
    assert "Điều 1".encode() in canonical_evidence(result.bundle)
    assert b"chunk_text" not in canonical_evidence(result.bundle)


@pytest.mark.parametrize("field", ["legal_document_id", "source_url", "clause_number", "approval_epoch"])
def test_candidate_cannot_supply_citation_authority_and_only_two_generations(field):
    args = inputs()
    data = legal_candidate()
    data["findings"][0][field] = str(uuid4())
    adapter = SyntheticAdapter([data])
    with pytest.raises(InvalidCandidate):
        run(*args, adapter)
    assert adapter.calls == [False, True]


@pytest.mark.parametrize("hints", [[], ["not present"], ["https://example.invalid/demo/1"], ["Điều 99"]])
def test_no_candidates_or_no_hints_are_abstained_not_infrastructure_failure(hints):
    result, _, _ = run(*inputs(), SyntheticAdapter([legal_candidate(hints)]))
    assert result.bundle.findings[0].outcome == "abstained"
    assert not result.bundle.findings[0].references
    assert result.report.findings[0].limitations


@pytest.mark.parametrize("count", [0, 1, 30])
@pytest.mark.parametrize("configured", [False, True])
def test_empty_and_bounded_findings_honestly_record_configuration(count, configured):
    data = candidate() | {"findings": [legal_candidate([])["findings"][0]] * count}
    result, _, _ = run(*inputs(configured=configured), SyntheticAdapter([data]))
    assert len(result.bundle.findings) == count
    assert all(f.outcome == ("abstained" if configured else "not_configured")
               for f in result.bundle.findings)
    result.validate()


def test_mock_zero_findings_and_unreadable_do_not_invent_citations_or_receipts():
    result, _, _ = run(*inputs(configured=False), MockAIAdapter())
    assert result.report.findings == [] and result.validation.mock
    unreadable, repo, _ = run(*inputs(), SyntheticAdapter(unreadable=True))
    assert unreadable.report is None and unreadable.bundle is None and unreadable.validation is None
    assert unreadable.accepted_generation is None
    assert not any((e.get("metadata") or {}).get("stage") == "backend_validation" for e in repo.events)


def test_mock_generation_with_legal_hints_cannot_gain_verified_citation():
    with pytest.raises(CitationEvidenceError, match="MOCK"):
        run(*inputs(), SyntheticAdapter(stage="mock"))


@pytest.mark.parametrize("field", ["review_id", "run_id", "contract_id", "corpus_version"])
def test_wrong_analysis_identity_is_rejected_before_adapter(field):
    identity, analysis, snapshot = inputs()
    analysis = replace(analysis, **{field: "other" if field == "corpus_version" else uuid4()})
    adapter = SyntheticAdapter()
    with pytest.raises(CitationEvidenceError):
        run(identity, analysis, snapshot, adapter)
    assert not adapter.calls


@pytest.mark.parametrize("field", ["review_id", "run_id", "contract_id", "job_id", "lease_token"])
def test_finished_result_cannot_be_rebound_to_another_review_run_or_lease(field):
    result, _, _ = run(*inputs())
    changed = result.identity.model_copy(update={field: uuid4()})
    with pytest.raises(CitationEvidenceError):
        replace(result, identity=changed).validate()


@pytest.mark.parametrize("mutation", ["report", "report_digest", "evidence_digest", "context", "epoch", "chunk_hash"])
def test_payload_and_frozen_release_tampering_fail_closed(mutation):
    result, _, _ = run(*inputs())
    if mutation == "report":
        result.report.document_summary += " changed"
    elif mutation == "report_digest":
        result = replace(result, bundle=result.bundle.model_copy(update={"report_digest": "f" * 64}))
    elif mutation == "evidence_digest":
        result = replace(result, digest="f" * 64)
    elif mutation == "context":
        changed = result.identity.context.model_copy(update={"policy_epoch": 100})
        result = replace(result, identity=result.identity.model_copy(update={"context": changed}))
    else:
        data = result.bundle.model_dump()
        reference = data["findings"][0]["references"][0]
        if mutation == "epoch":
            reference["approval_epoch"] += 1
        else:
            reference["chunks"][0]["content_sha256"] = "f" * 64
        bundle = type(result.bundle).model_validate(data)
        result = replace(result, bundle=bundle, digest=evidence_digest(bundle))
    with pytest.raises(CitationEvidenceError):
        result.validate()


@pytest.mark.parametrize("mutation", ["finding_order", "reference_order", "duplicate", "missing_chunk"])
def test_ordinals_duplicates_and_missing_context_cannot_be_sealed(mutation):
    data = legal_candidate() | {"findings": legal_candidate()["findings"] * 2}
    result, _, _ = run(*inputs(count=2), SyntheticAdapter([data]))
    payload = result.bundle.model_dump()
    if mutation == "finding_order":
        payload["findings"] = tuple(reversed(payload["findings"]))
    elif mutation == "reference_order":
        payload["findings"][0]["references"] = tuple(reversed(payload["findings"][0]["references"]))
    elif mutation == "duplicate":
        refs = payload["findings"][0]["references"]
        payload["findings"][0]["references"] = (refs[0], refs[0] | {"reference_ordinal": 2})
    else:
        payload["findings"][0]["references"][0]["chunks"] = ()
    with pytest.raises(ValidationError):
        type(result.bundle).model_validate(payload)


@pytest.mark.parametrize("damage", ["missing_approval", "wrong_hash", "wrong_release", "missing_context"])
def test_trusted_snapshot_faults_never_consume_regeneration(damage):
    identity, analysis, snapshot = inputs()
    if damage == "missing_approval":
        snapshot = replace(snapshot, approvals=())
    elif damage == "wrong_hash":
        snapshot = replace(snapshot, approvals=(snapshot.approvals[0].model_copy(update={"source_sha256": "f" * 64}),))
    elif damage == "wrong_release":
        snapshot = replace(snapshot, context=snapshot.context.model_copy(update={"manifest_epoch": 99}))
    else:
        citation = snapshot.policy.citations[0].model_copy(update={"context_complete": False})
        snapshot = replace(snapshot, policy=replace(snapshot.policy, citations=(citation,)))
    adapter = SyntheticAdapter()
    if damage == "missing_context":
        result, _, _ = run(identity, analysis, snapshot, adapter)
        assert result.bundle.findings[0].outcome == "abstained"
    else:
        with pytest.raises(CitationEvidenceError):
            run(identity, analysis, snapshot, adapter)
    assert adapter.calls == ([] if damage == "wrong_release" else [False])


@pytest.mark.parametrize("phase", ["candidate_start", "candidate_finish", "validation_start", "validation_finish"])
def test_lost_parent_ack_never_returns_accepted_result_or_regenerates(phase):
    stages = {}

    def reject(event, _):
        if event["kind"] == "start":
            stages[event["call_id"]] = event["metadata"]["stage"]
        group = "validation" if stages[event["call_id"]] == "backend_validation" else "candidate"
        return phase == group + "_" + event["kind"]

    adapter = SyntheticAdapter()
    with pytest.raises(ProvenanceError):
        run(*inputs(), adapter, repo=Acknowledgements(reject))
    assert adapter.calls == [False]


def test_no_tracing_or_nonpersisting_sink_cannot_issue_parent_capability():
    identity, analysis, snapshot = inputs()
    with pytest.raises(ProvenanceError):
        generate_citation_review(SyntheticAdapter(), analysis, identity, snapshot)
    with tracing([].append), pytest.raises(ProvenanceError):
        generate_citation_review(SyntheticAdapter(), analysis, identity, snapshot)
    with pytest.raises(ProvenanceError):
        ParentValidationReceipt()


def test_receipt_is_unavailable_until_finish_ack_and_rejected_attempt_has_none():
    identity, analysis, _ = inputs()
    task = SimpleNamespace(**{k: getattr(identity, k) for k in (
        "job_id", "lease_token", "review_id", "run_id", "contract_id",
    )}, corpus_version=analysis.corpus_version)
    recorder = ProvenanceRecorder(Acknowledgements(), task, citation_context=identity.context)
    with tracing(recorder):
        SyntheticAdapter().analyze(analysis)
        with operation(ComponentMetadata(stage="backend_validation", provider="backend",
                       pipeline_version="test", corpus_version=analysis.corpus_version)) as receipt:
            with pytest.raises(ProvenanceError):
                receipt.accepted_validation()
            receipt.outcome = "rejected"
        with pytest.raises(ProvenanceError):
            receipt.accepted_validation()


def test_accepted_generation_one_is_linked_to_its_own_candidate_not_rejected_generation():
    invalid = legal_candidate() | {"unexpected": "rejected"}
    result, repo, adapter = run(*inputs(), SyntheticAdapter([invalid, legal_candidate()]))
    assert adapter.calls == [False, True] and result.accepted_generation == 1
    starts = [e for e in repo.events if e["kind"] == "start" and e["metadata"]["stage"] == "backend_validation"]
    assert str(result.validation.call_id) == starts[1]["call_id"]
    assert starts[0]["candidate_call_id"] != starts[1]["candidate_call_id"]
    assert any(e["call_id"] == starts[0]["call_id"] and e["outcome"] == "rejected"
               for e in repo.events if e["kind"] == "finish")


@pytest.mark.parametrize("ack", [True, False, None, "true", {}])
def test_opt_in_ledger_uses_only_actual_acknowledged_id_and_strict_rpc_ack(ack):
    result, _, _ = run(*inputs())
    client = Mock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data=ack)
    ledger = CitationLedgerRepository(client)
    args = (result.identity.job_id, result.identity.lease_token, result.validation, result.report, result.bundle)
    if ack is True:
        ledger.acknowledge(*args)
        params = client.rpc.call_args.args[1]
        assert params["p_validation_call_id"] == str(result.validation.call_id)
        assert params["p_evidence_digest"] == result.digest
    else:
        with pytest.raises(CitationEvidenceError):
            ledger.acknowledge(*args)


def test_arbitrary_uuid_or_wrong_job_is_rejected_before_citation_rpc():
    result, _, _ = run(*inputs())
    client = Mock()
    for receipt, job in [(uuid4(), result.identity.job_id), (result.validation, uuid4())]:
        with pytest.raises(CitationEvidenceError):
            CitationLedgerRepository(client).acknowledge(
                job, result.identity.lease_token, receipt, result.report, result.bundle,
            )
    client.rpc.assert_not_called()


def test_generation_mismatch_and_missing_candidate_finish_cannot_issue_capability():
    identity, analysis, snapshot = inputs()

    class MissingCandidateFinish(SyntheticAdapter):
        def analyze(self, context, *, regeneration=False):
            with generation(1):
                return super().analyze(context, regeneration=regeneration)

    with pytest.raises(ProvenanceError):
        run(identity, analysis, snapshot, MissingCandidateFinish())

    class NoFinish(SyntheticAdapter):
        def analyze(self, context, *, regeneration=False):
            call_id = uuid4()
            event_sink()(MetadataEvent(
                call_id=call_id, operation_id=call_id, kind="start", generation_index=0,
                metadata=ComponentMetadata(stage="llm_generation", provider="synthetic", pipeline_version="test"),
            ))
            return PipelineOutput(legal_candidate(), evidence())

    with pytest.raises(ProvenanceError):
        run(identity, analysis, snapshot, NoFinish())


def test_phase1_reference_limit_remains_five_with_paired_context():
    result, _, _ = run(*inputs(count=6))
    assert len(result.bundle.findings[0].references) == 5
    assert len(result.resolutions[0].reviewed_citations) == 5


def test_full_context_bytes_near_limit_are_bounded_without_truncation(monkeypatch):
    result, _, _ = run(*inputs())
    size = len(canonical_evidence(result.bundle))
    monkeypatch.setattr("app.services.citation_evidence.MAX_EVIDENCE_BYTES", size)
    assert len(canonical_evidence(result.bundle)) == size
    monkeypatch.setattr("app.services.citation_evidence.MAX_EVIDENCE_BYTES", size - 1)
    with pytest.raises(CitationEvidenceError):
        result.validate()
    assert size < MAX_EVIDENCE_BYTES


def test_report_digest_is_stable_and_not_an_llm_supplied_authority():
    result, _, _ = run(*inputs())
    assert result.bundle.report_digest == report_digest(result.report.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        RetrievalRequest(corpus_version=PIPELINE.corpus_version, search_hints=tuple(HINTS),
                         validation_call_id=uuid4())


def dense_snapshot(snapshot, count):
    original = snapshot.chunks[0]
    chunks = tuple(original.model_copy(update={"legal_chunk_id": uuid4(), "chunk_index": i})
                   for i in range(count))
    citation = snapshot.policy.citations[0].model_copy(update={
        "chunks": tuple(ReviewedChunk(**{key: getattr(chunk, key) for key in (
            "legal_chunk_id", "chunk_index", "content_sha256", "article_number", "clause_number",
        )}) for chunk in chunks),
    })
    policy = replace(snapshot.policy, citations=(citation,), expected_chunk_ids=frozenset(
        chunk.legal_chunk_id for chunk in chunks
    ))
    return replace(snapshot, policy=policy, chunks=chunks)


def test_real_256kib_budget_rejects_large_complete_context_without_regenerating():
    identity, analysis, snapshot = inputs()
    snapshot = dense_snapshot(snapshot, 100)
    # Grow only complete findings, preserving all 100 chunks. No fixture truncation.
    accepted = 1
    for count in range(2, 31):
        data = legal_candidate() | {"findings": legal_candidate()["findings"] * count}
        adapter = SyntheticAdapter([data])
        try:
            result, _, _ = run(identity, analysis, snapshot, adapter)
        except CitationEvidenceError:
            assert adapter.calls == [False]
            break
        accepted = count
        size = len(canonical_evidence(result.bundle))
        assert size <= MAX_EVIDENCE_BYTES
    else:
        pytest.fail("Fixture must exercise the real bundle byte limit")
    assert accepted > 1 and size > MAX_EVIDENCE_BYTES * 0.85


def test_101_complete_chunks_is_trusted_protocol_failure_not_candidate_regeneration():
    identity, analysis, snapshot = inputs()
    snapshot = dense_snapshot(snapshot, 101)
    adapter = SyntheticAdapter()
    with pytest.raises(CitationEvidenceError):
        run(identity, analysis, snapshot, adapter)
    assert adapter.calls == [False]


def test_spawn_child_cannot_issue_receipt_but_parent_can_after_ipc_ack():
    identity, analysis, snapshot = inputs()
    result, _, _ = run(identity, analysis, snapshot, BoundedAdapter(SyntheticAdapter()))
    assert result.validation.generation_index == 0 and result.validation.citation_context_digest
    assert result.bundle.findings[0].outcome == "verified"


@pytest.mark.parametrize("damage", ["duplicate_chunk", "duplicate_approval", "wrong_pipeline", "text_hash", "corpus"])
def test_incomplete_or_mismatched_preloaded_snapshot_is_rejected(damage):
    _, _, snapshot = inputs()
    updates = {}
    if damage == "duplicate_chunk":
        updates["chunks"] = snapshot.chunks * 2
    elif damage == "duplicate_approval":
        updates["approvals"] = snapshot.approvals * 2
    elif damage == "corpus":
        updates["approvals"] = (snapshot.approvals[0].model_copy(update={"corpus_version": "wrong"}),)
    else:
        key = "chunk_text" if damage == "text_hash" else "preprocessing_version"
        updates["chunks"] = (snapshot.chunks[0].model_copy(update={key: "changed"}),)
    with pytest.raises(CitationEvidenceError):
        replace(snapshot, **updates)


def test_rejected_generation_cannot_later_gain_a_validation_receipt_without_regeneration():
    identity, analysis, _ = inputs()
    task = SimpleNamespace(**{k: getattr(identity, k) for k in (
        "job_id", "lease_token", "review_id", "run_id", "contract_id",
    )}, corpus_version=analysis.corpus_version)
    recorder = ProvenanceRecorder(Acknowledgements(), task, citation_context=identity.context)
    metadata = ComponentMetadata(stage="backend_validation", provider="backend", pipeline_version="test",
                                 corpus_version=analysis.corpus_version)
    with tracing(recorder):
        SyntheticAdapter().analyze(analysis)
        with operation(metadata) as rejected:
            rejected.outcome = "rejected"
        with operation(metadata) as later:
            later.artifact_digest = "a" * 64
        with pytest.raises(ProvenanceError):
            later.accepted_validation()


def test_a_receipt_from_another_call_cannot_be_substituted_by_the_sink():
    result, _, _ = run(*inputs())
    identity, analysis, snapshot = inputs()
    stages = {}

    def wrong_receipt(event):
        if event.kind == "start":
            stages[event.call_id] = event.metadata.stage
        if event.kind == "finish" and stages[event.call_id] == "backend_validation":
            return result.validation

    adapter = SyntheticAdapter()
    with tracing(wrong_receipt), pytest.raises(ProvenanceError, match="identity"):
        generate_citation_review(adapter, analysis, identity, snapshot)
    assert adapter.calls == [False]
