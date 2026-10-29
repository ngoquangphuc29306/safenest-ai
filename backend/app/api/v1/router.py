from fastapi import APIRouter

from app.api.v1.endpoints.accounts import router as accounts_router
from app.api.v1.endpoints.contacts import router as contacts_router
from app.api.v1.endpoints.contracts import router as contracts_router
from app.api.v1.endpoints.listing_media import router as listing_media_router
from app.api.v1.endpoints.listings import admin_router
from app.api.v1.endpoints.listings import router as listings_router
from app.api.v1.endpoints.reviews import router as reviews_router
from app.api.v1.endpoints.rooms import router as rooms_router
from app.api.v1.endpoints.verifications import router as verifications_router

router = APIRouter(prefix="/api/v1")
router.include_router(accounts_router)
router.include_router(verifications_router)
router.include_router(listing_media_router)
router.include_router(contacts_router)
router.include_router(listings_router)
router.include_router(admin_router)
router.include_router(reviews_router)
router.include_router(rooms_router)
router.include_router(contracts_router)
