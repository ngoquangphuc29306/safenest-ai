"""Independent local review observations; never a legal approval record."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ReviewRating = Literal["pass", "fail", "uncertain", "not_applicable"]


class LocalChunkReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    reviewer: str = Field(min_length=1, max_length=120)
    reviewed_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))
    document_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    dataset_revision: str = Field(min_length=1)
    parser_version: str = Field(min_length=1)
    chunker_version: str = Field(min_length=1)
    source_fidelity: ReviewRating
    parent_scope: ReviewRating
    conditions: ReviewRating
    exceptions: ReviewRating
    negation: ReviewRating
    numbers: ReviewRating
    notes: str = Field(default="", max_length=4000)
    review_status: Literal["observation_only"] = "observation_only"

    @field_validator("reviewer")
    @classmethod
    def reviewer_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Reviewer must be nonblank")
        return value.strip()
