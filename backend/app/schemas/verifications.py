from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.schemas.private_files import UploadedFile

CaseType = Literal["identity", "rental"]
CaseStatus = Literal["draft", "pending", "needs_more_info", "verified", "rejected", "cancelled"]


class VerificationDocument(BaseModel):
    file_id: UUID
    original_filename: str
    detected_content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1, le=20971520)
    submission_number: int = Field(ge=1, le=3)
    created_at: AwareDatetime


class VerificationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    type: CaseType
    listing_id: UUID | None = None
    status: CaseStatus
    submission_count: int = Field(ge=0, le=3)
    reviewed_at: AwareDatetime | None
    decision_reason: str | None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    documents: list[VerificationDocument] = Field(max_length=30)

    @model_validator(mode="after")
    def valid_type(self):
        if (self.type == "rental") != (self.listing_id is not None):
            raise ValueError("Rental case requires listing identity")
        return self


class VerificationPage(BaseModel):
    items: list[VerificationCase]
    limit: int
    offset: int
    has_more: bool


class VerificationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["verified", "rejected", "needs_more_info"]
    reason: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def reason_required(self):
        if self.decision != "verified" and not self.reason:
            raise ValueError("A reason is required")
        return self


class ReopenVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=2000)


class PublicVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID
    identity_verified: bool
    rental_documents_verified: bool


__all__ = [
    "CaseStatus",
    "CaseType",
    "PublicVerification",
    "ReopenVerification",
    "UploadedFile",
    "VerificationCase",
    "VerificationDecision",
    "VerificationDocument",
    "VerificationPage",
]
