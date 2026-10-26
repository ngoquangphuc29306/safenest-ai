"""Proposed room read contract; see docs/backend/ROOMS_API.md for pending decisions."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

FilterText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Amenity = Annotated[str, StringConstraints(pattern=r"^[\w -]{1,50}$", strip_whitespace=True)]
Money = Annotated[int, Field(ge=0, le=9223372036854775807)]
Area = Annotated[Decimal, Field(gt=0, le=Decimal("99999999.99"), decimal_places=2)]


class RoomFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10000)
    sort: Literal["newest", "rent_asc", "rent_desc"] = "newest"
    province: FilterText | None = None
    district: FilterText | None = None
    min_rent_vnd: Money | None = None
    max_rent_vnd: Money | None = None
    min_deposit_vnd: Money | None = None
    max_deposit_vnd: Money | None = None
    min_area_m2: Area | None = None
    max_area_m2: Area | None = None
    availability: FilterText | None = None
    amenities: list[Amenity] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def ordered_ranges(self) -> Self:
        for low, high in (
            (self.min_rent_vnd, self.max_rent_vnd),
            (self.min_deposit_vnd, self.max_deposit_vnd),
            (self.min_area_m2, self.max_area_m2),
        ):
            if low is not None and high is not None and low > high:
                raise ValueError("Minimum must not exceed maximum")
        return self


class RoomImage(BaseModel):
    # Storage paths and arbitrary bucket URLs are deliberately not public API fields.
    display_order: int = Field(ge=0)
    alt_text: str | None = None


class RoomCost(BaseModel):
    cost_type: str
    disclosure_status: Literal["specified", "unknown", "not_applicable"]
    amount_vnd: Money | None
    billing_period: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def valid_disclosure(self) -> Self:
        if (self.disclosure_status == "specified") != (self.amount_vnd is not None):
            raise ValueError("Cost disclosure and amount disagree")
        return self


class Room(BaseModel):
    listing_id: UUID
    title: str
    description: str
    province: str
    district: str | None = None
    rent_vnd: Money
    deposit_vnd: Money | None
    area_m2: Area
    availability: str
    available_from: date | None = None
    amenities: list[str]
    published_at: datetime
    images: list[RoomImage] = Field(default_factory=list)
    costs: list[RoomCost] = Field(default_factory=list)


class PublicRoomRecord(Room):
    """Internal view record, never a route response model."""

    listing_version_id: UUID


class RoomPage(BaseModel):
    items: list[Room]
    limit: int
    offset: int
    has_more: bool
