"""Snapshot-bound activation records; separate from immutable parser/chunker observations."""

import hashlib
import json
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


def payload_hash(value: object) -> str:
    """Canonical JSON fingerprint shared by activation and input evidence validation."""
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class VerifiedDocumentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: str
    document_number: str
    source_path: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    canonical_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    metadata_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    effective_from: str


class CorpusVerificationApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy_version: Literal["verified-legal-corpus-v1"] = "verified-legal-corpus-v1"
    approval_id: str
    authority: Literal["project_owner_session_confirmation"]
    decision_source: str
    recorded_at: AwareDatetime
    assertion: str
    parser_version: str
    serializer_version: str
    chunker_version: str
    version_links_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    documents: list[VerifiedDocumentRecord]


class ChunkActivationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy_version: Literal["legal-rag-eligibility-v2"]
    indexing_eligible: bool
    retrieval_candidate_eligible: bool
    independent_citation_eligible: bool
    requires_parent_expansion: bool
    requires_amendment_context: bool
    review_required: bool
    blocked_reason_codes: list[str]
    citation_blocked_reason_codes: list[str]
    amendment_context_node_ids: list[str]
    amendment_target_expressions: list[str]
    amendment_resolution_records: list[dict]
    approval_id: str
    approval_sha256: str
    document_id: str
    source_sha256: str
    chunk_id: str
    scope_id: str
    scope_category: str
    chunk_type: str
    amendment_roles: list[str]
    source_text_sha256: str
    source_spans_sha256: str
    chunk_payload_sha256: str
    context_sha256: str
    legal_verification_status: Literal["VERIFIED", "UNVERIFIED"]
    structural_status: Literal["STRUCTURAL_ACCEPTED", "STRUCTURAL_NEEDS_REVIEW"]
    embedding_eligibility: Literal["ELIGIBLE", "BLOCKED"]
    retrieval_eligibility: Literal["ELIGIBLE", "EXCLUDED_FROM_RETRIEVAL"]
    review_status: Literal["CLEAR", "TECHNICAL_NOTICE", "NEEDS_REVIEW"]
    review_flags: list[str]
    # Compatibility name: these flags block citation, not validated-source indexing.
    blocking_review_flags: list[str]
    block_reasons: list[str]
    parent_expansion_required: bool
    required_parent_context_ids: list[str]
    amendment_bundle_requirements: list[dict] = Field(default_factory=list)
    evidence_refs: list[str]

    @model_validator(mode="after")
    def eligible_requires_evidence(self):
        eligible = self.embedding_eligibility == "ELIGIBLE"
        if eligible != self.indexing_eligible:
            raise ValueError("embedding permission must match indexing permission")
        if self.retrieval_candidate_eligible != (self.retrieval_eligibility == "ELIGIBLE"):
            raise ValueError("retrieval permission must match candidate permission")
        if eligible or self.retrieval_candidate_eligible or self.independent_citation_eligible:
            if (
                self.legal_verification_status != "VERIFIED"
                or self.structural_status != "STRUCTURAL_ACCEPTED"
                or self.blocked_reason_codes
                or not self.approval_id or not self.evidence_refs
            ):
                raise ValueError("eligible decision requires matching verified evidence and no blockers")
        if self.block_reasons != self.blocked_reason_codes:
            raise ValueError("indexing blocker aliases must agree")
        if self.independent_citation_eligible and (
            self.citation_blocked_reason_codes or self.review_required
            or self.requires_parent_expansion or self.requires_amendment_context
        ):
            raise ValueError("independent citation cannot bypass evidence requirements")
        if self.requires_parent_expansion != self.parent_expansion_required:
            raise ValueError("parent expansion aliases must agree")
        if self.parent_expansion_required != bool(self.required_parent_context_ids):
            raise ValueError("parent expansion requirements must be explicit")
        return self


class DocumentActivation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: str
    source_sha256: str
    verification_errors: list[str]
    integrity_errors: list[str]
    decisions: dict[str, ChunkActivationDecision]
