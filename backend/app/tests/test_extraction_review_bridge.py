"""Reuse OCR artifacts while keeping uncertain glyphs out of verified quotations."""

from uuid import uuid4

import pytest

from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.schemas.extractions import ContractExtractionResult
from app.schemas.reviews import OverallRiskLevelEnum
from app.services.review_reports import verify_quote


def extraction():
    return ContractExtractionResult.model_validate(
        {
            "contract_id": str(uuid4()),
            "method": "ocr",
            "input_quality": "degraded",
            "pages": [
                {
                    "page_number": 1,
                    "blocks": [
                        {
                            "text": "Tiền cọc 3.000.000 đồng.",
                            "uncertainty_spans": [
                                {"start_offset": 9, "end_offset": 18, "kind": "ambiguous"}
                            ],
                        }
                    ],
                },
                {
                    "page_number": 2,
                    "blocks": [{"text": "Thời hạn thuê 12 tháng.", "uncertainty_spans": []}],
                },
            ],
            "metadata": {
                "provider": "gemini",
                "model": "fake-model",
                "attempts": 1,
                "latency_ms": 1,
            },
        }
    )


def test_exact_quote_in_ambiguous_ocr_page_remains_uncertain():
    result = extraction()
    evidence = evidence_from_extraction(
        result,
        contract_id=result.contract_id,
        evidence_sufficient=True,
        assessed_risk=OverallRiskLevelEnum.MEDIUM,
    )
    assert (
        verify_quote(
            "Tiền cọc 3.000.000 đồng.", 1, evidence.pages, evidence.uncertain_pages
        ).quote_status
        == "uncertain"
    )
    assert (
        verify_quote(
            "Thời hạn thuê 12 tháng.", 2, evidence.pages, evidence.uncertain_pages
        ).quote_status
        == "verified"
    )


def test_extraction_for_another_contract_cannot_be_attached():
    with pytest.raises(ValueError):
        evidence_from_extraction(
            extraction(),
            contract_id=uuid4(),
            evidence_sufficient=False,
            assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
        )


def test_duplicate_pages_are_not_silently_overwritten():
    result = extraction()
    result.pages[1].page_number = 1
    with pytest.raises(ValueError):
        evidence_from_extraction(
            result,
            contract_id=result.contract_id,
            evidence_sufficient=False,
            assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
        )
