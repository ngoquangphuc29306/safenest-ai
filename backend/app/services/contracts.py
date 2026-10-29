"""Private uploads with pending metadata, compensation and no partial-success response."""

import logging
import re
import subprocess
from uuid import UUID, uuid4

from starlette.datastructures import UploadFile

from app.core.errors import ApiError
from app.integrations.contract_files import COPY_CHUNK, MAX_FILE_BYTES, validate_file
from app.integrations.supabase.contract_storage import ContractStorage
from app.integrations.supabase.errors import error_metadata
from app.repositories.contracts import ContractRepository
from app.schemas.contracts import ContractCreated
from app.services.failures import database_failure
from app.workers.journal_workspaces import upload_workspace

logger = logging.getLogger(__name__)


def display_filename(filename: str | None, extension: str) -> str:
    name = (filename or "upload").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:240]
    return name if name not in {"", ".", ".."} else f"upload.{extension}"


class ContractService:
    def __init__(self, repository: ContractRepository, storage: ContractStorage):
        self.repository = repository
        self.storage = storage

    def upload_contract(self, owner_id: UUID, upload: UploadFile) -> ContractCreated:
        # Never read() the entire stream; the independent copy limit defends non-HTTP callers too.
        identifier = uuid4()
        with upload_workspace(identifier, owner_id, identifier) as workspace:
            path = workspace.path / "source"
            size = 0
            with path.open("wb") as target:
                while chunk := upload.file.read(COPY_CHUNK):
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise ApiError(413, "FILE_TOO_LARGE", "Maximum file size is 20 MiB.")
                    target.write(chunk)
            if not size:
                raise ApiError(422, "EMPTY_FILE", "The uploaded file is empty.")
            try:
                content_type, extension = validate_file(path)
            except (ValueError, subprocess.TimeoutExpired):
                raise ApiError(
                    415, "UNSUPPORTED_MEDIA_TYPE", "Invalid, unsafe or unsupported document."
                ) from None
            contract_id = str(identifier)
            owner = str(owner_id)
            storage_path = f"{owner}/{contract_id}/source.{extension}"
            metadata = {
                "id": contract_id,
                "owner_id": owner,
                "storage_path": storage_path,
                "original_filename": display_filename(upload.filename, extension),
                "detected_content_type": content_type,
                "size_bytes": size,
            }
            try:
                self.storage.ensure_private()
                self.repository.reserve(metadata)
            except Exception as exc:
                # No Storage object has been attempted; an ambiguous insert may leave a pending row.
                logger.error("contract_upload_reservation_failed contract_id=%s", contract_id)
                raise database_failure(exc, resource="Contract", operation="store") from None
            try:
                self.storage.upload(storage_path, path, content_type)
                row = self.repository.ready(contract_id, owner)
                response = ContractCreated(
                    contract_id=row["id"],
                    **{
                        key: row[key]
                        for key in (
                            "original_filename",
                            "detected_content_type",
                            "size_bytes",
                            "deletion_status",
                            "created_at",
                        )
                    },
                )
                if str(response.contract_id) != contract_id:
                    raise ValueError("Mismatched metadata")
                return response
            except Exception as exc:
                # Finalization may have committed despite a timeout. Confirm a blocking state
                # before deletion; if DB is unavailable, retain the object and journal for recovery.
                self._compensate(
                    contract_id,
                    owner,
                    storage_path,
                    retain_object=error_metadata(exc)["status_code"] == "409",
                )
                raise database_failure(exc, resource="Contract", operation="store") from None

    def _compensate(
        self, contract_id: str, owner_id: str, storage_path: str, *, retain_object: bool = False
    ) -> None:
        try:
            self.repository.require_cleanup(contract_id, owner_id)
        except Exception:
            logger.error("contract_upload_reconciliation_required contract_id=%s", contract_id)
            return
        if retain_object:
            # A 409 did not create this object. Never delete an existing conflicting object.
            logger.error("contract_upload_object_conflict contract_id=%s", contract_id)
            return
        try:
            self.storage.remove(storage_path)
        except Exception:
            logger.error("contract_upload_cleanup_required contract_id=%s", contract_id)
            return
        try:
            self.repository.discard(contract_id, owner_id)
        except Exception:
            logger.error("contract_upload_metadata_cleanup_required contract_id=%s", contract_id)
