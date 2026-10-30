"""Owner/admin listing DTOs. Exact write DTOs are prototype choices, not new team decisions."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.rooms import Amenity, Area, Money, RoomCost

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Latitude = Annotated[Decimal, Field(ge=-90, le=90, decimal_places=6)]
Longitude = Annotated[Decimal, Field(ge=-180, le=180, decimal_places=6)]
RequestMoney = Annotated[int, Field(strict=True, ge=0, le=9223372036854775807)]
Amenities = Annotated[list[Amenity], Field(max_length=20)]


class ImageAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_id: UUID
    display_order: int = Field(ge=0)
    alt_text: str | None = None


class DraftCost(RoomCost):
    model_config = ConfigDict(extra="forbid")
    cost_type: Text
    amount_vnd: RequestMoney | None


class ListingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text
    description: str = ""
    address_line: Text
    province: Text
    district: Text | None = None
    ward: Text | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    rent_vnd: RequestMoney
    deposit_vnd: RequestMoney | None = None
    area_m2: Area
    availability: Text
    available_from: date | None = None
    amenities: Amenities = Field(default_factory=list)
    images: list[ImageAttachment] = Field(default_factory=list)
    costs: list[DraftCost] = Field(default_factory=list)

    @model_validator(mode="after")
    def coordinates(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Coordinates must be supplied together")
        return self


class ListingPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text | None = None
    description: str | None = None
    address_line: Text | None = None
    province: Text | None = None
    district: Text | None = None
    ward: Text | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    rent_vnd: RequestMoney | None = None
    deposit_vnd: RequestMoney | None = None
    area_m2: Area | None = None
    availability: Text | None = None
    available_from: date | None = None
    amenities: Amenities | None = None
    images: list[ImageAttachment] | None = None
    costs: list[DraftCost] | None = None


class ManagedImage(BaseModel):
    id: UUID
    media_id: UUID | None = None
    display_order: int
    alt_text: str | None = None


class ManagedVersion(BaseModel):
    id: UUID
    version_number: int
    status: Literal["draft", "pending_review", "approved", "rejected", "withdrawn"]
    title: str
    description: str
    address_line: str
    province: str
    district: str | None = None
    ward: str | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    rent_vnd: Money
    deposit_vnd: Money | None
    area_m2: Area
    availability: str
    available_from: date | None = None
    amenities: list[str]
    rejection_reason: str | None = None
    images: list[ManagedImage]
    costs: list[RoomCost]


class ManagedListing(BaseModel):
    id: UUID
    landlord_visibility: Literal["visible", "hidden"]
    current_public_version_id: UUID | None
    admin_blocked: bool
    created_at: datetime
    versions: list[ManagedVersion]
    versions_has_more: bool = False


class ListingSummary(BaseModel):
    id: UUID
    landlord_visibility: Literal["visible", "hidden"]
    current_public_version_id: UUID | None
    admin_blocked: bool
    created_at: datetime
    title: str | None = None
    latest_version_status: (
        Literal["draft", "pending_review", "approved", "rejected", "withdrawn"] | None
    ) = None


class VersionPage(BaseModel):
    listing_id: UUID
    items: list[ManagedVersion]
    limit: int
    offset: int
    has_more: bool


class ListingPage(BaseModel):
    items: list[ListingSummary]
    limit: int
    offset: int
    has_more: bool


class ModerationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected", "needs_more_info"]
    reason: Text | None = None

    @model_validator(mode="after")
    def reason_required(self) -> Self:
        if self.decision != "approved" and self.reason is None:
            raise ValueError("A decision reason is required")
        return self


class AdminReason(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Text


class ModerationQueueItem(BaseModel):
    id: UUID
    listing_id: UUID
    version_number: int
    status: str
    title: str
    submitted_at: datetime | None


class ModerationQueue(BaseModel):
    items: list[ModerationQueueItem]
    limit: int
    offset: int
    has_more: bool
