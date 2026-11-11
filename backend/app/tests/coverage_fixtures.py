"""Test-only fixtures for the Coverage Ledger: the synthetic Case B contract run through the REAL AI core and Report Bridge
with a deterministic fake model. No network, no Gemini, no database. Runtime code must never import this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.gemini_legal_reasoning import RiskSelectionResult
from app.integrations.ai.real_legal_rag_adapter import compose_review_service
from app.schemas.contract_legal_queries import ContractClause, LegalQuery, LegalQueryGeneration
from app.schemas.contract_risk_selection import RiskSelectionCandidate, RiskSelectionItem
from app.schemas.extractions import (
    ContractExtractionResult,
    ExtractedBlock,
    ExtractedPage,
    ExtractionMetadata,
    PageSourceProvenance,
    UncertaintySpan,
)
from app.schemas.mvp_contract_review import MvpContractRiskReport
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.report_bridge import BridgeResult, bridge_risk_report
from app.tests.ai.legal_rag_world import FakeProvider, FakeRepository, World
from scripts.mvp_real_ai_e2e import CASES

CANARY = "CANARY-9f3"  # appended to a model quote that is not in the contract; must never reach a ledger or report
TITLE = "HỢP ĐỒNG THUÊ PHÒNG TRỌ (MẪU TỔNG HỢP)"
# (risk_type, verbatim risky sentence of Case B)
RISKS = {
    "deposit": ("deposit_terms", "Bên A không hoàn lại tiền cọc trong bất kỳ trường hợp nào."),
    "price_change": ("price_change", "Bên A có quyền tăng giá thuê bất cứ lúc nào mà không cần báo trước cho Bên B."),
    "termination": ("termination_exit",
                    "Bên A được đơn phương chấm dứt hợp đồng và lấy lại phòng bất cứ lúc nào, không cần báo trước và không bồi thường."),
    "compensation": ("penalty_or_compensation", "Bên B tự ý rời đi phải trả phạt bằng sáu tháng tiền thuê."),
    "privacy": ("entry_privacy", "Bên A được tự do vào phòng của Bên B vào mọi thời điểm, kể cả khi Bên B không có mặt."),
}
_QUERY_TOPICS = ("deposit", "termination", "compensation", "privacy")


class PerfectModel:
    """Fake Gemini risk selection AND query generation. ``paraphrase``: quote a sentence that is not in the contract (the AI core
    rejects it); ``omit``: do not select that risk at all."""

    def __init__(self, paraphrase=(), omit=()):
        self.paraphrase, self.omit = set(paraphrase), set(omit)

    def generate_selection(self, clause, suggested_topics, references, *, window=None, admit=None, input_limit=None):
        items = []
        for code, (risk_type, sentence) in RISKS.items():
            if sentence in clause.source_text and code not in self.omit:
                quote = f"{sentence[:-1]} {CANARY}." if code in self.paraphrase else sentence
                items.append(RiskSelectionItem(issue_code=code, risk_type=risk_type, focus_quote=quote))
        return RiskSelectionResult(candidate=RiskSelectionCandidate(items=items, legal_notes=[]), input_tokens=100,
                                   output_tokens=40, request_count=2)

    def generate(self, clause):
        tags = [c for c, (_, s) in RISKS.items() if s in clause.source_text and c in _QUERY_TOPICS]
        if not tags:
            return LegalQueryGeneration(clause_id=clause.clause_id, status="insufficient_context", legal_issues=[], queries=[])
        return LegalQueryGeneration(clause_id=clause.clause_id, status="ready", legal_issues=tags,
                                    queries=[LegalQuery(text="điều kiện hoàn trả tiền cọc")])


def case_b_blocks(*, title: bool | str = True, drop=()) -> list[list[str]]:
    """One page: an optional preamble block, then one block per Case B article. ``drop`` removes articles by number."""
    blocks = [f"{heading}\n{body}" for number, (heading, body) in enumerate(CASES["B"][1], start=1) if number not in drop]
    if title:
        blocks.insert(0, TITLE if title is True else title)
    return [blocks]


def make_extraction(pages: list[list[str]], *, uncertain: tuple | None = None) -> ContractExtractionResult:
    """``uncertain`` = (page_index, block_index, start, end) of one illegible span, or a list of such tuples."""
    marks = [uncertain] if uncertain and isinstance(uncertain[0], int) else list(uncertain or [])
    provenance = PageSourceProvenance(source_sha256="a" * 64, content_type="image/png", provider="gemini", model="m",
                                      prompt_version="p", attempts=1, latency_ms=0)
    built = []
    for page_index, texts in enumerate(pages):
        blocks = []
        for block_index, text in enumerate(texts):
            spans = [UncertaintySpan(start_offset=mark[2], end_offset=mark[3], kind="illegible")
                     for mark in marks if tuple(mark[:2]) == (page_index, block_index)]
            blocks.append(ExtractedBlock(text=text, uncertainty_spans=spans))
        built.append(ExtractedPage(page_number=page_index + 1, blocks=blocks, provenance=provenance))
    return ContractExtractionResult(contract_id=uuid4(), ocr_run_id=uuid4(), method="ocr", input_quality="acceptable", pages=built,
                                    metadata=ExtractionMetadata(provider="gemini", model="m", prompt_version="p", attempts=1,
                                                                latency_ms=0))


@dataclass(frozen=True)
class CaseRun:
    extraction: ContractExtractionResult
    clauses: list[ContractClause]
    report: MvpContractRiskReport
    bridged: BridgeResult
    pages: dict[int, str]
    uncertain_pages: tuple[int, ...]


def run_case(tmp_path: Path, pages: list[list[str]] | None = None, *, paraphrase=(), omit=(), reasoner=True,
             uncertain=None) -> CaseRun:
    extraction = make_extraction(pages if pages is not None else case_b_blocks(), uncertain=uncertain)
    clauses = extract_contract_clauses(extraction)
    world = World(tmp_path)
    model = PerfectModel(paraphrase, omit)
    service = compose_review_service(world.namespace, provider=FakeProvider(), query_generator=model,
                                     reasoner=model if reasoner else None,
                                     repository=FakeRepository(world, dense=list(world.items)[:3]))
    report, _, _ = service.review_clauses_diagnosed(clauses, contract_id=extraction.contract_id, ocr_run_id=extraction.ocr_run_id)
    evidence = evidence_from_extraction(extraction, contract_id=extraction.contract_id, evidence_sufficient=False,
                                        assessed_risk=OverallRiskLevelEnum.UNDETERMINED)
    bridged = bridge_risk_report(report, contract_id=extraction.contract_id, pages=evidence.pages,
                                 input_quality=InputQualityEnum.ACCEPTABLE, uncertain_pages=evidence.uncertain_pages)
    return CaseRun(extraction, clauses, report, bridged, dict(evidence.pages), tuple(evidence.uncertain_pages))
