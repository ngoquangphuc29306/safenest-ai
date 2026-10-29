from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.accounts import Phone


class ContactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID
    phone: Phone
