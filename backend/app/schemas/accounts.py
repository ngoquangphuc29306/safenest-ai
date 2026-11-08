"""Profile fields and non-admin role activation; never deserialize role authority from a JWT."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Phone = Annotated[str, StringConstraints(pattern=r"^\+?[0-9]{8,15}$")]
AppRole = Literal["tenant", "landlord", "admin"]


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: ProfileName | None = None
    phone: Phone | None = None
    phone_sharing_consent: bool | None = Field(default=None, strict=True)


class RoleActivation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["tenant", "landlord"]


class Profile(BaseModel):
    user_id: UUID
    full_name: str | None = None
    phone: str | None = None
    phone_sharing_consent_at: AwareDatetime | None = None
    roles: list[AppRole]
