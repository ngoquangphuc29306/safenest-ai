"""Opt-in prototype HTTP details; see MVP_IMPLEMENTATION and REVIEW_API_PROPOSAL."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import ValidationError

from app.core.errors import ApiError, ErrorEnvelope
from app.core.rate_limit import get_rate_limiter, limiter_unavailable
from app.core.security import get_current_user_id
from app.repositories.reviews import ReviewRepository
from app.schemas.contracts import ContractCreated, ContractPage
from app.schemas.reviews import (
    DeletionAccepted,
    DeletionResponse,
    ReviewAccepted,
    ReviewCreateRequest,
    ReviewPage,
    VersionedContractReviewResponse,
)
from app.services.reviews import ReviewService, require_enabled

router = APIRouter(
    tags=["contract lifecycle prototype"],
    responses={n: {"model": ErrorEnvelope} for n in (401, 404, 409, 415, 422, 429, 500, 503)},
)
Actor = Annotated[UUID, Depends(get_current_user_id)]


def get_review_service(request: Request) -> ReviewService:
    settings = request.app.state.review_settings
    require_enabled(settings)
    return ReviewService(ReviewRepository(), settings)


Service = Annotated[ReviewService, Depends(get_review_service)]


def review_admission(request: Request, actor: Actor) -> UUID:
    settings = request.app.state.review_settings
    require_enabled(settings)
    limiter = get_rate_limiter(request)
    try:
        limiter.check_rate(
            "contract_review:user",
            str(actor),
            limit=settings.user_requests,
            seconds=settings.user_window_seconds,
        )
    except ApiError:
        raise
    except Exception:
        limiter.mark_failed()
        raise limiter_unavailable() from None
    return actor


def json_content_type(request: Request) -> None:
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Use application/json.")


async def read_review_body(
    request: Request, actor: Annotated[UUID, Depends(review_admission)]
) -> UUID:
    # Explicit dependency ordering: IP middleware -> verified Auth -> user quota -> JSON bytes.
    json_content_type(request)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 2048:
            raise ApiError(413, "REQUEST_TOO_LARGE", "Review request is too large.")
        data.extend(chunk)
    try:
        ReviewCreateRequest.model_validate_json(bytes(data))
    except ValidationError:
        raise ApiError(
            422, "VALIDATION_ERROR", "An explicit empty JSON object is required."
        ) from None
    return actor


@router.post(
    "/contracts/{contract_id}/reviews",
    response_model=ReviewAccepted,
    status_code=202,
    responses={
        200: {"model": ReviewAccepted},
        413: {"model": ErrorEnvelope},
        429: {
            "model": ErrorEnvelope,
            "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
        },
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ReviewCreateRequest.model_json_schema()}},
        }
    },
    description="Opt-in prototype; exact HTTP details pending team review.",
)
def create_review(
    contract_id: UUID,
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
    response: Response,
    actor: Annotated[UUID, Depends(read_review_body)],
    service: Service,
):
    if key.version != 4:
        raise ApiError(422, "VALIDATION_ERROR", "Idempotency-Key must be a UUID v4.")
    result, created = service.create(actor, contract_id, key)
    response.status_code = 202 if created else 200
    response.headers["Location"] = result.status_url
    return result


@router.get("/reviews/{review_id}", response_model=VersionedContractReviewResponse)
def get_review(review_id: UUID, actor: Actor, service: Service):
    return service.get(actor, review_id)


@router.get("/contracts", response_model=ContractPage)
def list_contracts(
    actor: Actor,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
):
    return service.contracts(actor, limit, offset)


@router.get("/contracts/{contract_id}", response_model=ContractCreated)
def get_contract(contract_id: UUID, actor: Actor, service: Service):
    return service.contract(actor, contract_id)


@router.get(
    "/contracts/{contract_id}/reviews",
    response_model=ReviewPage,
    description="Prototype bounded review history; exact extension pending team review.",
)
def review_history(
    contract_id: UUID,
    actor: Actor,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
):
    return service.history(actor, contract_id, limit, offset)


@router.delete("/contracts/{contract_id}", response_model=DeletionAccepted, status_code=202)
def delete_contract(contract_id: UUID, actor: Actor, service: Service, response: Response):
    result = service.delete(actor, contract_id)
    response.headers["Location"] = result.status_url
    return result


@router.get("/deletion-requests/{deletion_id}", response_model=DeletionResponse)
def get_deletion(deletion_id: UUID, actor: Actor, service: Service):
    return service.deletion(actor, deletion_id)
