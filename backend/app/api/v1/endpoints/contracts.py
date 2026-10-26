from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.core.errors import ApiError, ErrorEnvelope
from app.core.security import get_current_user_id
from app.integrations.contract_multipart import read_contract_form
from app.integrations.supabase.contract_storage import ContractStorage
from app.repositories.contracts import ContractRepository
from app.schemas.contracts import ContractCreated
from app.services.contracts import ContractService

router = APIRouter(prefix="/contracts", tags=["contracts"])


def get_contract_service() -> ContractService:
    return ContractService(ContractRepository(), ContractStorage())


@router.post(
    "",
    status_code=201,
    response_model=ContractCreated,
    responses={status: {"model": ErrorEnvelope} for status in (400, 401, 413, 415, 422, 500, 503)},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "additionalProperties": False,
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
    description="Private PDF/JPEG/PNG upload. Response fields/validation safeguards are proposed; see CONTRACT_UPLOAD.md.",
)
async def upload_contract(
    request: Request,
    owner_id: Annotated[UUID, Depends(get_current_user_id)],
    service: Annotated[ContractService, Depends(get_contract_service)],
) -> ContractCreated:
    form = await read_contract_form(request)
    try:
        return await run_in_threadpool(service.upload_contract, owner_id, form["file"])
    except ApiError:
        raise
    except Exception:
        raise ApiError(500, "INTERNAL_ERROR", "Unable to store contract.") from None
    finally:
        await form.close()
