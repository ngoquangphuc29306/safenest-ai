"""Content-free Phase 2A evidence sealing; deliberately not wired into the worker.

An untrusted candidate must never be fed into this interface as a registry read.
SQL finalization independently verifies the complete manifest and live snapshots.
"""

import hashlib
import json
from uuid import UUID

from app.integrations.ai.provenance import report_digest
from app.schemas.citation_evidence import CitationEvidenceBundle, FrozenCitationContext
from app.schemas.reviews import ContractReviewReport

MAX_EVIDENCE_BYTES = 262144


class CitationEvidenceError(RuntimeError):
    """Trusted pipeline fault, not an invalid LLM candidate or empty search result."""


def canonical_evidence(bundle: CitationEvidenceBundle) -> bytes:
    encoded = json.dumps(bundle.model_dump(mode="json"), sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_EVIDENCE_BYTES:
        raise CitationEvidenceError("Citation evidence exceeds protocol bound")
    return encoded


def evidence_digest(bundle: CitationEvidenceBundle) -> str:
    return hashlib.sha256(canonical_evidence(bundle)).hexdigest()


def validate_report_binding(report: ContractReviewReport, bundle: CitationEvidenceBundle) -> None:
    """Does not replace source revalidation or prove legal applicability."""
    if (report_digest(report.model_dump(mode="json")) != bundle.report_digest
            or report.corpus_version != bundle.corpus_version
            or len(report.findings) != len(bundle.findings)):
        raise CitationEvidenceError("Report and evidence differ")
    for finding, evidence in zip(report.findings, bundle.findings, strict=True):
        if finding.finding_id != evidence.finding_id or len(finding.legal_references) != len(evidence.references):
            raise CitationEvidenceError("Finding references differ from evidence")
        for reference, item in zip(finding.legal_references, evidence.references, strict=True):
            if (reference.legal_document_id != item.legal_document_id
                    or reference.corpus_version != bundle.corpus_version
                    or reference.article_number != item.article_number
                    or reference.clause_number != item.clause_number):
                raise CitationEvidenceError("Citation anchor differs from evidence")
    canonical_evidence(bundle)


def not_configured_bundle(
    report: ContractReviewReport, *, review_id: UUID, run_id: UUID, contract_id: UUID,
) -> CitationEvidenceBundle:
    """Explicit abstention, including zero findings and MOCK; no fake verification."""
    bundle = CitationEvidenceBundle(
        review_id=review_id, run_id=run_id, contract_id=contract_id,
        corpus_version=report.corpus_version,
        report_digest=report_digest(report.model_dump(mode="json")),
        context=FrozenCitationContext(corpus_version=report.corpus_version),
        findings=tuple({"finding_ordinal": i, "finding_id": f.finding_id,
                        "outcome": "not_configured", "references": ()}
                       for i, f in enumerate(report.findings, 1)),
    )
    validate_report_binding(report, bundle)
    return bundle
