"""Offline upload recovery. Call only after writers and outstanding Storage calls stop."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RecoveryTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["contract", "verification", "media"]
    file_id: UUID
    job_id: UUID
    lease_token: UUID
    owner_id: UUID
    resource_id: UUID
    storage_path: str
    content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1, le=20 * 1024 * 1024)

    @model_validator(mode="after")
    def server_path(self):
        extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[
            self.content_type
        ]
        prefix = f"{self.owner_id}/{self.resource_id}/"
        expected = prefix + ("" if self.kind == "contract" else f"{self.file_id}/")
        expected += f"source.{extension}"
        if self.storage_path != expected:
            raise ValueError("Unexpected recovery object identity")
        if self.kind == "contract" and self.resource_id != self.file_id:
            raise ValueError("Unexpected contract identity")
        if self.kind == "media" and (
            self.content_type == "application/pdf" or self.size_bytes > 5 * 1024 * 1024
        ):
            raise ValueError("Unexpected media metadata")
        return self


class UploadRecovery:
    def __init__(self, repository, storage_for):
        self.repository = repository
        self.storage_for = storage_for

    def recover(self, kind: str, file_id: UUID) -> str:
        file_id = UUID(str(file_id))
        raw = self.repository.rpc("claim_upload_recovery", p_kind=kind, p_file_id=str(file_id))
        if raw is None:
            return "skipped"
        # Invalid provider metadata leaves the lease/journal for investigation; never remove bytes.
        task = RecoveryTask.model_validate(raw)
        if task.kind != kind or task.file_id != file_id:
            raise ValueError("Unexpected recovery claim")
        success = False
        try:
            storage = self.storage_for(kind)
            bucket = storage.get_bucket()
            if bucket.public is not False or bucket.id != storage.bucket:
                raise ValueError("Recovery requires a private bucket")
            storage.remove(task.storage_path)
            success = True
        except Exception:
            # No raw SDK/body/path logging. Retry is durable and bounded in PostgreSQL.
            pass
        accepted = self.repository.rpc(
            "finish_upload_recovery",
            p_kind=kind,
            p_file_id=str(file_id),
            p_lease_token=str(task.lease_token),
            p_success=success,
        )
        if accepted is not True:
            return "obsolete"
        return "completed" if success else "retry_required"
