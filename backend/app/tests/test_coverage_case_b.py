"""Milestone 1 acceptance: Case B and OCR boundary cases through the real AI core, Report Bridge, backend report validation
(findings) and the Coverage Ledger (builder -> parent validation -> finalize). Offline: no database, Docker or Gemini."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.integrations.ai.adapter import AnalysisContext
from app.schemas.coverage import (
    COVERAGE_REASON_ORDER,
    CoverageEntry,
    CoverageExtraction,
    CoverageLedger,
    CoveragePreamble,
    CoverageQuote,
    CoverageSpan,
    summarize,
)
from app.schemas.reviews import InputQualityEnum
from app.services import coverage_text
from app.services.coverage_ledger import build_coverage_draft, quality_floor
from app.services.coverage_validation import finalize_coverage
from app.services.legal_resolver import UNVERIFIED_BASIS
from app.services.review_quotes import appears_verbatim
from app.services.review_reports import generate_validated_report
from app.tests.coverage_fixtures import CANARY, RISKS, case_b_blocks, run_case

BACKEND = Path(__file__).resolve().parents[1]


def review(tmp_path, pages=None, **kw):
    """Report (findings, validated by the backend) + finalized ledger, with the quality the coverage allows."""
    run = run_case(tmp_path, pages, **kw)
    draft = build_coverage_draft(report=run.report, clauses=run.clauses, extraction=run.extraction, pages=run.pages,
                                 uncertain_pages=run.uncertain_pages, finding_clause_ids=run.bridged.finding_clause_ids,
                                 presentation_excluded=run.bridged.presentation_excluded_clause_ids)
    floor = quality_floor(draft)
    quality = InputQualityEnum.DEGRADED if InputQualityEnum.DEGRADED in (floor, run.bridged.evidence.input_quality) else floor
    bridged = run.bridged.to_pipeline_output()
    output = replace(bridged, evidence=replace(bridged.evidence, input_quality=quality))

    class Adapter:
        def analyze(self, context, *, regeneration=False):
            return output

    context = AnalysisContext(uuid4(), run.extraction.contract_id, "dev-legal-rag-local", b"", "image/png", 60, "w", uuid4())
    report, status = generate_validated_report(Adapter(), context, lambda keywords, corpus: [], candidate_attempts=1)
    ledger = finalize_coverage(draft, finding_ids=[f.finding_id for f in report.findings], pages=run.pages,
                               uncertain_pages=run.uncertain_pages, finding_quotes=[f.contract_quote for f in report.findings],
                               input_quality=report.input_quality)
    return report, status, ledger


def by_article(ledger):
    return {item.article_number: item for item in ledger.items}


def assert_no_legal_escalation(report):
    assert all(f.severity.value == "informational" and f.legal_references == [] for f in report.findings)
    assert all(UNVERIFIED_BASIS in f.limitations for f in report.findings)
    assert report.overall_assessment.overall_risk_level == "undetermined"


def test_case_b_perfect_model_acceptance(tmp_path):
    report, _, ledger = review(tmp_path)
    items = by_article(ledger)
    assert len(ledger.items) == 5 and items[1].outcome == "no_risk_selected"
    assert [items[n].outcome for n in (2, 3, 4, 5)] == ["risk_accepted"] * 4
    findings = {f.finding_id: f for f in report.findings}
    for _code, (_, sentence) in RISKS.items():
        carrying = [f for f in report.findings if f.contract_quote.text and sentence in f.contract_quote.text]
        assert len(carrying) == 1 and appears_verbatim(carrying[0].contract_quote.text, {1: "\n".join(case_b_blocks()[0])})
    assert {items[n].finding_id for n in (2, 3, 4, 5)} == set(findings)
    assert_no_legal_escalation(report)


def test_rejected_deposit_acceptance(tmp_path):
    report, status, ledger = review(tmp_path, paraphrase=("deposit",))
    deposit = by_article(ledger)[2]
    assert (deposit.outcome, deposit.completion, deposit.incomplete_reasons) == ("risk_rejected", "incomplete", ["items_rejected"])
    assert deposit.finding_id is None and "không hoàn lại tiền cọc" in deposit.quote.text
    assert len(report.findings) == 3 and report.input_quality != "acceptable" and status == "needs_attention"
    assert CANARY not in report.model_dump_json() + ledger.model_dump_json()
    assert_no_legal_escalation(report)


def test_mixed_outcome_acceptance(tmp_path):
    report, _, ledger = review(tmp_path, paraphrase=("compensation",))
    clause = by_article(ledger)[4]
    assert (clause.outcome, clause.completion) == ("risk_accepted", "incomplete") and "items_rejected" in clause.incomplete_reasons
    assert clause.finding_id in {f.finding_id for f in report.findings}
    assert report.input_quality == "degraded"


def test_model_omission_is_a_documented_limitation(tmp_path):
    # Known limit (spec): a risk the model never selects is indistinguishable from "no risk" for deterministic coverage.
    _, _, ledger = review(tmp_path, omit=("deposit",))
    deposit = by_article(ledger)[2]
    assert deposit.outcome in {"no_risk_selected", "risk_accepted"}  # the keyword fallback may still pick the deposit topic
    assert not coverage_text.asserts_safety(coverage_text.TEXT_OUTCOME[deposit.outcome])


def test_ocr_omitted_clause_acceptance(tmp_path):
    report, status, ledger = review(tmp_path, case_b_blocks(drop=(3,)))
    assert len(ledger.items) == 4 and 3 not in by_article(ledger)
    assert ledger.extraction.numbering_gaps == [3] and ledger.scope == "extracted_clauses"
    assert report.input_quality == "degraded" and status == "needs_attention"


def test_uncertain_source_acceptance(tmp_path):
    report, _, ledger = review(tmp_path, uncertain=(0, 5, 10, 25))  # block 5 = Điều 5 (privacy)
    privacy = by_article(ledger)[5]
    assert privacy.source == "ocr_uncertain" and privacy.quote is not None and privacy.quote.quote_status == "uncertain"
    assert ledger.summary.ocr_uncertain_clauses == len(ledger.items)  # page-level: all clauses share the uncertain page
    assert {item.source for item in ledger.items} == {"ocr_uncertain"}


def test_title_only_preamble_does_not_degrade_but_substantive_does(tmp_path):
    report, status, ledger = review(tmp_path)
    assert ledger.extraction.preamble.classification == "title_only"
    assert report.input_quality == "acceptable" and status == "completed"
    report, status, ledger = review(tmp_path / "s", case_b_blocks(title="Bên B phải trả phí dịch vụ 200.000 đồng"))
    assert ledger.extraction.preamble.classification == "substantive"
    assert report.input_quality == "degraded" and status == "needs_attention"


@pytest.mark.parametrize(("text", "claims"), [
    ("Điều khoản này an toàn.", True),
    ("Điều khoản hợp pháp.", True),
    ("Hợp đồng không vi phạm pháp luật.", True),
    ("Không có điểm cần chú ý không có nghĩa là điều khoản an toàn.", False),
    ("Chưa xác minh tính hợp pháp.", False),
    ("Báo cáo không bảo đảm điều khoản đúng luật.", False),
    ("Hãy đọc kỹ nguyên văn.", False),
])
def test_asserts_safety_detector_examples(text, claims):
    assert coverage_text.asserts_safety(text) is claims


def test_rejection_wording_covers_every_rejection_reason_not_only_quote_mismatch():
    # The AI core also rejects items for structure (duplicate focus, conflict without related quotes), not just binding.
    rejected = [coverage_text.TEXT_COVERAGE_SUMMARY, coverage_text.TEXT_OUTCOME["risk_rejected"],
                coverage_text.TEXT_REASON["items_rejected"]]
    assert all("không khớp nguyên văn" not in text and "kiểm tra" in text for text in rejected)


def test_display_strings_are_neutral_and_complete():
    assert set(coverage_text.TEXT_OUTCOME) == {"risk_accepted", "risk_rejected", "no_risk_selected", "not_screened"}
    assert set(coverage_text.TEXT_REASON) == set(COVERAGE_REASON_ORDER)
    assert set(coverage_text.TEXT_PREAMBLE) == {"none", "title_only", "party_details", "substantive", "unclassified"}
    strings = [coverage_text.TEXT_COVERAGE_SCOPE, coverage_text.TEXT_COVERAGE_SUMMARY, *coverage_text.TEXT_OUTCOME.values(),
               *coverage_text.TEXT_REASON.values(), *coverage_text.TEXT_PREAMBLE.values()]
    assert all(text.strip() and not coverage_text.asserts_safety(text) for text in strings)
    assert "OCR" in coverage_text.TEXT_COVERAGE_SCOPE and "xác minh pháp lý" in coverage_text.TEXT_COVERAGE_SCOPE
    summary = coverage_text.TEXT_COVERAGE_SUMMARY.format(total=5, risk_accepted=3, risk_rejected=1, no_risk_selected=1,
                                                         not_screened=0)
    assert "5" in summary


def test_production_code_does_not_import_test_fixtures():
    offenders = []
    for folder in ("schemas", "services", "integrations", "workers"):
        for path in (BACKEND / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "app.tests" in text or "coverage_fixtures" in text:
                offenders.append(str(path.relative_to(BACKEND)))
    assert offenders == []


def test_worst_case_ledger_size_is_bounded():
    quote = CoverageQuote(text="ữ" * 1000, page=999, quote_status="uncertain")
    segments = [CoverageSpan(page=n, page_start=10**6, page_end=10**6 + 1000, block_index=999, block_start=10**5,
                             block_end=10**5 + 1000) for n in range(1, 51)]
    items = [CoverageEntry(clause_id=f"{n:064x}", article_number=999, segments=segments, outcome="risk_accepted",
                           completion="incomplete", incomplete_reasons=list(COVERAGE_REASON_ORDER[:-3]) + ["presentation_excluded"],
                           source="ocr_uncertain", finding_id=f"finding-{n}", quote=quote, quote_scope="first_segment")
             for n in range(20)]
    ledger = CoverageLedger(
        extraction=CoverageExtraction(pages=999, clauses_extracted=20, structure="article_headings", uncertain_spans=10**4,
                                      numbering_gap_count=180, numbering_gaps=list(range(1, 21)),
                                      preamble=CoveragePreamble(classification="unclassified", pages=999, end_page_offset=10**6)),
        summary=summarize(items), items=items)
    size = len(json.dumps(ledger.model_dump(mode="json"), ensure_ascii=False).encode("utf-8"))
    assert size <= 256 * 1024  # spec section 11 bound; far below the 16 MiB IPC cap
