"""Profile endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_profile_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import DataEnvelope, Profile, ProfilePatch
from app.services.profile_service import ProfileService

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=DataEnvelope[Profile])
async def get_profile(
    user: AuthenticatedUser = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
) -> DataEnvelope[Profile]:
    profile = await service.get_profile(user)
    return DataEnvelope(data=profile)


@router.patch("", response_model=DataEnvelope[Profile])
async def update_profile(
    payload: ProfilePatch,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
) -> DataEnvelope[Profile]:
    profile = await service.update_profile(user, payload)
    return DataEnvelope(data=profile)
