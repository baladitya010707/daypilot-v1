"""Business logic for reminder CRUD, snooze, and cancellation."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.time_utils import format_utc_rfc3339, local_day_bounds_utc, utc_now
from app.repositories.base import AppRepository
from app.schemas.models import Reminder, ReminderCreate, ReminderPatch, ReminderSnoozeRequest


class ReminderService:
    def __init__(self, repo: AppRepository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings

    async def _validate_channel(self, user: AuthenticatedUser, channel: str) -> None:
        if channel == "telegram":
            tg_ok = self._settings.telegram_configured and await self._repo.is_telegram_enabled(user)
            if not tg_ok:
                raise ApiError(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message="Telegram notifications are not configured or linked for your account.",
                    details=[
                        {
                            "field": "channel",
                            "message": "Telegram is unavailable until configured and linked in settings.",
                        }
                    ],
                )

    def _validate_future(self, remind_at: datetime, now: datetime) -> None:
        if remind_at <= now:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Please select a valid reminder time.",
                details=[{"field": "remind_at", "message": "Must be in the future."}],
            )

    async def list_reminders(
        self,
        user: AuthenticatedUser,
        *,
        status: str | None = None,
        task_id: UUID | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Reminder], int]:
        if start_date is not None and end_date is not None and start_date > end_date:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="start_date must be on or before end_date.",
                details=[{"field": "start_date", "message": "Must be <= end_date."}],
            )

        start_utc: datetime | None = None
        end_utc_exclusive: datetime | None = None
        if start_date is not None or end_date is not None:
            profile = await self._repo.get_or_create_profile(user)
            tz_name = str(profile.get("timezone") or "UTC")
            if start_date is not None:
                start_utc, _ = local_day_bounds_utc(start_date, start_date, tz_name)
            if end_date is not None:
                _, end_utc_exclusive = local_day_bounds_utc(end_date, end_date, tz_name)

        rows, total = await self._repo.list_reminders(
            user,
            status=status,
            task_id=task_id,
            start_utc=start_utc,
            end_utc_exclusive=end_utc_exclusive,
            limit=limit,
            offset=offset,
        )
        return [Reminder.model_validate(r) for r in rows], total

    async def create_reminder(
        self,
        user: AuthenticatedUser,
        payload: ReminderCreate,
        *,
        now: datetime | None = None,
    ) -> Reminder:
        current = now or utc_now()
        self._validate_future(payload.remind_at, current)
        await self._validate_channel(user, payload.channel)

        task = await self._repo.get_task(user, payload.task_id)
        if not task:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Task not found.")
        if task.get("status") != "pending":
            raise ApiError(
                status_code=409,
                code="CONFLICT",
                message="Cannot create a reminder for a completed task.",
            )

        row = await self._repo.create_reminder(
            user,
            payload.task_id,
            payload.remind_at,
            payload.channel,
        )
        return Reminder.model_validate(row)

    async def update_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        patch: ReminderPatch,
        *,
        now: datetime | None = None,
    ) -> Reminder:
        existing = await self._repo.get_reminder(user, reminder_id)
        if not existing:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Reminder not found.")
        if existing["status"] != "pending":
            raise ApiError(
                status_code=409,
                code="CONFLICT",
                message="Only pending reminders can be updated.",
            )

        current = now or utc_now()
        patch_data: dict[str, object] = {}
        if "remind_at" in patch.model_fields_set and patch.remind_at is not None:
            self._validate_future(patch.remind_at, current)
            patch_data["remind_at"] = format_utc_rfc3339(patch.remind_at)
        if "channel" in patch.model_fields_set and patch.channel is not None:
            await self._validate_channel(user, patch.channel)
            patch_data["channel"] = patch.channel
        if "status" in patch.model_fields_set and patch.status == "cancelled":
            patch_data["status"] = "cancelled"
            patch_data["claim_token"] = None
            patch_data["lease_expires_at"] = None

        row = await self._repo.update_reminder(user, reminder_id, patch_data)
        return Reminder.model_validate(row)

    async def cancel_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> None:
        outcome = await self._repo.cancel_reminder(user, reminder_id)
        if outcome == "not_found":
            raise ApiError(status_code=404, code="NOT_FOUND", message="Reminder not found.")
        if outcome == "conflict":
            raise ApiError(
                status_code=409,
                code="CONFLICT",
                message="Reminder cannot be cancelled in its current state.",
            )
        # 'cancelled' or 'already_cancelled' -> idempotent 204

    async def snooze_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        payload: ReminderSnoozeRequest,
        *,
        now: datetime | None = None,
    ) -> Reminder:
        current = now or utc_now()
        self._validate_future(payload.remind_at, current)
        row = await self._repo.snooze_reminder(user, reminder_id, payload.remind_at)
        return Reminder.model_validate(row)
