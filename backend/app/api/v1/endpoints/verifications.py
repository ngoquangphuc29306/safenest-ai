from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.file_responses import FILE_BODY, FILE_CONTENT_RESPONSES, document_response
from app.api.private_files import (
    complete_private_upload,
    require_verification_enabled,
    require_verification_upload,
)
from app.api.v1.endpoints.accounts import require_admin, require_landlord
from app.core.errors import ErrorEnvelope
from app.core.private_file_config import PrivateFileSettings
from app.integrations.supabase.private_files import PrivateFileStorage
from app.repositories.verifications import VerificationRepository
from app.schemas.private_files import UploadedFile
from app.schemas.verifications import (
    CaseStatus,
    CaseType,
    PublicVerification,
    ReopenVerification,
    VerificationCase,
    VerificationDecision,
    VerificationPage,
)
from app.services.verifications import VerificationService

errors = {n: {"model": ErrorEnvelope} for n in (401, 403, 404, 409, 413, 415, 422, 429, 500, 503)}
errors[429]["headers"] = {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}}
router = APIRouter(
    tags=["verification prototype"],
    dependencies=[Depends(require_verification_enabled)],
    responses=errors,
)
Landlord = Annotated[UUID, Depends(require_landlord)]
Admin = Annotated[UUID, Depends(require_admin)]
UploadActor = Annotated[UUID, Depends(require_verification_upload, scope="function")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10000)]


def get_verification_service(
    settings: Annotated[PrivateFileSettings, Depends(require_verification_enabled)],
):
    return VerificationService(VerificationRepository(), PrivateFileStorage(settings.bucket))


Service = Annotated[VerificationService, Depends(get_verification_service)]


@router.post("/landlord/verification-cases", status_code=201, response_model=VerificationCase)
def create_identity(actor: Landlord, service: Service):
    return service.case(actor, "identity", "create")


@router.get("/landlord/verification-cases", response_model=VerificationPage)
def list_identity(actor: Landlord, service: Service, limit: Limit = 20, offset: Offset = 0):
    return service.list(actor, "identity", None, False, None, limit, offset)


@router.get("/landlord/verification-cases/{case_id}", response_model=VerificationCase)
def get_identity(case_id: UUID, actor: Landlord, service: Service):
    return service.case(actor, "identity", "get", case_id)


@router.post("/landlord/verification-cases/{case_id}/submit", response_model=VerificationCase)
def submit_identity(case_id: UUID, actor: Landlord, service: Service):
    return service.case(actor, "identity", "submit", case_id)


@router.post(
    "/landlord/verification-cases/{case_id}/documents",
    status_code=201,
    response_model=UploadedFile,
    openapi_extra=FILE_BODY,
)
async def upload_identity(case_id: UUID, request: Request, actor: UploadActor, service: Service):
    return await complete_private_upload(
        request, lambda file: service.upload(actor, "identity", case_id, None, file)
    )


@router.get(
    "/landlord/verification-cases/{case_id}/documents/{file_id}/content",
    response_class=Response,
    responses=FILE_CONTENT_RESPONSES,
)
def read_identity(case_id: UUID, file_id: UUID, actor: Landlord, service: Service):
    return document_response(service.document(actor, "identity", case_id, None, file_id, False))


@router.post(
    "/landlord/listings/{listing_id}/verification-cases",
    status_code=201,
    response_model=VerificationCase,
)
def create_rental(listing_id: UUID, actor: Landlord, service: Service):
    return service.case(actor, "rental", "create", listing_id=listing_id)


@router.get("/landlord/listings/{listing_id}/verification-cases", response_model=VerificationPage)
def list_rental(
    listing_id: UUID, actor: Landlord, service: Service, limit: Limit = 20, offset: Offset = 0
):
    return service.list(actor, "rental", listing_id, False, None, limit, offset)


@router.get(
    "/landlord/listings/{listing_id}/verification-cases/{case_id}", response_model=VerificationCase
)
def get_rental(listing_id: UUID, case_id: UUID, actor: Landlord, service: Service):
    return service.case(actor, "rental", "get", case_id, listing_id)


@router.post(
    "/landlord/listings/{listing_id}/verification-cases/{case_id}/submit",
    response_model=VerificationCase,
)
def submit_rental(listing_id: UUID, case_id: UUID, actor: Landlord, service: Service):
    return service.case(actor, "rental", "submit", case_id, listing_id)


@router.post(
    "/landlord/listings/{listing_id}/verification-cases/{case_id}/documents",
    status_code=201,
    response_model=UploadedFile,
    openapi_extra=FILE_BODY,
)
async def upload_rental(
    listing_id: UUID, case_id: UUID, request: Request, actor: UploadActor, service: Service
):
    return await complete_private_upload(
        request, lambda file: service.upload(actor, "rental", case_id, listing_id, file)
    )


@router.get(
    "/landlord/listings/{listing_id}/verification-cases/{case_id}/documents/{file_id}/content",
    response_class=Response,
    responses=FILE_CONTENT_RESPONSES,
)
def read_rental(listing_id: UUID, case_id: UUID, file_id: UUID, actor: Landlord, service: Service):
    return document_response(service.document(actor, "rental", case_id, listing_id, file_id, False))


@router.get("/admin/verification-cases", response_model=VerificationPage)
def queue(
    actor: Admin,
    service: Service,
    type: CaseType,
    status: CaseStatus = "pending",
    limit: Limit = 20,
    offset: Offset = 0,
):
    return service.list(actor, type, None, True, status, limit, offset)


@router.get("/admin/verification-cases/{case_id}", response_model=VerificationCase)
def admin_case(case_id: UUID, type: CaseType, actor: Admin, service: Service):
    return service.case(actor, type, "admin_get", case_id)


@router.post("/admin/verification-cases/{case_id}/decision", response_model=VerificationCase)
def decide(
    case_id: UUID, type: CaseType, body: VerificationDecision, actor: Admin, service: Service
):
    return service.case(
        actor, type, "decision", case_id, decision=body.decision, reason=body.reason
    )


@router.post("/admin/verification-cases/{case_id}/reopen", response_model=VerificationCase)
def reopen(case_id: UUID, type: CaseType, body: ReopenVerification, actor: Admin, service: Service):
    return service.case(actor, type, "reopen", case_id, reason=body.reason)


@router.get(
    "/admin/verification-cases/{case_id}/documents/{file_id}/content",
    response_class=Response,
    responses=FILE_CONTENT_RESPONSES,
)
def read_admin(case_id: UUID, file_id: UUID, type: CaseType, actor: Admin, service: Service):
    return document_response(service.document(actor, type, case_id, None, file_id, True))


@router.get("/rooms/{listing_id}/verification", response_model=PublicVerification)
def public_badges(listing_id: UUID, service: Service):
    return service.badges(listing_id)
