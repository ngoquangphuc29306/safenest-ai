"""T9: the real adapter's candidate generator builds the coverage draft for v1.1 and leaves v1.0 exactly as before."""

from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.real_legal_rag_adapter import (
    ServiceCandidateGenerator,
    compose_review_service,
)
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.services.coverage_validation import validate_coverage
from app.services.report_bridge import bridge_risk_report
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World
from app.tests.coverage_fixtures import PerfectModel, case_b_blocks, make_extraction

DEGRADED, ACCEPTABLE = InputQualityEnum.DEGRADED, InputQualityEnum.ACCEPTABLE


def generate(tmp_path, version, pages=None, **model):
    world = World(tmp_path)
    fake = PerfectModel(**model)

    def service():
        return compose_review_service(world.namespace, provider=FakeProvider(), query_generator=fake, reasoner=fake,
                                      repository=FakeRepository(world, dense=list(world.items)[:3]))

    extraction = make_extraction(pages if pages is not None else case_b_blocks())
    context = AnalysisContext(uuid4(), extraction.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "w",
                              schema_version=version)
    return extraction, ServiceCandidateGenerator(service)(extraction, context, regeneration=False), service


def check_draft(extraction, assessment):
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    quotes = [type("Q", (), {"text": f["quote_candidate_text"], "page": f["quote_candidate_page"]})()
              for f in assessment.candidate["findings"]]
    validate_coverage(assessment.coverage_draft, pages=evidence.pages, uncertain_pages=evidence.uncertain_pages,
                      finding_quotes=quotes, input_quality=assessment.input_quality)


def test_v1_0_path_is_unchanged(tmp_path):
    extraction, assessment, service = generate(tmp_path, "1.0")
    assert assessment.coverage_draft is None and assessment.input_quality == DEGRADED  # title before Điều 1, as before
    from app.services.contract_legal_retrieval import extract_contract_clauses

    clauses = extract_contract_clauses(extraction)
    report, _ = service().review_clauses_traced(clauses, contract_id=extraction.contract_id, ocr_run_id=extraction.ocr_run_id)
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    expected = bridge_risk_report(report, contract_id=extraction.contract_id, pages=evidence.pages, input_quality=DEGRADED,
                                  uncertain_pages=evidence.uncertain_pages)
    assert assessment.candidate == expected.candidate


def test_v1_1_title_only_preamble_is_acceptable_when_everything_is_complete(tmp_path):
    extraction, assessment, _ = generate(tmp_path, "1.1")
    draft = assessment.coverage_draft
    assert len(draft.entries) == 5 and draft.extraction.preamble.classification == "title_only"
    assert assessment.input_quality == ACCEPTABLE
    check_draft(extraction, assessment)


def test_v1_1_substantive_preamble_degrades(tmp_path):
    extraction, assessment, _ = generate(tmp_path, "1.1", case_b_blocks(title="Bên B phải trả phí dịch vụ 200.000 đồng"))
    assert assessment.coverage_draft.extraction.preamble.classification == "substantive"
    assert assessment.input_quality == DEGRADED
    check_draft(extraction, assessment)


@pytest.mark.parametrize("model", [{"paraphrase": ("deposit",)}, {"paraphrase": ("compensation",)}, {"omit": ("deposit",)}])
def test_v1_1_quality_is_floored_before_parent_validation(tmp_path, model):
    """M7 guard: the generator applies min(bridge quality, coverage floor), so the parent never sees an inconsistent pair."""
    extraction, assessment, _ = generate(tmp_path, "1.1", **model)
    check_draft(extraction, assessment)


def test_v1_1_never_raises_the_extraction_quality(tmp_path):
    extraction = make_extraction(case_b_blocks(title=False))
    degraded = type(extraction).model_validate({**extraction.model_dump(), "input_quality": "degraded"})
    world = World(tmp_path)
    fake = PerfectModel()
    generator = ServiceCandidateGenerator(lambda: compose_review_service(
        world.namespace, provider=FakeProvider(), query_generator=fake, reasoner=fake,
        repository=FakeRepository(world, dense=list(world.items)[:3])))
    context = AnalysisContext(uuid4(), degraded.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "w", schema_version="1.1")
    assert generator(degraded, context, regeneration=False).input_quality == DEGRADED
