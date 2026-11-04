"""Internal schema for Gemini risk selection. Not a public DTO.

Every field is an enum or a verbatim quote, so the model has no place to write a free-text
claim. Backend code builds all student-facing wording from the quotes and a reviewed catalog.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

RiskTopic = Literal[
    "deposit", "termination", "repair", "compensation", "privacy",
    "electricity", "water", "tenant_obligation", "landlord_obligation", "price_change",
]
RiskType = Literal[
    "condition_trigger", "discretion", "responsibility_scope", "amount_basis",
    "deposit_terms", "time_or_notice", "termination_exit", "penalty_or_compensation",
    "entry_privacy", "price_change", "exception_reference", "vague_term", "possible_conflict",
]

_RelatedQuote = Annotated[str, Field(min_length=4, max_length=500)]


class RiskSelectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_code: RiskTopic
    risk_type: RiskType
    focus_quote: str = Field(min_length=4, max_length=200)
    related_quotes: list[_RelatedQuote] = Field(default_factory=list, max_length=2)


class RiskSelectionNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference_index: int = Field(ge=0, le=1)
    exact_quote: str = Field(min_length=8, max_length=500)


class RiskSelectionCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[RiskSelectionItem] = Field(default_factory=list, max_length=4)
    legal_notes: list[RiskSelectionNote] = Field(default_factory=list, max_length=2)
