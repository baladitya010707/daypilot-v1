"""Business logic for profile read/update."""

from __future__ import annotations

from app.core.auth import AuthenticatedUser
from app.repositories.base import AppRepository
from app.schemas.models import Profile, ProfilePatch


class ProfileService:
    def __init__(self, repo: AppRepository) -> None:
        self._repo = repo

    async def get_profile(self, user: AuthenticatedUser) -> Profile:
        row = await self._repo.get_or_create_profile(user)
        return Profile.model_validate(row)

    async def update_profile(self, user: AuthenticatedUser, patch: ProfilePatch) -> Profile:
        payload = patch.model_dump(exclude_unset=True)
        row = await self._repo.update_profile(user, payload)
        return Profile.model_validate(row)
