"""Report/worker trust boundaries with synthetic corpus and fake persistence only."""

from copy import deepcopy

import httpx
import pytest

from app.integrations.ai.adapter import PipelineOutput
from app.repositories.legal_corpus import LegalCorpusError
from app.schemas.legal_resolution import ResolutionResult
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.services.review_reports import InvalidCandidate, build_report, generate_validated_report
from app.tests.test_contract_worker import worker
from app.tests.test_legal_resolver import HINTS, PIPELINE, demo_policy, demo_source, resolver_view
from app.tests.test_review_models import candidate, context, evidence, finding
from app.tests.test_review_trust_worker import CandidateAdapter


def legal_candidate(hints=None):
    return {**candidate(), "findings": [{
        **finding(), "cited_law_keywords": HINTS if hints is None else hints,
        "quote_candidate_text": "Bên thuê không được hoàn cọc.", "quote_candidate_page": 1,
    }]}


@pytest.mark.parametrize("hints", [HINTS, []])
def test_missing_basis_adds_backend_limitation_per_finding_without_rewriting_prose(hints):
    data = legal_candidate(hints)
    original = deepcopy(data)
    report = build_report(
        PipelineOutput(data, evidence(pages={1: "Bên thuê không được hoàn cọc."})),
        PIPELINE.corpus_version, lambda *_: ResolutionResult(limitations=(UNVERIFIED_BASIS,)),
    )
    result = report.findings[0]
    assert result.legal_references == []
    assert result.limitations.count(UNVERIFIED_BASIS) == 1
    assert UNVERIFIED_BASIS in report.overall_assessment.limitations
    assert result.explanation == data["findings"][0]["explanation"]
    assert report.document_summary == data["document_summary"]
    assert report.overall_assessment.summary == data["overall_summary"]
    assert result.contract_quote.quote_status == "verified" and data == original


def test_real_core_is_injected_only_in_test_and_retains_parent_provenance():
    row, citation = demo_source()
    adapter = CandidateAdapter([legal_candidate()])
    runner, repository, _ = worker(adapter)
    with resolver_view([row], demo_policy([row], [citation])) as (resolver, _):
        runner.resolve_references = resolver
        assert runner.review_once()
    report = repository.report
    assert report["schema_version"] == "1.0" and report["corpus_version"] == PIPELINE.corpus_version
    ref, = report["findings"][0]["legal_references"]
    assert ref["legal_document_id"] == row["legal_document_id"]
    assert ref["source_url"] == row["official_source_url"]
    events = [params["p_event"] for name, params in repository.calls if name == "record_review_component_event"]
    assert any((event.get("metadata") or {}).get("pipeline_version") == "legal-corpus-read-v1" for event in events)
    assert any(event.get("artifact_digest") for event in events)
    assert all("chunk_text" not in str(event) and "tiền đặt cọc" not in str(event) for event in events)
    finish = next(i for i, (name, _) in enumerate(repository.calls) if name == "finish_review_job")
    assert all(name != "record_review_component_event" for name, _ in repository.calls[finish + 1:])


def test_worker_default_still_uses_no_references():
    runner, repository, _ = worker(CandidateAdapter([legal_candidate()]))
    assert runner.resolve_references.__name__ == "_no_references"
    runner.review_once()
    assert repository.report["findings"][0]["legal_references"] == []
    assert UNVERIFIED_BASIS in repository.report["findings"][0]["limitations"]


@pytest.mark.parametrize("failure", ["timeout", "malformed", "denied"])
def test_resolver_database_failure_never_persists_report_or_regenerates_candidate(failure, caplog):
    row, citation = demo_source()
    adapter = CandidateAdapter([legal_candidate()])
    runner, repository, _ = worker(adapter)

    def handler(_):
        if failure == "timeout":
            raise httpx.ReadTimeout("do-not-log-contract-or-key")
        return httpx.Response(403 if failure == "denied" else 200,
                              json={"message": "do-not-log-contract-or-key"})

    with resolver_view([row], demo_policy([row], [citation]), handler=handler) as (resolver, _):
        runner.resolve_references = resolver
        runner.review_once()
    assert adapter.calls == [False] and repository.report is None
    if failure == "timeout":
        retry = next(p for name, p in repository.calls if name == "retry_review_job")
        assert retry["p_error_code"] == "PIPELINE_ERROR"
    else:
        finish = next(p for name, p in repository.calls if name == "finish_review_job")
        assert finish["p_error_code"] == "PIPELINE_ERROR" and finish["p_report"] is None
    assert "do-not-log" not in caplog.text


@pytest.mark.parametrize("revocation", ["deleted", "expired"])
def test_lease_loss_or_deletion_during_lookup_never_publishes_report(revocation):
    row, citation = demo_source()
    runner, repository, _ = worker(CandidateAdapter([legal_candidate()]))

    def handler(_):
        setattr(repository, revocation, True)
        return httpx.Response(200, json=[row], headers={"content-range": "*/1"})

    with resolver_view([row], demo_policy([row], [citation]), handler=handler) as (resolver, _):
        runner.resolve_references = resolver
        runner.review_once()
    assert repository.report is None
    assert not any(name == "finish_review_job" and p["p_report"] is not None for name, p in repository.calls)
    assert repository.calls[-1][0] == "release_review_execution"


def test_candidate_policy_runs_before_resolver_and_shares_one_regeneration_budget():
    invalid = {**legal_candidate(), "overall_summary": "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện."}
    adapter = CandidateAdapter([invalid])

    def forbidden(*_):
        pytest.fail("resolver must not receive rejected prose")

    with pytest.raises(InvalidCandidate):
        generate_validated_report(adapter, context(), forbidden)
    assert adapter.calls == [False, True]


def test_quote_guard_is_not_bypassed_by_resolved_citation():
    row, citation = demo_source()
    data = legal_candidate()
    data["findings"][0]["quote_candidate_text"] = "được hoàn cọc"
    with resolver_view([row], demo_policy([row], [citation])) as (resolver, _):
        report = build_report(PipelineOutput(data, evidence(pages={1: "Bên thuê không được hoàn cọc."})),
                              PIPELINE.corpus_version, resolver)
    assert report.findings[0].legal_references
    assert report.findings[0].contract_quote.quote_status == "uncertain"


def test_trusted_policy_failure_after_regeneration_is_pipeline_error():
    invalid = {**legal_candidate(), "overall_summary": "Hợp đồng này chắc chắn vô hiệu và người thuê thắng kiện."}
    adapter = CandidateAdapter([invalid, legal_candidate()])
    runner, repository, _ = worker(adapter)

    def fail(*_):
        raise LegalCorpusError("Synthetic trusted pipeline failure")

    runner.resolve_references = fail
    runner.review_once()
    assert adapter.calls == [False, True] and repository.report is None
    finish = next(p for name, p in repository.calls if name == "finish_review_job")
    assert finish["p_error_code"] == "PIPELINE_ERROR"
