"""Pure AI extraction endpoint (no database writes)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_extraction_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import DataEnvelope, ExtractionRequest, ExtractionResult
from app.services.extraction_service import ExtractionService

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/extract-tasks", response_model=DataEnvelope[ExtractionResult])
async def extract_tasks(
    payload: ExtractionRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ExtractionService = Depends(get_extraction_service),
) -> DataEnvelope[ExtractionResult]:
    result = await service.extract_tasks(user, payload)
    return DataEnvelope(data=result)
