"""Reference passages in transit: what the AI child names (untrusted ids) and what the parent resolves (trusted)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.reviews import ReferencePassage

MAX_REFERENCE_PASSAGES = 15
MAX_PASSAGES_PER_CLAUSE = 3


class ReferenceDraftEntry(BaseModel):
    """Only identifiers. Text, titles and links are never accepted from the child; the parent reads them from its own rows."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    clause_id: str = Field(min_length=1, max_length=200)
    chunk_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    document_id: str = Field(min_length=1, max_length=200)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_id: str = Field(min_length=1, max_length=200)


class ReferenceDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    entries: list[ReferenceDraftEntry] = Field(default_factory=list, max_length=MAX_REFERENCE_PASSAGES)
    # The contract's own title read deterministically in the child (legal_relevance.contract_profile). It can only make the parent DROP
    # passages written for another transaction or property kind; "unknown" changes nothing.
    contract_transaction: Literal["lease", "lease_purchase", "sale", "unknown"] = "unknown"
    contract_property: Literal["immovable", "movable", "unknown"] = "unknown"


@dataclass(frozen=True)
class ClausePassage:
    """Parent-resolved passage for one contract clause; ``finding_id``/``passage_id`` are assigned at report assembly."""

    clause_id: str
    passage: ReferencePassage
