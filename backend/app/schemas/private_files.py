from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class StoredFile(BaseModel):
    """Internal only, never an HTTP response model."""

    model_config = ConfigDict(extra="forbid")
    file_id: UUID
    owner_id: UUID
    resource_id: UUID
    original_filename: str
    detected_content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1, le=20 * 1024 * 1024)
    upload_status: Literal["pending", "ready", "cleanup_required"]
    storage_path: str
    created_at: AwareDatetime


class UploadedFile(BaseModel):
    file_id: UUID
    original_filename: str
    detected_content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int
    upload_status: Literal["ready"]
    created_at: AwareDatetime
