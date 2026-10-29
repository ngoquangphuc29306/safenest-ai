from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.errors import ErrorEnvelope
from app.core.security import get_current_user_id
from app.repositories.accounts import AccountRepository
from app.schemas.accounts import Profile, ProfilePatch, RoleActivation
from app.services.accounts import AccountService

router = APIRouter(
    prefix="/me",
    tags=["account"],
    responses={n: {"model": ErrorEnvelope} for n in (401, 403, 409, 422, 500, 503)},
)


def get_account_service() -> AccountService:
    return AccountService(AccountRepository())


Actor = Annotated[UUID, Depends(get_current_user_id)]
Service = Annotated[AccountService, Depends(get_account_service)]


@router.get("", response_model=Profile)
def get_me(actor: Actor, service: Service) -> Profile:
    return service.get(actor)


@router.patch("", response_model=Profile)
def patch_me(body: ProfilePatch, actor: Actor, service: Service) -> Profile:
    return service.patch(actor, body)


@router.post("/roles", response_model=Profile)
def activate_role(body: RoleActivation, actor: Actor, service: Service) -> Profile:
    return service.activate(actor, body.role)


def require_landlord(actor: Actor, service: Service) -> UUID:
    return service.require_role(actor, "landlord")


def require_admin(actor: Actor, service: Service) -> UUID:
    return service.require_role(actor, "admin")
