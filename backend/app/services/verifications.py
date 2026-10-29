from uuid import UUID

from starlette.datastructures import UploadFile

from app.integrations.supabase.private_files import PrivateFileStorage
from app.repositories.verifications import VerificationRepository
from app.schemas.private_files import StoredFile
from app.schemas.verifications import PublicVerification, VerificationCase, VerificationPage
from app.services.operations import operation
from app.services.private_files import PrivateFileUploader


class VerificationService:
    def __init__(self, repository: VerificationRepository, storage: PrivateFileStorage):
        self.repository = repository
        self.storage = storage

    @staticmethod
    def scope(case_type: str, case_id: UUID | None = None, listing_id: UUID | None = None):
        return {
            "p_type": case_type,
            "p_case_id": str(case_id) if case_id else None,
            "p_listing_id": str(listing_id) if listing_id else None,
        }

    def case(
        self,
        actor: UUID,
        case_type: str,
        action: str,
        case_id: UUID | None = None,
        listing_id: UUID | None = None,
        decision: str | None = None,
        reason: str | None = None,
    ):
        def execute():
            result = VerificationCase.model_validate(
                self.repository.command(
                    "verification_case_command",
                    actor,
                    **self.scope(case_type, case_id, listing_id),
                    p_action=action,
                    p_decision=decision,
                    p_reason=reason,
                )
            )
            if (
                result.type != case_type
                or (case_id and result.id != case_id)
                or (listing_id and result.listing_id != listing_id)
            ):
                raise ValueError("Unexpected case identity")
            return result

        return operation(execute)

    def list(
        self,
        actor: UUID,
        case_type: str,
        listing_id: UUID | None,
        admin: bool,
        status: str | None,
        limit: int,
        offset: int,
    ):
        def execute():
            rows = self.repository.command(
                "list_verification_cases",
                actor,
                p_type=case_type,
                p_listing_id=str(listing_id) if listing_id else None,
                p_admin=admin,
                p_status=status,
                p_limit=limit + 1,
                p_offset=offset,
            )
            if not isinstance(rows, list):
                raise ValueError("Invalid case page")
            items = [VerificationCase.model_validate(row) for row in rows]
            if any(
                c.type != case_type or (listing_id and c.listing_id != listing_id) for c in items
            ):
                raise ValueError("Unexpected page identity")
            return VerificationPage(
                items=items[:limit], limit=limit, offset=offset, has_more=len(items) > limit
            )

        return operation(execute)

    def upload(
        self, actor: UUID, case_type: str, case_id: UUID, listing_id: UUID | None, file: UploadFile
    ):
        # Scope check before parsing the local document or contacting private Storage.
        self.case(actor, case_type, "get", case_id, listing_id)
        parameters = self.scope(case_type, case_id, listing_id)

        def reserve(**metadata):
            return self.repository.command(
                "prepare_verification_document", actor, **parameters, **metadata
            )

        def transition(file_id, status):
            return self.repository.command(
                "transition_verification_document",
                actor,
                **parameters,
                p_file_id=str(file_id),
                p_status=status,
            )

        return PrivateFileUploader(
            self.storage,
            max_bytes=20971520,
            allowed_types={"application/pdf", "image/jpeg", "image/png"},
        ).upload(actor, case_id, file, reserve=reserve, transition=transition)

    def document(
        self,
        actor: UUID,
        case_type: str,
        case_id: UUID,
        listing_id: UUID | None,
        file_id: UUID,
        admin: bool,
    ):
        def execute():
            result = StoredFile.model_validate(
                self.repository.command(
                    "get_verification_document",
                    actor,
                    **self.scope(case_type, case_id, listing_id),
                    p_file_id=str(file_id),
                    p_admin=admin,
                )
            )
            extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[
                result.detected_content_type
            ]
            if (
                result.file_id != file_id
                or result.resource_id != case_id
                or result.upload_status != "ready"
                or (not admin and result.owner_id != actor)
                or result.storage_path
                != f"{result.owner_id}/{case_id}/{file_id}/source.{extension}"
            ):
                raise ValueError("Unexpected private file identity")
            self.storage.ensure_private()
            return result, self.storage.download(result.storage_path, result.size_bytes)

        return operation(execute)

    def badges(self, listing_id: UUID):
        def execute():
            result = PublicVerification.model_validate(self.repository.public_badges(listing_id))
            if result.listing_id != listing_id:
                raise ValueError("Unexpected listing identity")
            return result

        return operation(execute)
