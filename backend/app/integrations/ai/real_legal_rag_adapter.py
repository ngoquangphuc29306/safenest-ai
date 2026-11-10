"""RealLegalRagAIAdapter: composition of EXISTING components, no algorithm of its own.

    ExtractionReviewAdapter (OCR evidence, OCR cache, identity checks)
      -> ServiceCandidateGenerator
           -> MvpContractReviewService.review_clauses_traced   (AI core: queries, Legal RAG, screening)
           -> bridge_risk_report                              (Report Bridge: AI report -> candidate)
      -> PipelineOutput(candidate, evidence built from the SAME extraction)

Process boundary: the parent builds this object (and validates the approved namespace) and pickles it to the isolated
child. Every provider client and every retrieval repository is created INSIDE the child, lazily, once per child.
Retrieval reads go through ``current_retrieval_repository()``, i.e. the parent-owned broker over the IPC channel. The
child never receives a database client or a service-role key; the Gemini settings it receives are its own provider
configuration, not database credentials.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

from app.integrations.ai import telemetry
from app.integrations.ai.adapter import AnalysisContext, PipelineOutput
from app.integrations.ai.child_config import (
    ChildConfigMismatch,
    effective_settings,
    verify_child_settings,
)
from app.integrations.ai.extraction_adapter import (
    CandidateAssessment,
    ExtractionReviewAdapter,
    GeminiExtractorFactory,
)
from app.integrations.ai.extraction_evidence import evidence_from_extraction
from app.integrations.ai.legal_rag_boundary import current_retrieval_repository
from app.integrations.ai.legal_rag_parent import LegalRagRetrievalSettings, load_approved_namespace
from app.integrations.ai.provenance import ComponentMetadata, operation
from app.schemas.extractions import ContractExtractionResult
from app.schemas.legal_ingestion import VectorNamespace
from app.schemas.reviews import InputQualityEnum, OverallRiskLevelEnum
from app.services.contract_legal_retrieval import extract_contract_clauses
from app.services.coverage_ledger import build_coverage_draft, quality_floor
from app.services.coverage_preamble import find_preamble, preamble_line_shapes
from app.services.legal_relevance import contract_profile
from app.services.reference_draft import draft_from_report
from app.services.report_bridge import bridge_risk_report

ENABLE_VARIABLE = "REAL_LEGAL_RAG_AI_ENABLED"
# Labels of the composed candidate-generation pipeline (query generation + retrieval + screening + reasoning + bridge), recorded as ONE
# ``llm_generation`` operation per candidate. The database (finish_review_job, 0014) only accepts a report whose validation call points
# at a succeeded ``llm_generation``/``mock`` candidate of the same generation; without it the report is refused (SQLSTATE 23514).
CANDIDATE_PIPELINE_VERSION = "legal-rag-mvp-review-v1"
CANDIDATE_PROMPT_VERSION = "legal-rag-mvp-prompts-v1"


def candidate_provenance(model: str) -> ComponentMetadata:
    """Parent-chosen identity of the candidate generation; the corpus label is added from the review at call time."""
    return ComponentMetadata(stage="llm_generation", provider="gemini", pipeline_version=CANDIDATE_PIPELINE_VERSION,
                             requested_model=model, prompt_version=CANDIDATE_PROMPT_VERSION)


def compose_review_service(namespace: VectorNamespace, *, provider, query_generator, reasoner, repository):
    """The AI core service built around an injected repository. Callers choose the repository: the child passes the
    brokered one. Nothing here opens a connection."""
    from app.services.legal_lexical_query import lexical_builder_from_env
    from app.services.legal_retrieval import HybridRetrievalService
    from app.services.mvp_contract_review import MvpContractReviewService

    retrieval = HybridRetrievalService(namespace, provider, repository)
    return MvpContractReviewService(
        query_generator, retrieval, reasoner=reasoner, lexical_query_builder=lexical_builder_from_env(),
    )


def analysed_completely(extraction: ContractExtractionResult, clauses) -> bool:
    """True only when the clauses cover the document from its first character: a recognised article structure, and
    nothing before the first article heading was dropped by the clause splitter (that text would otherwise be lost
    silently)."""
    if not clauses or not any(clause.segmentation_method == "article_heading" for clause in clauses):
        return False
    first = clauses[0].source_segments[0]
    opening = extraction.pages[0]
    return (first.page_number == opening.page_number and first.block_index == 0 and first.start_offset == 0)


class ServiceCandidateGenerator:
    """The ``CandidateGenerator`` seam: turns one OCR extraction into a bridged candidate. The AI service is built
    lazily, once per child, and is never carried across children (a new child is a new process and a new state)."""

    def __init__(self, service_factory: Callable[[], object], provenance: ComponentMetadata | None = None):
        self._service_factory = service_factory
        self._provenance = provenance
        self._service = None

    def __getstate__(self):
        return {"_service_factory": self._service_factory, "_provenance": self._provenance, "_service": None}

    def __setstate__(self, state):
        self.__dict__.update(state)

    def __call__(self, extraction: ContractExtractionResult, context: AnalysisContext, *,
                 regeneration: bool) -> CandidateAssessment:
        if extraction.contract_id != context.contract_id:
            raise ValueError("Unexpected extraction identity")
        if self._service is None:
            self._service = self._service_factory()
        recorded = (operation(self._provenance.model_copy(update={"corpus_version": context.corpus_version}))
                    if self._provenance is not None else nullcontext())
        with recorded:  # no active recorder (offline tests, plain adapters): a no-op
            return self._generate(extraction, context)

    def _generate(self, extraction: ContractExtractionResult, context: AnalysisContext) -> CandidateAssessment:
        clauses = extract_contract_clauses(extraction)
        report, _ = self._service.review_clauses_traced(
            clauses, contract_id=context.contract_id, ocr_run_id=extraction.ocr_run_id,
        )
        evidence = evidence_from_extraction(
            extraction, contract_id=context.contract_id, evidence_sufficient=False,
            assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
        )
        quality = InputQualityEnum(extraction.input_quality.value)
        coverage = context.schema_version == "1.1"
        if not coverage and quality == InputQualityEnum.ACCEPTABLE and not analysed_completely(extraction, clauses):
            # Without article structure, or with text dropped before the first article, the contract was not analysed
            # in full: the report must not read as a complete review. (v1.1 decides this from the Coverage Ledger.)
            quality = InputQualityEnum.DEGRADED
        bridged = bridge_risk_report(
            report, contract_id=context.contract_id, pages=evidence.pages, input_quality=quality,
            uncertain_pages=evidence.uncertain_pages,
        )
        final_quality, draft, references = bridged.evidence.input_quality, None, None
        if coverage:
            # chunk ids only, plus the contract's own title profile; the parent re-checks and resolves them
            preamble = find_preamble(evidence.pages)
            if preamble is not None:       # payload-free: recogniser counts only (Cloud-4I)
                telemetry.record("preamble_shape", reasons=preamble_line_shapes(preamble.text))
            references = draft_from_report(report, contract_profile(
                preamble.text if preamble is not None else evidence.pages.get(min(evidence.pages, default=1), "")[:1500]))
            draft = build_coverage_draft(
                report=report, clauses=clauses, extraction=extraction, pages=evidence.pages,
                uncertain_pages=evidence.uncertain_pages, finding_clause_ids=bridged.finding_clause_ids,
                presentation_excluded=bridged.presentation_excluded_clause_ids)
            # The floor is applied HERE, before the parent validates the draft against the report quality.
            if quality_floor(draft) == InputQualityEnum.DEGRADED:
                final_quality = InputQualityEnum.DEGRADED
        return CandidateAssessment(
            candidate=bridged.candidate,
            evidence_sufficient=False,
            assessed_risk=OverallRiskLevelEnum.UNDETERMINED,
            input_quality=final_quality,
            coverage_draft=draft,
            reference_draft=references,
        )


class RealLegalRagAIAdapter:
    """AIAdapter: ``analyze(context, *, regeneration=False) -> PipelineOutput``."""

    def __init__(self, *, extractor_factory, service_factory: Callable[[], object], candidate_attempts: int = 1,
                 provenance: ComponentMetadata | None = None, expected_settings: dict | None = None):
        """``candidate_attempts`` is read by the worker: 1 = no whole-pipeline regeneration (default here, because the
        bridge ignores the ``regeneration`` flag and a rerun repeats query generation, embedding, retrieval and risk
        selection against the same shared budget). 2 restores the worker default of one regeneration."""
        if type(candidate_attempts) is not int or candidate_attempts not in (1, 2):
            raise ValueError("candidate_attempts must be 1 or 2")
        self.candidate_attempts = candidate_attempts
        # Parent snapshot of the tuning the child must run with; None (offline tests, plain adapters) skips the check.
        self.expected_settings = expected_settings
        self._review = ExtractionReviewAdapter(extractor_factory, ServiceCandidateGenerator(service_factory, provenance))

    def analyze(self, context: AnalysisContext, *, regeneration: bool = False) -> PipelineOutput:
        with telemetry.review_scope(str(context.review_id)):
            if self.expected_settings is not None:
                try:
                    verify_child_settings(self.expected_settings)   # fail closed BEFORE any paid call
                except ChildConfigMismatch as exc:
                    telemetry.record("effective_settings", match=False, differs=str(exc).split(": ", 1)[1].split(","))
                    raise
                telemetry.record("effective_settings", match=True,
                                 screening_max_requests=self.expected_settings["screening.max_requests"],
                                 rpm=self.expected_settings["runtime.rpm"], tpm=self.expected_settings["runtime.tpm"],
                                 max_concurrency=self.expected_settings["runtime.max_concurrency"])
            return self._review.analyze(context, regeneration=regeneration)


@dataclass(frozen=True)
class LiveServiceFactory:
    """Child-side factory. Provider settings are the child's own Gemini configuration; the repository is the brokered
    one, so this factory never sees a database client or a service-role key."""

    namespace: VectorNamespace
    embedding_settings: object
    query_settings: object
    reasoning_settings: object

    def __call__(self):
        from app.integrations.ai.gemini_embedding import GeminiEmbeddingProvider
        from app.integrations.ai.gemini_legal_queries import GeminiLegalQueryGenerator
        from app.integrations.ai.gemini_legal_reasoning import GeminiLegalReasoner

        self.embedding_settings.require_live_configuration()
        return compose_review_service(
            self.namespace,
            provider=GeminiEmbeddingProvider(self.embedding_settings),
            query_generator=GeminiLegalQueryGenerator(self.query_settings),
            reasoner=GeminiLegalReasoner(self.reasoning_settings),
            repository=current_retrieval_repository(),
        )


def create_real_legal_rag_adapter() -> RealLegalRagAIAdapter:
    """Operator factory (parent). Off unless ``REAL_LEGAL_RAG_AI_ENABLED`` is exactly ``true``; then the approved
    namespace is verified NOW, before any child is started. Nothing here calls a provider or the database."""
    from app.core.config import GeminiEmbeddingSettings, get_gemini_ocr_settings
    from app.integrations.ai.gemini_legal_queries import GeminiLegalQuerySettings
    from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningSettings

    environ = os.environ
    if environ.get(ENABLE_VARIABLE, "") != "true":
        raise ValueError(f"{ENABLE_VARIABLE} must be exactly true to build the real Legal RAG adapter")
    retrieval = LegalRagRetrievalSettings.from_env(environ)
    if not retrieval.enabled:
        raise ValueError("Legal RAG retrieval must be enabled to build the real Legal RAG adapter")
    embedding = GeminiEmbeddingSettings.from_env()
    embedding.require_live_configuration()  # fail at startup, not once per review inside the child
    namespace = load_approved_namespace(retrieval, embedding)
    ocr = get_gemini_ocr_settings()
    reasoning = GeminiReasoningSettings.from_env()
    return RealLegalRagAIAdapter(
        provenance=candidate_provenance(reasoning.model),
        expected_settings=effective_settings(),   # invalid screening/runtime values fail here, at startup
        extractor_factory=GeminiExtractorFactory(ocr),
        service_factory=LiveServiceFactory(
            namespace=namespace,
            embedding_settings=embedding,
            query_settings=GeminiLegalQuerySettings.from_env(),
            reasoning_settings=reasoning,
        ),
    )
