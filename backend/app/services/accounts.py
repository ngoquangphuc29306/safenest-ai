"""Current-user profile operations with a fixed non-admin activation policy."""

from uuid import UUID

from app.core.errors import ApiError
from app.repositories.accounts import AccountRepository
from app.schemas.accounts import Profile, ProfilePatch
from app.services.operations import operation


class AccountService:
    def __init__(self, repository: AccountRepository):
        self.repository = repository

    def get(self, actor: UUID) -> Profile:
        def read() -> Profile:
            profile = Profile.model_validate(self.repository.get_profile(actor))
            if profile.user_id != actor:
                raise ValueError("Unexpected profile owner")
            return profile

        return operation(read)

    def patch(self, actor: UUID, request: ProfilePatch) -> Profile:
        operation(
            lambda: self.repository.update_profile(actor, request.model_dump(exclude_unset=True))
        )
        return self.get(actor)

    def activate(self, actor: UUID, role: str) -> Profile:
        if role not in {"tenant", "landlord"}:
            raise ApiError(403, "FORBIDDEN", "This role cannot be self-assigned.")
        operation(lambda: self.repository.activate_role(actor, role))
        return self.get(actor)

    def require_role(self, actor: UUID, role: str) -> UUID:
        profile = self.get(actor)
        if role not in profile.roles:
            raise ApiError(403, "FORBIDDEN", "This operation requires an authorized role.")
        return actor
