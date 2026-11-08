from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.private_files import UploadedFile


class OwnerMediaPage(BaseModel):
    listing_id: UUID
    items: list[UploadedFile]
    limit: int
    offset: int
    has_more: bool


class PublicImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: UUID
    display_order: int = Field(ge=0)
    alt_text: str | None
    content_url: str


class PublicImagePage(BaseModel):
    listing_id: UUID
    items: list[PublicImage]
