"""Opt-in Phase 2A RPC boundary. Production worker deliberately does not import it."""

from uuid import UUID

from pydantic import ValidationError

from app.integrations.ai.provenance import ParentValidationReceipt, report_digest
from app.schemas.citation_evidence import CitationEvidenceBundle, CitationFinalizationResult
from app.schemas.review_bridge import FrozenReviewIdentity
from app.schemas.reviews import ContractReviewReport
from app.services.citation_evidence import (
    CitationEvidenceError,
    evidence_digest,
    validate_report_binding,
)
from app.services.review_citations import validate_parent_binding


class CitationLedgerRepository:
    def __init__(self, client):
        self.client = client

    def acknowledge(self, job_id: UUID, token: UUID, validation: ParentValidationReceipt,
                    report: ContractReviewReport, bundle: CitationEvidenceBundle) -> None:
        identity = FrozenReviewIdentity(
            job_id=job_id, lease_token=token, review_id=bundle.review_id,
            run_id=bundle.run_id, contract_id=bundle.contract_id, context=bundle.context,
        )
        validate_parent_binding(validation, identity, report, bundle)
        # Transport/DB failures intentionally propagate to trusted-pipeline handling,
        # never become an empty success or consume a candidate regeneration.
        result = self.client.rpc("record_citation_validation", {
            "p_job_id": str(job_id), "p_lease_token": str(token),
            "p_validation_call_id": str(validation.call_id),
            "p_report_digest": report_digest(report.model_dump(mode="json")),
            "p_evidence_digest": evidence_digest(bundle),
        }).execute().data
        if result is not True:
            raise CitationEvidenceError("Citation validation ACK not accepted")

    def finish(self, job_id: UUID, token: UUID, report: ContractReviewReport,
               bundle: CitationEvidenceBundle) -> CitationFinalizationResult:
        validate_report_binding(report, bundle)
        result = self.client.rpc("finish_review_job_v3", {
            "p_job_id": str(job_id), "p_lease_token": str(token),
            "p_status": "needs_attention" if report.input_quality == "degraded" else "completed",
            "p_error_code": None, "p_report": report.model_dump(mode="json"),
            "p_bundle": bundle.model_dump(mode="json"),
        }).execute().data
        try:
            return CitationFinalizationResult.model_validate(result)
        except ValidationError:
            raise CitationEvidenceError("Invalid finalization acknowledgement") from None
