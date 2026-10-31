"""Opt-in B1 bridge: same-snapshot citations and ACKed parent validation.

No loader, database I/O, worker wiring or legal policy defaults. Typed inputs are
trusted dependency-injection seams, NOT proof that a production curator approved
them. B2 must load registry/pipeline/approval state; B4 must fence finalization.
"""

from dataclasses import dataclass, replace
from hashlib import sha256

from pydantic import ValidationError

from app.integrations.ai.adapter import AIAdapter, AnalysisContext
from app.integrations.ai.provenance import ParentValidationReceipt, report_digest
from app.repositories.legal_corpus import EmbeddingPipeline, LegalCorpusError
from app.schemas.citation_evidence import (
    CitationEvidence,
    CitationEvidenceBundle,
    FindingCitationEvidence,
    FrozenCitationContext,
)
from app.schemas.legal_resolution import (
    CorpusChunk,
    ResolutionResult,
    RetrievalRequest,
    ReviewedCitation,
)
from app.schemas.review_bridge import FrozenReviewIdentity, ReviewedSourceApproval
from app.schemas.reviews import ContractReviewReport
from app.services.citation_evidence import (
    CitationEvidenceError,
    evidence_digest,
    validate_report_binding,
)
from app.services.legal_resolver import MISSING_POLICY, ResolverPolicy, TrustedLegalResolver
from app.services.review_reports import _assemble_report, _generate_validated_report


@dataclass(frozen=True)
class ReviewedResolverSnapshot:
    """Complete, already-loaded inventory; no per-finding DB/network reads."""

    context: FrozenCitationContext
    pipeline: EmbeddingPipeline
    policy: ResolverPolicy
    chunks: tuple[CorpusChunk, ...]
    approvals: tuple[ReviewedSourceApproval, ...]

    def __post_init__(self):
        if (not isinstance(self.context, FrozenCitationContext)
                or self.context.policy_id is None
                or not isinstance(self.pipeline, EmbeddingPipeline)
                or not isinstance(self.policy, ResolverPolicy)
                or not isinstance(self.chunks, tuple) or not isinstance(self.approvals, tuple)):
            raise CitationEvidenceError("Expected immutable trusted resolver inputs")
        # Revalidate even internal model_copy/model_construct inputs at this seam.
        try:
            context = FrozenCitationContext.model_validate(self.context.model_dump())
            chunks = tuple(CorpusChunk.model_validate(c.model_dump()) for c in self.chunks)
            approvals = tuple(ReviewedSourceApproval.model_validate(a.model_dump()) for a in self.approvals)
            policy = replace(self.policy, citations=tuple(
                ReviewedCitation.model_validate(c.model_dump()) for c in self.policy.citations
            ))
        except (AttributeError, ValidationError):
            raise CitationEvidenceError("Invalid trusted resolver inputs") from None
        if (len({c.legal_chunk_id for c in chunks}) != len(chunks)
                or len({a.legal_document_id for a in approvals}) != len(approvals)
                or frozenset(c.legal_chunk_id for c in chunks) != self.policy.expected_chunk_ids
                or not self.policy.approved_source_hosts or self.policy.is_applicable is None):
            raise CitationEvidenceError("Incomplete or ambiguous trusted snapshot")
        for chunk in chunks:
            if (any(getattr(chunk, name) != getattr(self.pipeline, name) for name in (
                "corpus_version", "model_revision", "preprocessing_version", "segmenter_id", "segmenter_version",
            )) or chunk.content_sha256 != sha256(chunk.chunk_text.encode("utf-8")).hexdigest()):
                raise CitationEvidenceError("Snapshot hash or pipeline mismatch")
        if any(a.corpus_version != self.pipeline.corpus_version for a in approvals):
            raise CitationEvidenceError("Source approval corpus mismatch")
        if self.context.corpus_version != self.pipeline.corpus_version:
            raise CitationEvidenceError("Snapshot differs from pinned registry context")
        object.__setattr__(self, "chunks", chunks)
        object.__setattr__(self, "approvals", approvals)
        object.__setattr__(self, "context", context)
        object.__setattr__(self, "policy", policy)


@dataclass(frozen=True)
class CitationReviewResult:
    report: ContractReviewReport | None
    status: str
    accepted_generation: int | None
    identity: FrozenReviewIdentity
    resolutions: tuple[ResolutionResult, ...]
    bundle: CitationEvidenceBundle | None
    digest: str | None
    validation: ParentValidationReceipt | None
    snapshot: ReviewedResolverSnapshot | None

    def validate(self) -> None:
        """Recheck mutable report payload before handing it to any future writer."""
        if self.report is None:
            if (self.status != "needs_attention" or self.accepted_generation is not None
                    or self.bundle is not None or self.digest is not None
                    or self.validation is not None or self.resolutions):
                raise CitationEvidenceError("Unreadable input has no accepted artifact")
            return
        if (self.bundle is None or self.validation is None
                or self.accepted_generation != self.validation.generation_index
                or self.status != ("needs_attention" if self.report.input_quality == "degraded" else "completed")):
            raise CitationEvidenceError("Accepted citation artifact is incomplete")
        validate_parent_binding(self.validation, self.identity, self.report, self.bundle)
        if evidence_digest(self.bundle) != self.digest:
            raise CitationEvidenceError("Citation evidence digest mismatch")
        if _bundle(self.report, self.identity, self.resolutions, self.snapshot) != self.bundle:
            raise CitationEvidenceError("Evidence differs from retained resolver snapshot")


def validate_parent_binding(receipt, identity, report, bundle) -> None:
    if not isinstance(receipt, ParentValidationReceipt):
        raise CitationEvidenceError("An acknowledged parent validation receipt is required")
    if (any(getattr(receipt, name) != getattr(identity, name) for name in (
        "job_id", "lease_token", "review_id", "run_id", "contract_id",
    )) or any(getattr(bundle, name) != getattr(identity, name) for name in (
        "review_id", "run_id", "contract_id",
    )) or bundle.context != identity.context
            or receipt.corpus_version != identity.context.corpus_version
            or receipt.citation_context_digest != report_digest(identity.context.model_dump(mode="json"))
            or receipt.report_digest != report_digest(report.model_dump(mode="json"))):
        raise CitationEvidenceError("Parent validation or frozen identity mismatch")
    if receipt.mock and any(f.references for f in bundle.findings):
        raise CitationEvidenceError("MOCK cannot supply verified citations")
    validate_report_binding(report, bundle)


def _bundle(report, identity, resolutions, snapshot):
    findings = []
    approvals = {a.legal_document_id: a for a in snapshot.approvals} if snapshot else {}
    for ordinal, (finding, resolved) in enumerate(zip(report.findings, resolutions, strict=True), 1):
        if len(resolved.references) != len(resolved.reviewed_citations):
            raise CitationEvidenceError("Resolver discarded reviewed citation context")
        references = []
        for index, (reference, citation) in enumerate(zip(
            resolved.references, resolved.reviewed_citations, strict=True,
        ), 1):
            approval = approvals.get(citation.legal_document_id)
            if (approval is None or not citation.context_complete
                    or approval.source_sha256 != citation.source_sha256
                    or approval.corpus_version != citation.corpus_version
                    or reference.legal_document_id != citation.legal_document_id
                    or reference.document_number != citation.document_number
                    or str(reference.source_url) != citation.official_source_url
                    or reference.article_number != citation.article_number
                    or reference.clause_number != citation.clause_number
                    or reference.corpus_version != citation.corpus_version):
                raise CitationEvidenceError("Reference lacks matching reviewed source evidence")
            references.append(CitationEvidence(
                reference_ordinal=index, legal_document_id=citation.legal_document_id,
                source_sha256=citation.source_sha256, approval_epoch=approval.approval_epoch,
                article_number=citation.article_number, clause_number=citation.clause_number,
                chunks=tuple(part.model_dump() for part in citation.chunks),
            ))
        findings.append(FindingCitationEvidence(
            finding_ordinal=ordinal, finding_id=finding.finding_id,
            outcome="verified" if references else "abstained" if snapshot else "not_configured",
            references=tuple(references),
        ))
    bundle = CitationEvidenceBundle(
        review_id=identity.review_id, run_id=identity.run_id, contract_id=identity.contract_id,
        corpus_version=identity.context.corpus_version, context=identity.context,
        report_digest=report_digest(report.model_dump(mode="json")), findings=tuple(findings),
    )
    validate_report_binding(report, bundle)
    return bundle


def generate_citation_review(
    adapter: AIAdapter, context: AnalysisContext, identity: FrozenReviewIdentity,
    snapshot: ReviewedResolverSnapshot | None = None,
) -> CitationReviewResult:
    """Parent-only, opt-in assembly. Does NOT persist or call citation ledger RPCs."""
    try:
        identity = FrozenReviewIdentity.model_validate(identity.model_dump())
    except (AttributeError, ValidationError):
        raise CitationEvidenceError("Invalid frozen review identity") from None
    if snapshot is not None and not isinstance(snapshot, ReviewedResolverSnapshot):
        raise CitationEvidenceError("A trusted resolver snapshot is required")
    if (context.review_id != identity.review_id or context.run_id != identity.run_id
            or context.contract_id != identity.contract_id
            or context.corpus_version != identity.context.corpus_version
            or (snapshot is not None) != (identity.context.policy_id is not None)
            or snapshot is not None and snapshot.context != identity.context):
        raise CitationEvidenceError("Analysis differs from frozen review context")
    bundle = None
    resolutions = ()

    def assemble(output, candidate, corpus, _):
        nonlocal bundle, resolutions
        pending = iter(i for i, finding in enumerate(candidate.findings) if finding.cited_law_keywords)
        collected = [ResolutionResult() for _ in candidate.findings]
        resolver = TrustedLegalResolver(None, snapshot.pipeline, snapshot.policy) if snapshot else None

        def resolve(hints, corpus_version):
            result = resolver.resolve_snapshot(
                RetrievalRequest(corpus_version=corpus_version, search_hints=tuple(hints)), snapshot.chunks,
            ) if resolver else ResolutionResult(limitations=(MISSING_POLICY,))
            collected[next(pending)] = result
            return result

        if snapshot is None:
            # Retain existing retrieval provenance semantics without a new HTTP field.
            resolve.__name__ = "_no_references"

        try:
            report = _assemble_report(output, candidate, corpus, resolve)
            resolutions = tuple(collected)
            bundle = _bundle(report, identity, resolutions, snapshot)
        except (ValidationError, LegalCorpusError):
            raise CitationEvidenceError("Invalid trusted citation snapshot or binding") from None
        return report

    report, status, attempt, operation_receipt = _generate_validated_report(
        adapter, context, lambda *_: [], assemble=assemble,
    )
    validation = operation_receipt.accepted_validation() if operation_receipt else None
    result = CitationReviewResult(
        report, status, attempt if report is not None else None, identity, resolutions,
        bundle, evidence_digest(bundle) if bundle else None, validation,
        snapshot,
    )
    result.validate()
    return result
