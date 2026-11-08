from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.api.v1.endpoints.accounts import require_admin, require_landlord
from app.core.errors import ErrorEnvelope
from app.repositories.listings import ListingRepository
from app.schemas.listings import (
    AdminReason,
    ListingDraft,
    ListingPage,
    ListingPatch,
    ManagedListing,
    ManagedVersion,
    ModerationDecision,
    ModerationQueue,
    VersionPage,
)
from app.services.listings import ListingService

errors = {n: {"model": ErrorEnvelope} for n in (401, 403, 404, 409, 422, 500, 503)}
router = APIRouter(prefix="/landlord/listings", tags=["landlord listings"], responses=errors)
admin_router = APIRouter(prefix="/admin", tags=["admin moderation"], responses=errors)
Landlord = Annotated[UUID, Depends(require_landlord)]
Admin = Annotated[UUID, Depends(require_admin)]


def get_listing_service() -> ListingService:
    return ListingService(ListingRepository())


Service = Annotated[ListingService, Depends(get_listing_service)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10000)]


@router.get("", response_model=ListingPage)
def list_listings(actor: Landlord, service: Service, limit: Limit = 20, offset: Offset = 0):
    return service.list(actor, limit, offset)


@router.post("", status_code=201, response_model=ManagedListing)
def create_listing(body: ListingDraft, actor: Landlord, service: Service):
    return service.create(actor, body)


@router.get("/{listing_id}", response_model=ManagedListing)
def get_listing(listing_id: UUID, actor: Landlord, service: Service):
    return service.get(actor, listing_id)


@router.delete(
    "/{listing_id}",
    status_code=204,
    description="Prototype soft archive: unpublish and prevent further owner edits; not physical erasure.",
)
def archive_listing(listing_id: UUID, actor: Landlord, service: Service):
    service.archive(actor, listing_id)
    return Response(status_code=204)


@router.post("/{listing_id}/versions", status_code=201, response_model=ManagedListing)
def new_version(listing_id: UUID, body: ListingDraft, actor: Landlord, service: Service):
    return service.new_version(actor, listing_id, body)


@router.get(
    "/{listing_id}/versions",
    response_model=VersionPage,
    description="Prototype stable newest-version-first pagination; detail contains only latest ten versions.",
)
def list_versions(
    listing_id: UUID, actor: Landlord, service: Service, limit: Limit = 20, offset: Offset = 0
):
    return service.versions(actor, listing_id, limit, offset)


@router.patch("/{listing_id}/versions/{version_id}", response_model=ManagedListing)
def patch_version(
    listing_id: UUID, version_id: UUID, body: ListingPatch, actor: Landlord, service: Service
):
    return service.patch(actor, listing_id, version_id, body)


@router.post("/{listing_id}/versions/{version_id}/submit", response_model=ManagedListing)
def submit_version(listing_id: UUID, version_id: UUID, actor: Landlord, service: Service):
    return service.submit(actor, listing_id, version_id)


@router.post("/{listing_id}/hide", response_model=ManagedListing)
def hide_listing(listing_id: UUID, actor: Landlord, service: Service):
    return service.visibility(actor, listing_id, False)


@router.post("/{listing_id}/show", response_model=ManagedListing)
def show_listing(listing_id: UUID, actor: Landlord, service: Service):
    return service.visibility(actor, listing_id, True)


@admin_router.get("/listing-versions", response_model=ModerationQueue)
def queue(
    actor: Admin,
    service: Service,
    status: Literal["pending_review", "approved", "rejected"] = "pending_review",
    limit: Limit = 20,
    offset: Offset = 0,
):
    return service.queue(actor, status, limit, offset)


@admin_router.post("/listing-versions/{version_id}/moderation", status_code=204)
def moderate(version_id: UUID, body: ModerationDecision, actor: Admin, service: Service):
    service.moderate(actor, version_id, body)
    return Response(status_code=204)


@admin_router.get(
    "/listing-versions/{version_id}",
    response_model=ManagedVersion,
    description="Prototype admin snapshot detail for moderation; not a public room response.",
)
def moderation_version(version_id: UUID, actor: Admin, service: Service):
    return service.moderation_version(actor, version_id)


@admin_router.post("/listings/{listing_id}/emergency-hide", status_code=204)
def emergency_hide(listing_id: UUID, body: AdminReason, actor: Admin, service: Service):
    service.block(actor, listing_id, True, body.reason)
    return Response(status_code=204)


@admin_router.post("/listings/{listing_id}/emergency-unhide", status_code=204)
def emergency_unhide(listing_id: UUID, body: AdminReason, actor: Admin, service: Service):
    service.block(actor, listing_id, False, body.reason)
    return Response(status_code=204)
