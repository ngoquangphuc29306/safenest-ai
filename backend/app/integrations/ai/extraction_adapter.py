"""Optional review adapter around the merged pure OCR orchestrator; no durable writes.

Factories/callables must be spawn-picklable. Live Gemini clients are constructed only
inside the bounded child. This does not change AIAdapter or the HTTP/report contracts.
"""

import dataclasses
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.core.config import GeminiOcrSettings
from app.integrations.ai.adapter import AnalysisContext, AnalysisEvidence, PipelineOutput
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.gemini_ocr import GeminiVisionOcrProvider, OcrProviderError
from app.integrations.ai.provenance import extraction_calls, reuse_extraction
from app.schemas.coverage import CoverageDraft
from app.schemas.extractions import ContractExtractionResult
from app.schemas.reference_passages import ReferenceDraft
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.services.extractions import DocumentExtractionError, build_extraction_orchestrator
from app.workers.bounded_ai import TransientAIError


@dataclass(frozen=True)
class CandidateAssessment:
    candidate: dict
    evidence_sufficient: bool
    assessed_risk: OverallRiskLevelEnum
    # Optional quality of the REPORT (e.g. lowered when essential prose was omitted). It may only lower the
    # extraction's quality, never raise it: an omission must never be reported as a cleaner input.
    input_quality: InputQualityEnum | None = None
    coverage_draft: CoverageDraft | None = None  # report schema 1.1 only
    reference_draft: ReferenceDraft | None = None  # report schema 1.1 only: chunk ids, resolved by the parent


_QUALITY_RANK = {InputQualityEnum.UNREADABLE: 0, InputQualityEnum.DEGRADED: 1, InputQualityEnum.ACCEPTABLE: 2}


SCHEMA_VERSIONS = ("1.0", "1.1")


def require_coverage_for_version(schema_version: str, draft: CoverageDraft | None, input_quality: InputQualityEnum) -> None:
    """A v1.1 report needs a coverage draft; v1.0 and unreadable documents (no report at all) must not carry one."""
    if schema_version not in SCHEMA_VERSIONS:
        raise ValueError("Unsupported report schema version")
    expected = schema_version == "1.1" and InputQualityEnum(input_quality) != InputQualityEnum.UNREADABLE
    if (draft is not None) != expected:
        raise ValueError("Coverage draft does not match the report schema version")

class CandidateGenerator(Protocol):
    def __call__(
        self, extraction: ContractExtractionResult, context: AnalysisContext, *, regeneration: bool
    ) -> CandidateAssessment: ...


@dataclass(frozen=True)
class GeminiExtractorFactory:
    settings: GeminiOcrSettings = field(repr=False)

    def __call__(self):
        # Construction is lazy in the child. No provider request occurs until OCR is needed.
        return build_extraction_orchestrator(self.settings, GeminiVisionOcrProvider(self.settings))


class ExtractionReviewAdapter:
    def __init__(self, extractor_factory, generate_candidate: CandidateGenerator):
        self.extractor_factory = extractor_factory
        self.generate_candidate = generate_candidate

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        if context.work_dir is None:
            raise ValueError("Managed OCR workspace required")
        directory = Path(context.work_dir)
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise ValueError("Invalid OCR workspace")
        try:
            extracted = self._extract(context, directory)
        except DocumentExtractionError as exc:
            # A document the review cannot afford to OCR (page count / page size budget) is reported through the existing "unreadable" outcome:
            # a terminal needs_attention with no report, no paid work and no new external error code.
            if exc.category not in {"document_unreadable", "document_exceeds_review_limits"}:
                raise ValueError("Unsupported extraction input") from None
            return PipelineOutput(
                {},
                AnalysisEvidence(
                    InputQualityEnum.UNREADABLE, {}, False, OverallRiskLevelEnum.UNDETERMINED
                ),
            )
        except OcrProviderError as exc:
            if exc.retryable:
                raise TransientAIError("OCR dependency unavailable") from None
            raise ValueError("OCR output unavailable") from None
        if extracted.input_quality.value == "unreadable":
            return PipelineOutput(
                {},
                evidence_from_extraction(
                    extracted,
                    contract_id=context.contract_id,
                    evidence_sufficient=False,
                    assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
                ),
            )
        # Generator cannot mutate the source used for authoritative quotation checks.
        assessment = self.generate_candidate(
            extracted.model_copy(deep=True), context, regeneration=regeneration
        )
        if (
            not isinstance(assessment, CandidateAssessment)
            or type(assessment.evidence_sufficient) is not bool
        ):
            raise ValueError("Invalid candidate assessment")
        evidence = evidence_from_extraction(
            extracted,
            contract_id=context.contract_id,
            evidence_sufficient=assessment.evidence_sufficient,
            assessed_risk=OverallRiskLevelEnum(assessment.assessed_risk),
        )
        if assessment.input_quality is not None:
            if _QUALITY_RANK[InputQualityEnum(assessment.input_quality)] > _QUALITY_RANK[evidence.input_quality]:
                raise ValueError("Assessment cannot raise input quality")
            evidence = dataclasses.replace(evidence, input_quality=InputQualityEnum(assessment.input_quality))
        require_coverage_for_version(context.schema_version, assessment.coverage_draft, evidence.input_quality)
        return PipelineOutput(assessment.candidate, evidence, coverage_draft=assessment.coverage_draft,
                              reference_draft=assessment.reference_draft)

    def _extract(self, context: AnalysisContext, directory: Path) -> ContractExtractionResult:
        fingerprint = {
            "version": 1,
            "contract_id": str(context.contract_id),
            "review_id": str(context.review_id),
            "source_sha256": hashlib.sha256(context.source_bytes).hexdigest(),
            "content_type": context.content_type,
            "run_id": str(context.run_id) if context.run_id else None,
        }
        cache = directory / "ocr-result.json"
        if cache.is_symlink() or cache.is_junction():
            raise ValueError("Invalid OCR cache")
        if cache.exists():
            envelope = json.loads(cache.read_text(encoding="utf-8"))
            if envelope.get("identity") != fingerprint:
                raise ValueError("OCR cache identity mismatch")
            result = ContractExtractionResult.model_validate(envelope["result"])
            reuse_extraction(envelope.get("provenance_call_ids", []))
        else:
            source = directory / ("ocr-source-" + uuid4().hex)
            try:
                with source.open("xb") as file:
                    file.write(context.source_bytes)
                result = ContractExtractionResult.model_validate(
                    self.extractor_factory().extract(
                        context.contract_id, source, context.content_type
                    )
                )
            finally:
                source.unlink(missing_ok=True)
            if result.contract_id != context.contract_id:
                raise ValueError("Unexpected extraction identity")
            temporary = directory / ("ocr-cache-" + uuid4().hex + ".tmp")
            try:
                with temporary.open("x", encoding="utf-8") as file:
                    json.dump(
                        {"identity": fingerprint, "result": result.model_dump(mode="json"),
                         "provenance_call_ids": extraction_calls()}, file
                    )
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(temporary, cache)
            finally:
                temporary.unlink(missing_ok=True)
        if result.contract_id != context.contract_id:
            raise ValueError("Unexpected extraction identity")
        return result
