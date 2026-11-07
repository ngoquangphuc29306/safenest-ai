"""Shared validation/journal/compensation for verification and listing media uploads."""

import logging
import subprocess
from collections.abc import Callable
from uuid import UUID, uuid4

from starlette.datastructures import UploadFile

from app.core.errors import ApiError
from app.integrations.contract_files import COPY_CHUNK, validate_file
from app.integrations.supabase.errors import error_metadata
from app.integrations.supabase.private_files import PrivateFileStorage
from app.schemas.private_files import StoredFile, UploadedFile
from app.services.contracts import display_filename
from app.services.operations import operation
from app.workers.journal_workspaces import upload_workspace

logger = logging.getLogger(__name__)


class PrivateFileUploader:
    def __init__(self, storage: PrivateFileStorage, *, max_bytes: int, allowed_types: set[str]):
        self.storage = storage
        self.max_bytes = max_bytes
        self.allowed_types = allowed_types

    def upload(
        self,
        actor: UUID,
        resource: UUID,
        file: UploadFile,
        *,
        reserve: Callable,
        transition: Callable,
    ) -> UploadedFile:
        file_id = uuid4()
        with upload_workspace(file_id, actor, resource) as workspace:
            path = workspace.path / "source"
            size = 0
            with path.open("wb") as target:
                while chunk := file.file.read(COPY_CHUNK):
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise ApiError(
                            413, "FILE_TOO_LARGE", "The uploaded file exceeds the allowed size."
                        )
                    target.write(chunk)
            if not size:
                raise ApiError(422, "EMPTY_FILE", "The uploaded file is empty.")
            try:
                content_type, extension = validate_file(path)
            except (ValueError, subprocess.TimeoutExpired):
                raise ApiError(
                    415, "UNSUPPORTED_MEDIA_TYPE", "Invalid or unsupported document."
                ) from None
            if content_type not in self.allowed_types:
                raise ApiError(
                    415,
                    "UNSUPPORTED_MEDIA_TYPE",
                    "This file format is not allowed for this resource.",
                )
            metadata = {
                "p_file_id": str(file_id),
                "p_original_filename": display_filename(file.filename, extension),
                "p_content_type": content_type,
                "p_size_bytes": size,
            }
            expected = f"{actor}/{resource}/{file_id}/source.{extension}"

            def prepare():
                self.storage.ensure_private()
                pending = StoredFile.model_validate(reserve(**metadata))
                if (
                    pending.file_id != file_id
                    or pending.owner_id != actor
                    or pending.resource_id != resource
                    or pending.storage_path != expected
                    or pending.size_bytes != size
                    or pending.upload_status != "pending"
                    or pending.detected_content_type != content_type
                ):
                    raise ValueError("Unexpected reserved file identity")
                return pending

            operation(prepare)
            try:
                self.storage.upload(expected, path, content_type)
                ready = StoredFile.model_validate(transition(file_id, "ready"))
                if (
                    ready.file_id != file_id
                    or ready.storage_path != expected
                    or ready.upload_status != "ready"
                    or ready.owner_id != actor
                    or ready.resource_id != resource
                    or ready.size_bytes != size
                    or ready.detected_content_type != content_type
                ):
                    raise ValueError("Unexpected finalized file")
                return UploadedFile(**ready.model_dump())
            except Exception as exc:
                # Block metadata before removing exactly the server-generated object.
                try:
                    transition(file_id, "cleanup_required")
                    if error_metadata(exc)["status_code"] != "409":
                        self.storage.remove(expected)
                        transition(file_id, "discard")
                except Exception:
                    logger.error("private_file_reconciliation_required file_id=%s", file_id)
                raise operation_failure(exc) from None


def operation_failure(exc: Exception) -> ApiError:
    def fail():
        raise exc

    try:
        operation(fail)
    except ApiError as error:
        return error
    return ApiError(500, "INTERNAL_ERROR", "Unable to store private file.")
