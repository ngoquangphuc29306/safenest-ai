"""Real Legal RAG adapter: unit behaviour without spawn, network, or credentials.

Synthetic contracts only. Every provider and repository here is a fake defined at module level so that the spawn
tests can pickle it. No Gemini, no Supabase.
"""

# pickle here is only the spawn bootstrap contract: the parent pickles its own trusted adapter for a child it starts.
# No test unpickles data from an untrusted source; round-trips below are on objects this test just created.
import pickle
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.extraction_adapter import CandidateAssessment, ExtractionReviewAdapter
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
)
from app.schemas.mvp_contract_review import MvpContractRiskReport
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum

CONTRACT = "Điều 1. Đặt cọc. Bên B đặt cọc ba triệu đồng. Điều 2. Chấm dứt. Hợp đồng chấm dứt khi hết hạn."
SECRET = "SENTINEL-SUPABASE-SERVICE-ROLE-7788"


def extraction(contract_id, *, pages=None, quality="acceptable"):
    texts = pages if pages is not None else [CONTRACT]
    return ContractExtractionResult(
        contract_id=contract_id, ocr_run_id=uuid4(), method="ocr",
        input_quality=quality,
        pages=[ExtractedPage(page_number=index + 1, blocks=[ExtractedBlock(text=text)])
               for index, text in enumerate(texts)],
        metadata=ExtractionMetadata(provider="gemini", model="synthetic-ocr", prompt_version="v1", attempts=1,
                                    latency_ms=0),
    )


def context(contract_id, *, work_dir=None):
    return AnalysisContext(uuid4(), contract_id, "synthetic-corpus-v1", b"synthetic", "image/png", 60,
                           work_dir=work_dir)


class FakeExtractor:
    def __init__(self, result):
        self.result = result

    def extract(self, contract_id, path, content_type):
        return self.result.model_copy(deep=True)


class FakeExtractorFactory:
    def __init__(self, result):
        self.result = result

    def __call__(self):
        return FakeExtractor(self.result)


class FakeService:
    """Stands in for MvpContractReviewService: returns an empty AI-core report for the given identity."""

    def __init__(self, status="insufficient_information"):
        self.status = status
        self.calls = []

    def review_clauses_traced(self, clauses, *, contract_id, ocr_run_id):
        self.calls.append(len(clauses))
        report = MvpContractRiskReport(contract_id=contract_id, ocr_run_id=ocr_run_id, status=self.status, items=[])
        return report, []


def service_factory_empty():
    return FakeService()


def run_generator(tmp_path, result, contract_id, *, service=None):
    from app.integrations.ai.real_legal_rag_adapter import ServiceCandidateGenerator

    generator = ServiceCandidateGenerator(lambda: service or FakeService())
    adapter = ExtractionReviewAdapter(FakeExtractorFactory(result), generator)
    return adapter.analyze(context(contract_id, work_dir=str(tmp_path)))


# --- the seam accepts an assessed input quality, and only a downgrade ------------------------------------------
def test_candidate_assessment_can_carry_the_bridge_quality():
    assert CandidateAssessment({}, False, OverallRiskLevelEnum.UNDETERMINED).input_quality is None


def test_an_assessment_quality_downgrades_the_evidence_it_is_reported_with(tmp_path):
    contract = uuid4()
    result = extraction(contract)

    def generate(extracted, ctx, *, regeneration):
        return CandidateAssessment({"findings": []}, False, OverallRiskLevelEnum.UNDETERMINED,
                                   input_quality=InputQualityEnum.DEGRADED)

    adapter = ExtractionReviewAdapter(FakeExtractorFactory(result), generate)
    output = adapter.analyze(context(contract, work_dir=str(tmp_path)))
    assert output.evidence.input_quality == InputQualityEnum.DEGRADED


def test_an_assessment_can_never_upgrade_the_extraction_quality(tmp_path):
    contract = uuid4()
    result = extraction(contract, quality="degraded")

    def generate(extracted, ctx, *, regeneration):
        return CandidateAssessment({"findings": []}, False, OverallRiskLevelEnum.UNDETERMINED,
                                   input_quality=InputQualityEnum.ACCEPTABLE)

    adapter = ExtractionReviewAdapter(FakeExtractorFactory(result), generate)
    with pytest.raises(ValueError):
        adapter.analyze(context(contract, work_dir=str(tmp_path)))


# --- the real generator ----------------------------------------------------------------------------------------
def test_a_readable_contract_without_article_structure_is_degraded_never_completed(tmp_path):
    contract = uuid4()
    output = run_generator(tmp_path, extraction(contract, pages=["Không có điều khoản nào ở đây cả."]), contract)
    assert output.evidence.input_quality == InputQualityEnum.DEGRADED


def test_text_before_the_first_article_is_never_silently_dropped(tmp_path):
    contract = uuid4()
    pages = ["Mở đầu hợp đồng quan trọng. Điều 1. Đặt cọc. Bên B đặt cọc ba triệu đồng."]
    output = run_generator(tmp_path, extraction(contract, pages=pages), contract)
    assert output.evidence.input_quality == InputQualityEnum.DEGRADED


def test_a_readable_contract_with_articles_keeps_its_quality_and_the_service_sees_the_clauses(tmp_path):
    contract = uuid4()
    service = FakeService()
    output = run_generator(tmp_path, extraction(contract), contract, service=service)
    assert service.calls and service.calls[0] >= 1
    assert output.evidence.input_quality == InputQualityEnum.ACCEPTABLE


def test_the_candidate_is_identical_to_the_bridge_and_carries_no_legal_reference(tmp_path):
    contract = uuid4()
    output = run_generator(tmp_path, extraction(contract), contract)
    assert output.candidate["findings"] == []
    assert output.candidate["overall_limitations"]  # the bridge's unverified-source statements are present
    assert all("legal_references" not in f for f in output.candidate["findings"])
    assert output.evidence.assessed_risk == OverallRiskLevelEnum.UNDETERMINED
    assert output.evidence.evidence_sufficient is False


def test_the_evidence_pages_are_exactly_the_extraction_pages(tmp_path):
    contract = uuid4()
    pages = ["Điều 1. Đặt cọc. Bên B đặt cọc ba triệu đồng.", "Điều 2. Chấm dứt. Hợp đồng chấm dứt khi hết hạn."]
    output = run_generator(tmp_path, extraction(contract, pages=pages), contract)
    assert output.evidence.pages == {1: pages[0], 2: pages[1]}


def test_a_report_about_another_contract_is_refused(tmp_path):
    contract = uuid4()
    other = uuid4()
    wrong = FakeService()
    wrong.review_clauses_traced = lambda clauses, *, contract_id, ocr_run_id: (
        MvpContractRiskReport(contract_id=other, ocr_run_id=ocr_run_id, status="insufficient_information", items=[]),
        [])
    from app.services.report_bridge import ReportBridgeError

    with pytest.raises(ReportBridgeError):
        run_generator(tmp_path, extraction(contract), contract, service=wrong)


def test_an_extraction_for_another_contract_is_refused_before_any_review(tmp_path):
    from app.integrations.ai.real_legal_rag_adapter import ServiceCandidateGenerator

    contract = uuid4()
    service = FakeService()
    generator = ServiceCandidateGenerator(lambda: service)
    with pytest.raises(ValueError):
        generator(extraction(uuid4()), context(contract), regeneration=False)
    assert service.calls == []


# --- process boundary and secrets ------------------------------------------------------------------------------
def test_the_adapter_pickles_without_any_client_and_only_with_its_declared_settings():
    from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter

    adapter = RealLegalRagAIAdapter(extractor_factory=FakeExtractorFactory(extraction(uuid4())),
                                    service_factory=service_factory_empty)
    payload = pickle.dumps(adapter)
    assert SECRET.encode() not in payload
    assert b"supabase" not in payload.lower()
    restored = pickle.loads(payload)
    assert isinstance(restored, RealLegalRagAIAdapter)


def test_the_generator_forgets_its_service_when_pickled_so_no_provider_state_crosses_a_child():
    from app.integrations.ai.real_legal_rag_adapter import ServiceCandidateGenerator

    generator = ServiceCandidateGenerator(service_factory_empty)
    generator._service = object()  # a service a previous child built
    restored = pickle.loads(pickle.dumps(generator))
    assert restored._service is None


def test_the_real_adapter_matches_the_backend_adapter_protocol():
    from app.integrations.ai.real_legal_rag_adapter import RealLegalRagAIAdapter

    adapter = RealLegalRagAIAdapter(extractor_factory=FakeExtractorFactory(extraction(uuid4())),
                                    service_factory=service_factory_empty)
    assert callable(adapter.analyze)
    import inspect

    parameters = inspect.signature(adapter.analyze).parameters
    assert list(parameters) == ["context", "regeneration"]
    assert parameters["regeneration"].default is False and parameters["regeneration"].kind is inspect.Parameter.KEYWORD_ONLY


# --- feature gate: off unless explicitly enabled ---------------------------------------------------------------
def test_the_factory_refuses_to_build_unless_explicitly_enabled(monkeypatch):
    from app.integrations.ai.real_legal_rag_adapter import create_real_legal_rag_adapter

    monkeypatch.delenv("REAL_LEGAL_RAG_AI_ENABLED", raising=False)
    with pytest.raises(ValueError) as caught:
        create_real_legal_rag_adapter()
    assert "REAL_LEGAL_RAG_AI_ENABLED" in str(caught.value)
    monkeypatch.setenv("REAL_LEGAL_RAG_AI_ENABLED", "yes")
    with pytest.raises(ValueError):
        create_real_legal_rag_adapter()
