"""Notification inbox endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_notification_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import DataEnvelope, ListEnvelope, Notification, NotificationPatch, PaginationMeta
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=ListEnvelope[Notification])
async def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> ListEnvelope[Notification]:
    items, total = await service.list_notifications(
        user,
        unread_only=unread_only,
        limit=limit,
        offset=offset,
    )
    return ListEnvelope(data=items, meta=PaginationMeta(limit=limit, offset=offset, total=total))


@router.patch("/{notification_id}", response_model=DataEnvelope[Notification])
async def mark_notification_read(
    notification_id: UUID,
    _payload: NotificationPatch,
    user: AuthenticatedUser = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> DataEnvelope[Notification]:
    item = await service.mark_read(user, notification_id)
    return DataEnvelope(data=item)
