"""Bridge the existing OCR artifact into review evidence without persisting a second copy."""

from uuid import UUID

from app.integrations.ai.adapter import AnalysisEvidence
from app.schemas.extractions import ContractExtractionResult
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum


def evidence_from_extraction(
    result: ContractExtractionResult,
    *,
    contract_id: UUID,
    evidence_sufficient: bool,
    assessed_risk: OverallRiskLevelEnum,
) -> AnalysisEvidence:
    if result.contract_id != contract_id:
        raise ValueError("Unexpected extraction contract")
    numbers = [page.page_number for page in result.pages]
    if len(set(numbers)) != len(numbers):
        raise ValueError("Duplicate extraction page")
    pages = {
        page.page_number: "\n".join(block.text for block in page.blocks) for page in result.pages
    }
    uncertain = tuple(
        page.page_number
        for page in result.pages
        if any(block.uncertainty_spans for block in page.blocks)
    )
    return AnalysisEvidence(
        InputQualityEnum(result.input_quality.value),
        pages,
        evidence_sufficient,
        assessed_risk,
        uncertain,
    )
