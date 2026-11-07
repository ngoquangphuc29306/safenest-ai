# ruff: noqa: F811  (the private-workspace fixture is imported from the IPC tests, the usual pytest pattern)
"""Offline end-to-end through the REAL spawn path.

Real: ContractWorker, BoundedAdapter, the isolated spawned child, RealLegalRagAIAdapter, ExtractionReviewAdapter,
MvpContractReviewService (AI core), the brokered retrieval IPC, Report Bridge, Context-Aware Policy, backend report
validation, and the production-equivalent private workspace.

Fake: OCR output, query generation, embedding provider, the Legal RAG rows (fake repository), and the review
repository. No network, no Gemini, no Supabase, no credentials. The contracts are synthetic.
Every fake is a module-level class so that the spawn bootstrap can pickle it.
"""

import hashlib
import json
import logging
import os
import pickle
from uuid import uuid4

import pytest

from app.core.review_config import ReviewSettings
from app.integrations.ai.legal_rag_parent import build_retrieval_factory
from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter, compose_review_service
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    PageSourceProvenance,
)
from app.schemas.reviews import ContractReviewReport
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World
from app.tests.test_contract_worker import FakeStorage, WorkerRepository
from app.tests.test_retrieval_ipc import SlowRepository
from app.tests.test_retrieval_ipc import root as private_root  # noqa: F401 - fixture
from app.workers.contracts import ContractWorker

CORPUS = "synthetic-corpus-v1"
SECRET = "SENTINEL-SUPABASE-SERVICE-ROLE-9911"
# Uses the AI core's own deposit anchor ("tiền đặt cọc") so the topic is source-grounded and retrieval is not blocked.
DEPOSIT = (
    "Điều 1. Tiền đặt cọc. Bên B đặt cọc ba triệu đồng. "
    "Tiền đặt cọc không hoàn lại nếu Bên B hủy hợp đồng trước thời hạn."
)
DEPOSIT_FOCUS = "Tiền đặt cọc không hoàn lại nếu Bên B hủy hợp đồng trước thời hạn."
TERMINATION = "Điều 2. Chấm dứt. Hợp đồng chấm dứt khi hết hạn thuê."


class SyntheticOcr:
    """Picklable OCR stand-in. The page provenance hash is the SHA-256 of the file the adapter really wrote, exactly as
    the real extraction service binds pages to their source (it is not a value invented for the test). Records only
    the NAMES of credential-like environment variables in the child, never values or contract text."""

    def __init__(self, *, pages=None, quality="acceptable", ocr_error=None, marker=None, wrong_contract=False):
        # (category, retryable). The exception is built INSIDE the child: OcrProviderError has keyword-only arguments,
        # so an instance cannot be unpickled across the spawn boundary.
        self.pages, self.quality, self.ocr_error = pages, quality, ocr_error
        self.marker, self.wrong_contract = marker, wrong_contract

    def __call__(self):
        return self

    def extract(self, contract_id, path, content_type):
        if self.marker:
            names = sorted(k for k in os.environ if "SUPABASE" in k.upper() or "SERVICE_ROLE" in k.upper())
            with open(self.marker, "w", encoding="utf-8") as file:
                json.dump({"credential_variables": names}, file)
        if self.ocr_error is not None:
            from app.integrations.ai.gemini_ocr import OcrProviderError

            raise OcrProviderError(self.ocr_error[0], retryable=self.ocr_error[1])
        with open(path, "rb") as file:
            source_sha = hashlib.sha256(file.read()).hexdigest()
        texts = self.pages if self.pages is not None else [DEPOSIT + " " + TERMINATION]
        provenance = PageSourceProvenance(source_sha256=source_sha, content_type=content_type, provider="gemini",
                                          model="synthetic-ocr", prompt_version="synthetic-ocr-v1", attempts=1,
                                          latency_ms=0)
        return ContractExtractionResult(
            contract_id=uuid4() if self.wrong_contract else contract_id, ocr_run_id=uuid4(), method="ocr",
            input_quality=self.quality,
            pages=[ExtractedPage(page_number=n + 1, blocks=[ExtractedBlock(text=t)], provenance=provenance)
                   for n, t in enumerate(texts)],
            metadata=ExtractionMetadata(provider="gemini", model="synthetic-ocr", prompt_version="synthetic-ocr-v1",
                                        attempts=1, latency_ms=0),
        )


class SyntheticQueryGenerator:
    def __init__(self, queries=("tiền đặt cọc không hoàn lại",), tags=("deposit",)):
        self.queries, self.tags = tuple(queries), tuple(tags)

    def generate(self, clause):
        return LegalQueryGeneration(clause_id=clause.clause_id, status="ready", legal_issues=list(self.tags),
                                    queries=[LegalQuery(text=q) for q in self.queries])


class SyntheticReasoner:
    """Stands in for Gemini Risk Selection: returns a verbatim, schema-valid selection through the real AI core."""

    def generate_selection(self, clause, suggested_topics, references, *, window=None, admit=None, input_limit=None):
        from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
        from app.schemas.contract_risk_selection import RiskSelectionCandidate, RiskSelectionItem

        focus = DEPOSIT_FOCUS
        items = ([RiskSelectionItem(issue_code="deposit", risk_type="deposit_terms", focus_quote=focus)]
                 if focus in clause.source_text else [])
        # The real protocol charges a token count AND a generation for every successful call (two requests).
        return RiskSelectionResult(candidate=RiskSelectionCandidate(items=items, legal_notes=[]),
                                   input_tokens=120, output_tokens=40, request_count=2)


class SyntheticServiceFactory:
    """Child-side: composes the real AI-core service around the BROKERED repository only."""

    def __init__(self, namespace, queries=("tiền đặt cọc không hoàn lại",), tags=("deposit",), screening=True):
        self.namespace, self.queries, self.tags, self.screening = namespace, queries, tags, screening

    def __call__(self):
        return compose_review_service(
            self.namespace, provider=FakeProvider(), query_generator=SyntheticQueryGenerator(self.queries, self.tags),
            reasoner=SyntheticReasoner() if self.screening else None, repository=current_repository(),
        )


class LeakingGenerator(SyntheticQueryGenerator):
    """Module-level so the spawn can pickle it: the provider error carries a sentinel and the clause text."""

    def generate(self, clause):
        raise RuntimeError(f"provider said {SECRET} about {clause.source_text}")


class LeakingServiceFactory(SyntheticServiceFactory):
    def __call__(self):
        return compose_review_service(self.namespace, provider=FakeProvider(), query_generator=LeakingGenerator(),
                                      reasoner=None, repository=current_repository())


def current_repository():
    from app.integrations.ai.legal_rag_boundary import current_retrieval_repository

    return current_retrieval_repository()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def manifest(world, tmp_path):
    path = tmp_path / "approved-namespace.json"
    path.write_text(json.dumps({"namespace": world.namespace.model_dump(mode="json")}), encoding="utf-8")
    return path


def settings_for(world, manifest):
    from app.integrations.ai.legal_rag_parent import LegalRagRetrievalSettings

    return LegalRagRetrievalSettings(enabled=True, corpus_version=CORPUS, namespace_id=world.namespace.namespace_id,
                                     namespace_manifest=manifest)


def run_review(world, manifest, private_root, monkeypatch, *, ocr, retrieval_repo, queries=("tiền đặt cọc không hoàn lại",),
                tags=("deposit",), service_factory=None):
    repository = WorkerRepository()
    repository.task["corpus_version"] = CORPUS
    factory = service_factory or SyntheticServiceFactory(world.namespace, queries, tags)
    adapter = RealLegalRagAIAdapter(extractor_factory=ocr, service_factory=factory)
    retrieval = build_retrieval_factory(settings_for(world, manifest), client_factory=lambda: "client",
                                        repository_factory=lambda client, db: retrieval_repo)
    monkeypatch.setenv("AI_WORKSPACE_ROOT", str(private_root))
    worker = ContractWorker(repository, FakeStorage(), adapter, ReviewSettings(),
                            cleanup_workspaces=lambda contract: None,
                            retrieval_factory=retrieval, retrieval_timeout_seconds=5.0)
    worker.review_once()
    return repository


def finish_of(repository):
    return next((p for name, p in repository.calls if name == "finish_review_job"), None)


def retry_of(repository):
    return next((p for name, p in repository.calls if name == "retry_review_job"), None)


def assert_no_legal_citation(report):
    for finding in report.findings:
        assert finding.legal_references == []
    assert report.overall_assessment.overall_risk_level == "undetermined"


# --- happy path and retrieval outcomes -------------------------------------------------------------------------
def test_happy_path_through_the_real_spawn_produces_a_validated_report_without_citations(
        world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr()
    retrieval_repo = FakeRepository(world, dense=list(world.items)[:3])
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr, retrieval_repo=retrieval_repo)
    finish = finish_of(repo)
    assert finish is not None and finish["p_status"] == "completed", "every clause was screened: nothing to disclose"
    assert finish["p_error_code"] is None
    report = ContractReviewReport.model_validate(finish["p_report"])  # the backend's own schema, not a mock
    assert report.corpus_version == CORPUS
    assert_no_legal_citation(report)
    assert report.findings, "the synthetic deposit risk must reach the report through the real AI core"
    for finding in report.findings:
        assert UNVERIFIED_BASIS in finding.limitations  # the backend's own marker for "no verified legal basis"
    assert UNVERIFIED_BASIS in report.overall_assessment.limitations
    deposit = next(f for f in report.findings if f.category == "deposit")
    assert deposit.contract_quote.quote_status == "verified" and deposit.contract_quote.page == 1
    assert retrieval_repo.count("search") >= 1  # retrieval really went through the parent-owned broker


def test_empty_legal_retrieval_still_completes_with_every_finding_marked_unverified(
        world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr()
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    report = ContractReviewReport.model_validate(finish_of(repo)["p_report"])
    assert_no_legal_citation(report)
    for finding in report.findings:
        assert UNVERIFIED_BASIS in finding.limitations


def test_the_child_reaches_retrieval_only_through_the_broker_and_holds_no_database_credential(
        world, manifest, private_root, monkeypatch, tmp_path):
    marker = tmp_path / "child-env.json"
    ocr = SyntheticOcr(marker=str(marker))
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", SECRET)
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    assert json.loads(marker.read_text(encoding="utf-8")) == {"credential_variables": []}
    assert SECRET not in json.dumps(repo.calls, default=str)  # the secret never reaches the review repository


# --- failures and boundaries ---------------------------------------------------------------------------------
def test_a_retryable_ocr_failure_requests_a_retry_and_persists_no_report(world, manifest, private_root, monkeypatch):

    repository = WorkerRepository()
    ocr = SyntheticOcr(ocr_error=("timeout", True))
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    assert retry_of(repo) is not None and finish_of(repo) is None and repo.report is None
    assert repository.report is None


def test_a_non_retryable_ocr_failure_fails_the_review_without_a_report(world, manifest, private_root, monkeypatch):

    ocr = SyntheticOcr(ocr_error=("refused", False))
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    finish = finish_of(repo)
    assert finish["p_status"] == "failed" and finish["p_report"] is None


def test_an_unreadable_document_needs_attention_and_has_no_report(world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr(quality="unreadable")
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    finish = finish_of(repo)
    assert finish["p_status"] == "needs_attention" and finish["p_error_code"] == "DOCUMENT_UNREADABLE"
    assert finish["p_report"] is None


def test_a_contract_identity_mismatch_is_rejected_and_never_reported(world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr(wrong_contract=True)  # an extraction for ANOTHER contract
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    finish = finish_of(repo)
    assert finish["p_status"] == "failed" and finish["p_report"] is None


def test_text_dropped_before_the_first_article_is_disclosed_as_degraded(world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr(pages=["Mở đầu hợp đồng quan trọng. " + DEPOSIT])
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                      retrieval_repo=FakeRepository(world, dense=[]))
    finish = finish_of(repo)
    assert finish["p_status"] == "needs_attention" and finish["p_report"]["input_quality"] == "degraded"


def test_a_lease_lost_before_the_retrieval_read_means_no_database_read_and_no_report(
        world, manifest, private_root, monkeypatch):
    ocr = SyntheticOcr()
    retrieval_repo = FakeRepository(world, dense=list(world.items)[:3])
    original = WorkerRepository.rpc

    def rpc(self, name, **parameters):
        if name == "record_review_component_event" and parameters["p_event"].get("metadata", {}).get(
                "embedding_namespace_id"):
            return False  # the database refuses the retrieval receipt: lease/execution no longer current
        return original(self, name, **parameters)

    monkeypatch.setattr(WorkerRepository, "rpc", rpc)
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr, retrieval_repo=retrieval_repo)
    finish = finish_of(repo)
    assert retrieval_repo.calls == [] and repo.report is None
    assert finish is None or (finish["p_status"] == "failed" and finish["p_report"] is None)


def test_a_hung_legal_retrieval_is_abandoned_at_its_timeout_and_the_review_still_finishes_safely(
        world, manifest, private_root, monkeypatch):
    import time

    ocr = SyntheticOcr()
    slow = SlowRepository(world, dense=[])
    started = time.monotonic()
    repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr, retrieval_repo=slow)
    slow.release.set()
    assert time.monotonic() - started < 60
    finish = finish_of(repo)
    # The legal retrieval never returned, so the clause's legal context is missing: the report must say so.
    assert finish is not None and finish["p_status"] == "needs_attention"
    assert_no_legal_citation(ContractReviewReport.model_validate(finish["p_report"]))


def test_a_provider_error_carrying_a_sentinel_leaks_nothing_into_the_report_or_logs(
        world, manifest, private_root, monkeypatch, caplog):
    ocr = SyntheticOcr()
    with caplog.at_level(logging.DEBUG):
        repo = run_review(world, manifest, private_root, monkeypatch, ocr=ocr,
                          retrieval_repo=FakeRepository(world, dense=[]),
                          service_factory=LeakingServiceFactory(world.namespace))
    finish = finish_of(repo)
    assert finish["p_status"] == "failed" and finish["p_report"] is None
    assert SECRET not in json.dumps(repo.calls, default=str) and SECRET not in caplog.text
    assert "Điều 1" not in caplog.text


def test_the_adapter_that_crosses_the_boundary_is_picklable_without_secrets(world, manifest):
    adapter = RealLegalRagAIAdapter(extractor_factory=SyntheticOcr(),
                                    service_factory=SyntheticServiceFactory(world.namespace))
    payload = pickle.dumps(adapter)
    assert SECRET.encode() not in payload and b"service_role" not in payload.lower()
