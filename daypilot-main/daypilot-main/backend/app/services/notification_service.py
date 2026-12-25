"""Business logic for notification inbox."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from app.core.auth import AuthenticatedUser
from app.core.errors import ApiError
from app.core.time_utils import utc_now
from app.repositories.base import AppRepository
from app.schemas.models import Notification


class NotificationService:
    def __init__(self, repo: AppRepository) -> None:
        self._repo = repo

    async def list_notifications(
        self,
        user: AuthenticatedUser,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Notification], int]:
        rows, total = await self._repo.list_notifications(
            user,
            unread_only=unread_only,
            limit=limit,
            offset=offset,
        )
        return [Notification.model_validate(row) for row in rows], total

    async def mark_read(
        self,
        user: AuthenticatedUser,
        notification_id: UUID,
        *,
        now: datetime | None = None,
    ) -> Notification:
        row = await self._repo.mark_notification_read(user, notification_id, now or utc_now())
        if not row:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Notification not found.")
        return Notification.model_validate(row)
