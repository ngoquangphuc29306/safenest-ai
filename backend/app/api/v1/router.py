from fastapi import APIRouter

from app.api.v1.endpoints.contracts import router as contracts_router
from app.api.v1.endpoints.rooms import router as rooms_router

router = APIRouter(prefix="/api/v1")
router.include_router(rooms_router)
router.include_router(contracts_router)
