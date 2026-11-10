"""Trusted extraction/pipeline evidence is separate from untrusted generated candidates."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.integrations.ai.provenance import ComponentMetadata, operation
from app.schemas.coverage import CoverageDraft
from app.schemas.reference_passages import ClausePassage, ReferenceDraft
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum


@dataclass(frozen=True)
class AnalysisContext:
    review_id: UUID
    contract_id: UUID
    corpus_version: str
    source_bytes: bytes
    content_type: str
    timeout_seconds: int
    work_dir: str | None = None
    run_id: UUID | None = None
    # The review row's report schema version (claim task); decides whether a Coverage Ledger draft is produced.
    schema_version: str = "1.0"


@dataclass(frozen=True)
class AnalysisEvidence:
    # Produced by trusted extraction, not accepted as fields in an LLM candidate.
    input_quality: InputQualityEnum
    pages: dict[int, str]
    evidence_sufficient: bool
    assessed_risk: OverallRiskLevelEnum
    uncertain_pages: tuple[int, ...] = ()


@dataclass(frozen=True)
class PipelineOutput:
    candidate: dict
    evidence: AnalysisEvidence
    # Report schema 1.1 only: built deterministically in the child, untrusted until the parent validates it.
    coverage_draft: CoverageDraft | None = None
    # Report schema 1.1 only. ``reference_draft`` is the child's list of chunk ids (untrusted); ``reference_passages`` is what the
    # parent resolved from rows it served itself. A child can never fill ``reference_passages``: the parent overwrites it.
    reference_draft: ReferenceDraft | None = None
    reference_passages: tuple[ClausePassage, ...] = ()


class AIAdapter(Protocol):
    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        """Honor timeout/cancellation; regeneration must explicitly enforce at most 30 findings.

        The worker allows at most one schema regeneration. No persistence or lifecycle
        writes belong in an adapter. Use context.work_dir for EVERY temporary artifact;
        never persist extraction output independently of the worker's lease/deletion fence.
        Never log context/source/candidate contents.
        """
        ...


class MockAIAdapter:
    """Deterministic schema demo. Intentionally performs NO legal or OCR analysis."""

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        with operation(ComponentMetadata(stage="mock", provider="mock", pipeline_version="mock-demo-v1")):
            return self._analyze(context, regeneration=regeneration)

    def _analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        return PipelineOutput(
            candidate={
                "document_summary": "[DEMO] Báo cáo giả lập để thử tích hợp; chưa đọc hay phân tích nội dung hợp đồng.",
                "findings": [],
                "overall_summary": "[DEMO] Không có phân tích pháp lý thật; không đủ bằng chứng để đánh giá rủi ro hợp đồng.",
                "overall_limitations": [
                    "MOCK AI: không OCR, không RAG, không LLM; chỉ kiểm thử giao diện."
                ],
            },
            evidence=AnalysisEvidence(
                InputQualityEnum.DEGRADED, {}, False, OverallRiskLevelEnum.UNDETERMINED
            ),
        )
