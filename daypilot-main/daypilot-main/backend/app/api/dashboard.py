"""Dashboard aggregation endpoint."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_dashboard_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import Dashboard, DataEnvelope
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("", response_model=DataEnvelope[Dashboard])
async def get_dashboard(
    target_date: date | None = Query(default=None, alias="date"),
    user: AuthenticatedUser = Depends(get_current_user),
    service: DashboardService = Depends(get_dashboard_service),
) -> DataEnvelope[Dashboard]:
    dashboard = await service.get_dashboard(user, target_date=target_date)
    return DataEnvelope(data=dashboard)
