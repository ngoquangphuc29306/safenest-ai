"""Proposed safe upload response; the baseline only specifies 201 after full persistence."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ContractCreated(BaseModel):
    contract_id: UUID
    original_filename: str
    detected_content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    deletion_status: Literal["active"]
    created_at: datetime


class ContractPage(BaseModel):
    items: list[ContractCreated]
    limit: int
    offset: int
    has_more: bool
