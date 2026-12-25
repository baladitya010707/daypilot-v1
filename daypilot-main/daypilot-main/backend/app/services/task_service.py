"""Business logic for task CRUD, bulk idempotent save, and reminder invariants."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.time_utils import format_utc_rfc3339, utc_now
from app.repositories.base import AppRepository
from app.schemas.models import ReminderInput, Task, TaskBulkCreateRequest, TaskCreate, TaskPatch


def _serialize_reminders_for_db(reminders: list[ReminderInput]) -> list[dict[str, Any]]:
    return [
        {
            "remind_at": format_utc_rfc3339(rem.remind_at),
            "channel": rem.channel,
        }
        for rem in reminders
    ]


def _serialize_task_create_for_db(task: TaskCreate) -> dict[str, Any]:
    return {
        "title": task.title,
        "description": task.description,
        "plan_date": task.plan_date.isoformat(),
        "category": task.category,
        "priority": task.priority,
        "scheduled_at": format_utc_rfc3339(task.scheduled_at) if task.scheduled_at is not None else None,
        "due_at": format_utc_rfc3339(task.due_at) if task.due_at is not None else None,
        "estimated_duration_minutes": task.estimated_duration_minutes,
    }


def _canonical_bulk_hash(tasks: list[TaskCreate]) -> str:
    canonical_items = []
    for item in tasks:
        entry = _serialize_task_create_for_db(item)
        entry["reminders"] = _serialize_reminders_for_db(item.reminders or [])
        canonical_items.append(entry)
    serialized = json.dumps(
        {"tasks": canonical_items},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class TaskService:
    def __init__(self, repo: AppRepository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings

    async def _validate_reminders(
        self,
        user: AuthenticatedUser,
        reminders: list[ReminderInput],
        *,
        now: datetime,
        field_prefix: str = "reminders",
    ) -> None:
        if not reminders:
            return
        details: list[dict[str, str]] = []
        needs_telegram = False
        for idx, rem in enumerate(reminders):
            if rem.remind_at <= now:
                details.append(
                    {
                        "field": f"{field_prefix}[{idx}].remind_at",
                        "message": "Must be in the future.",
                    }
                )
            if rem.channel == "telegram":
                needs_telegram = True

        if needs_telegram:
            tg_ok = self._settings.telegram_configured and await self._repo.is_telegram_enabled(user)
            if not tg_ok:
                details.append(
                    {
                        "field": f"{field_prefix}.channel",
                        "message": "Telegram notifications are not configured or linked for your account.",
                    }
                )

        if details:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=details[0]["message"],
                details=details,
            )

    async def create_task(
        self,
        user: AuthenticatedUser,
        payload: TaskCreate,
        *,
        now: datetime | None = None,
    ) -> Task:
        current = now or utc_now()
        reminders = payload.reminders or []
        await self._validate_reminders(user, reminders, now=current)

        row = await self._repo.create_task_with_reminders(
            user,
            _serialize_task_create_for_db(payload),
            _serialize_reminders_for_db(reminders),
        )
        return Task.model_validate(row)

    async def create_tasks_bulk(
        self,
        user: AuthenticatedUser,
        idempotency_key: str | None,
        payload: TaskBulkCreateRequest,
        *,
        now: datetime | None = None,
    ) -> list[Task]:
        cleaned_key = (idempotency_key or "").strip()
        if not cleaned_key or len(cleaned_key) > 128:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="A valid Idempotency-Key header (1-128 characters) is required.",
                details=[{"field": "Idempotency-Key", "message": "Header is required."}],
            )

        current = now or utc_now()
        # Validate every item before calling DB so an invalid batch never partially commits.
        all_details: list[dict[str, str]] = []
        needs_telegram = False
        for t_idx, item in enumerate(payload.tasks):
            for r_idx, rem in enumerate(item.reminders or []):
                if rem.remind_at <= current:
                    all_details.append(
                        {
                            "field": f"tasks[{t_idx}].reminders[{r_idx}].remind_at",
                            "message": "Must be in the future.",
                        }
                    )
                if rem.channel == "telegram":
                    needs_telegram = True

        if needs_telegram:
            tg_ok = self._settings.telegram_configured and await self._repo.is_telegram_enabled(user)
            if not tg_ok:
                all_details.append(
                    {
                        "field": "tasks.reminders.channel",
                        "message": "Telegram notifications are not configured or linked for your account.",
                    }
                )

        if all_details:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=all_details[0]["message"],
                details=all_details,
            )

        request_hash = _canonical_bulk_hash(payload.tasks)
        db_tasks: list[dict[str, Any]] = []
        for item in payload.tasks:
            entry = _serialize_task_create_for_db(item)
            entry["reminders"] = _serialize_reminders_for_db(item.reminders or [])
            db_tasks.append(entry)

        _replayed, rows = await self._repo.create_tasks_bulk(
            user,
            cleaned_key,
            request_hash,
            db_tasks,
        )
        return [Task.model_validate(row) for row in rows]

    async def get_task(self, user: AuthenticatedUser, task_id: UUID) -> Task:
        row = await self._repo.get_task(user, task_id)
        if not row:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Task not found.")
        return Task.model_validate(row)

    async def list_tasks(
        self,
        user: AuthenticatedUser,
        *,
        exact_date: date | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        status: str | None = None,
        category: str | None = None,
        q: str | None = None,
        overdue: bool = False,
        limit: int = 50,
        offset: int = 0,
        now: datetime | None = None,
    ) -> tuple[list[Task], int]:
        if exact_date is not None and (start_date is not None or end_date is not None):
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Use either 'date' or 'start_date' and 'end_date', not both.",
                details=[{"field": "date", "message": "Mutually exclusive with start_date/end_date."}],
            )
        if (start_date is None) != (end_date is None):
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Both 'start_date' and 'end_date' must be provided together.",
                details=[{"field": "start_date", "message": "Provide both start_date and end_date."}],
            )
        if start_date is not None and end_date is not None and start_date > end_date:
            raise ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="start_date must be on or before end_date.",
                details=[{"field": "start_date", "message": "Must be <= end_date."}],
            )

        rows, total = await self._repo.list_tasks(
            user,
            exact_date=exact_date,
            start_date=start_date,
            end_date=end_date,
            status=status,
            category=category,
            q=q,
            overdue=overdue,
            now=now or utc_now(),
            limit=limit,
            offset=offset,
        )
        return [Task.model_validate(row) for row in rows], total

    async def update_task(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        patch: TaskPatch,
        *,
        now: datetime | None = None,
    ) -> Task:
        current = now or utc_now()
        fields_present = [f for f in patch.model_fields_set if f != "reminders"]
        replace_reminders = "reminders" in patch.model_fields_set
        reminders = patch.reminders or []

        if replace_reminders and reminders:
            if patch.status == "completed":
                raise ApiError(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message="Cannot add pending reminders to a completed task.",
                    details=[{"field": "reminders", "message": "Not allowed when completing a task."}],
                )
            await self._validate_reminders(user, reminders, now=current)

        patch_data: dict[str, Any] = {}
        for field_name in fields_present:
            val = getattr(patch, field_name)
            if isinstance(val, datetime):
                patch_data[field_name] = format_utc_rfc3339(val)
            elif isinstance(val, date):
                patch_data[field_name] = val.isoformat()
            else:
                patch_data[field_name] = val

        row = await self._repo.update_task_with_reminders(
            user,
            task_id,
            patch_data,
            fields_present,
            replace_reminders,
            _serialize_reminders_for_db(reminders),
        )
        return Task.model_validate(row)

    async def delete_task(self, user: AuthenticatedUser, task_id: UUID) -> None:
        deleted = await self._repo.delete_task(user, task_id)
        if not deleted:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Task not found.")
