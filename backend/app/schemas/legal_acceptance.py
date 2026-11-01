"""Shadow-only policy decisions; these models never authorize legal citations."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StructuralStatus = Literal["STRUCTURAL_ACCEPTED", "STRUCTURAL_NEEDS_REVIEW"]
LegalEffectStatus = Literal["LEGAL_EFFECT_UNVERIFIED", "LEGAL_EFFECT_VERIFIED"]
RetrievalStatus = Literal["RETRIEVAL_EXCLUDED", "RETRIEVAL_CANDIDATE"]


class AcceptanceUnitDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_type: Literal["node", "subtree", "article", "document"]
    node_id: str | None = None
    structural_status: StructuralStatus
    legal_effect_status: LegalEffectStatus
    retrieval_status: RetrievalStatus
    decision_reasons: list[str] = Field(default_factory=list)
    affected_node_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    review_required: bool


class ShadowAcceptanceDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_version: str
    parser_version: str
    source_hash: str
    source_path: str
    legacy_validator_status: str
    document: AcceptanceUnitDecision
    nodes: list[AcceptanceUnitDecision]
    subtrees: list[AcceptanceUnitDecision]
    articles: list[AcceptanceUnitDecision]
    gold_fixture_status: Literal["NONE", "DRAFT", "APPROVED"]
    approved_gold_used: bool
