from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.file_responses import (
    FILE_BODY,
    FILE_CONTENT_RESPONSES,
    IMAGE_CONTENT_RESPONSES,
    document_response,
)
from app.api.private_files import (
    complete_private_upload,
    require_listing_media_enabled,
    require_listing_media_upload,
)
from app.api.v1.endpoints.accounts import require_admin, require_landlord
from app.core.errors import ErrorEnvelope
from app.core.private_file_config import PrivateFileSettings
from app.integrations.supabase.private_files import PrivateFileStorage
from app.repositories.listing_media import ListingMediaRepository
from app.schemas.listing_media import OwnerMediaPage, PublicImagePage
from app.schemas.private_files import UploadedFile
from app.services.listing_media import ListingMediaService

router = APIRouter(
    tags=["listing media prototype"],
    dependencies=[Depends(require_listing_media_enabled)],
    responses={
        n: {"model": ErrorEnvelope} for n in (401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
router.responses[429]["headers"] = {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}}


def get_media_service(
    settings: Annotated[PrivateFileSettings, Depends(require_listing_media_enabled)],
):
    return ListingMediaService(ListingMediaRepository(), PrivateFileStorage(settings.bucket))


Service = Annotated[ListingMediaService, Depends(get_media_service)]


@router.get("/landlord/listings/{listing_id}/media", response_model=OwnerMediaPage)
def owner_media(
    listing_id: UUID,
    actor: Annotated[UUID, Depends(require_landlord)],
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
):
    return service.list_owned(actor, listing_id, limit, offset)


@router.post(
    "/landlord/listings/{listing_id}/media",
    status_code=201,
    response_model=UploadedFile,
    openapi_extra=FILE_BODY,
)
async def upload_media(
    listing_id: UUID,
    request: Request,
    actor: Annotated[UUID, Depends(require_listing_media_upload, scope="function")],
    service: Service,
):
    return await complete_private_upload(
        request, lambda file: service.upload(actor, listing_id, file)
    )


@router.get(
    "/landlord/listings/{listing_id}/media/{media_id}/content",
    response_class=Response,
    responses=FILE_CONTENT_RESPONSES,
)
def owner_image(
    listing_id: UUID,
    media_id: UUID,
    actor: Annotated[UUID, Depends(require_landlord)],
    service: Service,
):
    return document_response(service.content(listing_id, media_id, actor))


@router.get("/rooms/{listing_id}/images", response_model=PublicImagePage)
def public_images(listing_id: UUID, service: Service):
    return service.list(listing_id)


@router.get(
    "/rooms/{listing_id}/images/{image_id}/content",
    response_class=Response,
    responses=FILE_CONTENT_RESPONSES,
)
def public_image(listing_id: UUID, image_id: UUID, service: Service):
    row, data = service.content(listing_id, image_id)
    return Response(
        data,
        media_type=row.detected_content_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/admin/listing-versions/{version_id}/images/{image_id}/content",
    response_class=Response,
    responses=IMAGE_CONTENT_RESPONSES,
)
def admin_version_image(
    version_id: UUID,
    image_id: UUID,
    actor: Annotated[UUID, Depends(require_admin)],
    service: Service,
):
    row, data = service.admin_content(actor, version_id, image_id)
    return Response(
        data,
        media_type=row.detected_content_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
