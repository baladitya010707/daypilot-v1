"""Public health and dependency readiness endpoint."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.models import HealthResponse

router = APIRouter(tags=["health"])


async def _check_supabase_readiness(settings: Settings) -> str:
    if not settings.supabase_configured:
        return "not_configured"
    url = f"{settings.supabase_url}/auth/v1/health"
    headers = {"apikey": settings.supabase_publishable_key}
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(url, headers=headers)
        return "ok" if resp.status_code < 400 else "unavailable"
    except httpx.HTTPError:
        return "unavailable"


@router.get("/health", response_model=HealthResponse, response_model_exclude_none=True)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    db_status = await _check_supabase_readiness(settings)
    ai_status = (
        "rule_based"
        if settings.ai_provider == "rule_based"
        else ("gemini_configured" if settings.gemini_api_key.strip() else "fallback_rule_based")
    )
    return HealthResponse(
        status="ok",
        readiness={
            "database": db_status,
            "ai_extraction": ai_status,
        },
    )
