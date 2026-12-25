"""Reminder CRUD, cancellation, and snooze endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import get_reminder_service
from app.core.auth import AuthenticatedUser, get_current_user
from app.schemas.models import (
    DataEnvelope,
    ListEnvelope,
    PaginationMeta,
    Reminder,
    ReminderCreate,
    ReminderPatch,
    ReminderSnoozeRequest,
    ReminderStatus,
)
from app.services.reminder_service import ReminderService

router = APIRouter(prefix="/reminders", tags=["reminders"])


@router.get("", response_model=ListEnvelope[Reminder])
async def list_reminders(
    reminder_status: ReminderStatus | None = Query(default=None, alias="status"),
    task_id: UUID | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    service: ReminderService = Depends(get_reminder_service),
) -> ListEnvelope[Reminder]:
    reminders, total = await service.list_reminders(
        user,
        status=reminder_status,
        task_id=task_id,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )
    return ListEnvelope(data=reminders, meta=PaginationMeta(limit=limit, offset=offset, total=total))


@router.post("", response_model=DataEnvelope[Reminder], status_code=status.HTTP_201_CREATED)
async def create_reminder(
    payload: ReminderCreate,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ReminderService = Depends(get_reminder_service),
) -> DataEnvelope[Reminder]:
    reminder = await service.create_reminder(user, payload)
    return DataEnvelope(data=reminder)


@router.patch("/{reminder_id}", response_model=DataEnvelope[Reminder])
async def update_reminder(
    reminder_id: UUID,
    payload: ReminderPatch,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ReminderService = Depends(get_reminder_service),
) -> DataEnvelope[Reminder]:
    reminder = await service.update_reminder(user, reminder_id, payload)
    return DataEnvelope(data=reminder)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_reminder(
    reminder_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ReminderService = Depends(get_reminder_service),
) -> Response:
    await service.cancel_reminder(user, reminder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{reminder_id}/snooze",
    response_model=DataEnvelope[Reminder],
    status_code=status.HTTP_201_CREATED,
)
async def snooze_reminder(
    reminder_id: UUID,
    payload: ReminderSnoozeRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: ReminderService = Depends(get_reminder_service),
) -> DataEnvelope[Reminder]:
    reminder = await service.snooze_reminder(user, reminder_id, payload)
    return DataEnvelope(data=reminder)
