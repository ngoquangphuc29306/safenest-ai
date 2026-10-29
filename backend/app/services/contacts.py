"""Contact disclosure counts only successful views, separately from upload/review quotas."""

from uuid import UUID

from app.core.errors import ApiError
from app.core.rate_limit import MemoryRateLimiter, limiter_unavailable
from app.repositories.contacts import ContactRepository
from app.schemas.contacts import ContactResponse
from app.services.operations import operation


class ContactService:
    def __init__(self, repository: ContactRepository, limiter: MemoryRateLimiter):
        self.repository = repository
        self.limiter = limiter

    def get(self, actor: UUID, listing_id: UUID) -> ContactResponse:
        def read():
            response = ContactResponse.model_validate(self.repository.get(actor, listing_id))
            if response.listing_id != listing_id:
                raise ValueError("Unexpected listing identity")
            return response

        response = operation(read)
        # Lookup failure is not a successful disclosure. Atomic admission below allows
        # at most 20 returned contact responses in (now-3600, now] per verified UUID.
        try:
            self.limiter.check_rate("contact_disclosure:user", str(actor), limit=20, seconds=3600)
        except ApiError:
            raise
        except Exception:
            self.limiter.mark_failed()
            raise limiter_unavailable() from None
        return response
