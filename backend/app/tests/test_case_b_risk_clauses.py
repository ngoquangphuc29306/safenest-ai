"""Case B (risky deposit/termination contract) through the REAL AI core, Report Bridge and backend validation, with a deterministic model.

No Gemini, no network, no database: the model is a fake whose selections are exactly what a perfect model would return for the five risky
sentences, so these tests separate "the model did not detect" from "the pipeline lost or downgraded". They also pin the boundary the product
promises: contract-based attention points are shown, nothing is graded or cited beyond what the contract and verified law support.
"""

import re
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.integrations.ai.real_legal_rag_adapter import analysed_completely, compose_review_service
from app.schemas.contract_legal_queries import LegalQuery, LegalQueryGeneration
from app.schemas.contract_risk_selection import RiskSelectionCandidate, RiskSelectionItem
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    PageSourceProvenance,
)
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.services.report_bridge import bridge_risk_report
from app.services.review_quotes import appears_verbatim
from app.services.review_reports import generate_validated_report
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World
from scripts.mvp_real_ai_e2e import CASES

# (issue_code, risk_type, the verbatim risky sentence of Case B)
RISKS = {
    "deposit": ("deposit_terms", "Bên A không hoàn lại tiền cọc trong bất kỳ trường hợp nào."),
    "price_change": ("price_change", "Bên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B."),
    "termination": ("termination_exit", "Bên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường."),
    "compensation": ("penalty_or_compensation", "Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê."),
    "privacy": ("entry_privacy", "Bên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt."),
}


class PerfectModel:
    """Stands in for Gemini risk selection AND query generation. ``paraphrase`` makes the model quote a sentence that is not in the contract."""

    def __init__(self, paraphrase=()):
        self.paraphrase = set(paraphrase)

    def generate_selection(self, clause, suggested_topics, references, *, window=None, admit=None, input_limit=None):
        items = []
        for code, (risk_type, sentence) in RISKS.items():
            if sentence in clause.source_text:
                quote = sentence.replace("không hoàn lại tiền cọc", "không hoàn trả tiền đặt cọc") if code in self.paraphrase else sentence
                items.append(RiskSelectionItem(issue_code=code, risk_type=risk_type, focus_quote=quote))
        return RiskSelectionResult(candidate=RiskSelectionCandidate(items=items, legal_notes=[]), input_tokens=100, output_tokens=40,
                                   request_count=2)

    def generate(self, clause):
        tags = [c for c, (_, s) in RISKS.items() if s in clause.source_text and c in ("deposit", "termination", "compensation", "privacy")]
        if not tags:
            return LegalQueryGeneration(clause_id=clause.clause_id, status="insufficient_context", legal_issues=[], queries=[])
        return LegalQueryGeneration(clause_id=clause.clause_id, status="ready", legal_issues=tags,
                                    queries=[LegalQuery(text="điều kiện hoàn trả tiền cọc")])


def extraction_of(articles, *, title=True):
    provenance = PageSourceProvenance(source_sha256="a" * 64, content_type="image/png", provider="gemini", model="m", prompt_version="p",
                                      attempts=1, latency_ms=0)
    blocks = ([ExtractedBlock(text="HỢP ĐỒNG THUÊ PHÒNG TRỌ (MẪU TỔNG HỢP)")] if title else [])
    blocks += [ExtractedBlock(text=f"{heading}\n{body}") for heading, body in articles]
    return ContractExtractionResult(
        contract_id=uuid4(), ocr_run_id=uuid4(), method="ocr", input_quality="acceptable",
        pages=[ExtractedPage(page_number=1, blocks=blocks, provenance=provenance)],
        metadata=ExtractionMetadata(provider="gemini", model="m", prompt_version="p", attempts=1, latency_ms=0))


def run_pipeline(tmp_path, *, paraphrase=(), title=True):
    extraction = extraction_of(CASES["B"][1], title=title)
    clauses = extract_contract_clauses(extraction)
    world = World(tmp_path)
    model = PerfectModel(paraphrase)
    service = compose_review_service(world.namespace, provider=FakeProvider(), query_generator=model, reasoner=model,
                                     repository=FakeRepository(world, dense=list(world.items)[:3]))
    report, _, _ = service.review_clauses_diagnosed(clauses, contract_id=extraction.contract_id, ocr_run_id=extraction.ocr_run_id)
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    quality = InputQualityEnum.ACCEPTABLE if analysed_completely(extraction, clauses) else InputQualityEnum.DEGRADED
    bridged = bridge_risk_report(report, contract_id=extraction.contract_id, pages=evidence.pages, input_quality=quality,
                                 uncertain_pages=evidence.uncertain_pages)

    class Adapter:
        def analyze(self, context, *, regeneration=False):
            return bridged.to_pipeline_output()

    context = AnalysisContext(uuid4(), extraction.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "w", uuid4())
    final, status = generate_validated_report(Adapter(), context, lambda keywords, corpus: [], candidate_attempts=1)
    return SimpleResult(extraction, clauses, report, final, status, evidence)


class SimpleResult:
    def __init__(self, extraction, clauses, report, final, status, evidence):
        self.extraction, self.clauses, self.report, self.final, self.status, self.evidence = extraction, clauses, report, final, status, evidence


@pytest.fixture
def perfect(tmp_path):
    return run_pipeline(tmp_path)


def test_all_five_risky_sentences_reach_the_report_as_contract_based_attention_points(perfect):
    codes = {risk.issue_code for item in perfect.report.items for risk in item.potential_risks}
    assert codes == set(RISKS)  # deposit, price_change, termination, compensation, privacy: none lost by the AI core
    by_category = [(f.category.value, f.title) for f in perfect.final.findings]
    assert [c for c, _ in by_category] == ["deposit", "rent_and_fees", "other", "other"]
    assert "Phạt, bồi thường" in by_category[2][1] and "Chấm dứt hợp đồng" in by_category[2][1]  # one clause, two risks: kept together
    assert "Vào phòng" in by_category[3][1]


@pytest.mark.parametrize("code", sorted(RISKS))
def test_each_risky_sentence_is_inside_a_finding_quote_taken_verbatim_from_the_contract(perfect, code):
    sentence = RISKS[code][1]
    carrying = [f for f in perfect.final.findings if f.contract_quote.text and sentence in f.contract_quote.text]
    assert len(carrying) == 1
    assert appears_verbatim(carrying[0].contract_quote.text, perfect.evidence.pages)


def test_nothing_is_graded_or_cited_beyond_the_contract_the_boundary_the_product_promises(perfect):
    final = perfect.final
    assert all(f.severity.value == "informational" for f in final.findings)  # the AI core grades nothing: a product decision
    assert final.overall_assessment.overall_risk_level == "undetermined"
    assert all(f.legal_references == [] for f in final.findings)
    text = final.model_dump_json()
    assert not re.search(r"(Bộ luật|Nghị định|Luật Nhà ở|Điều \d+ (?:Bộ|Luật))", text)  # no invented source
    assert any("không trích dẫn văn bản pháp luật" in line for line in final.overall_assessment.limitations)
    assert all(UNVERIFIED_BASIS in f.limitations for f in final.findings)  # the backend marks every finding as legally unverified


def test_the_title_before_article_one_is_what_makes_the_input_degraded(tmp_path, perfect):
    assert perfect.final.input_quality == "degraded" and perfect.status == "needs_attention"
    assert analysed_completely(perfect.extraction, perfect.clauses) is False
    clean = run_pipeline(tmp_path / "clean", title=False) if (tmp_path / "clean").mkdir() is None else None
    assert analysed_completely(clean.extraction, clean.clauses) is True
    assert clean.final.input_quality == "acceptable" and clean.status == "completed"


def test_a_risk_the_model_quotes_wrongly_is_not_invented_and_the_gap_is_disclosed(tmp_path):
    result = run_pipeline(tmp_path, paraphrase=("deposit",))
    categories = [f.category.value for f in result.final.findings]
    assert "deposit" not in categories and len(categories) == 3  # exactly the live Case B shape: the deposit warning is not shown
    limitations = " ".join(result.final.overall_assessment.limitations)
    assert "chưa được sàng lọc đầy đủ" in limitations and "AI_RISK_ITEM_REJECTED" in limitations  # ...but the report says it is incomplete
    assert len(result.final.overall_assessment.limitations) == 7  # the same count the live Case B report carried
    assert all(f.legal_references == [] for f in result.final.findings)
