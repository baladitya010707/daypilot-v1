"""Business logic for Today dashboard aggregation."""

from __future__ import annotations

import asyncio
from datetime import date, datetime

from app.core.auth import AuthenticatedUser
from app.core.time_utils import today_in_timezone, utc_now
from app.repositories.base import AppRepository
from app.schemas.models import Dashboard, Reminder, Task


class DashboardService:
    def __init__(self, repo: AppRepository) -> None:
        self._repo = repo

    async def get_dashboard(
        self,
        user: AuthenticatedUser,
        *,
        target_date: date | None = None,
        now: datetime | None = None,
    ) -> Dashboard:
        current = now or utc_now()
        selected_date = target_date
        if selected_date is None:
            profile = await self._repo.get_or_create_profile(user)
            selected_date = today_in_timezone(str(profile.get("timezone") or "UTC"), current)

        (day_rows, total_tasks), (overdue_rows, overdue_count), upcoming_rows, unread_count = await asyncio.gather(
            self._repo.list_tasks(user, exact_date=selected_date, now=current, limit=100, offset=0),
            self._repo.list_tasks(user, overdue=True, now=current, limit=10, offset=0),
            self._repo.get_upcoming_reminders(user, now=current, limit=10),
            self._repo.count_unread_notifications(user),
        )
        if total_tasks > len(day_rows):
            total_tasks, completed_tasks = await self._repo.count_tasks_for_date(user, selected_date)
        else:
            completed_tasks = sum(row["status"] == "completed" for row in day_rows)
        pending_tasks = max(0, total_tasks - completed_tasks)

        return Dashboard(
            date=selected_date,
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            pending_tasks=pending_tasks,
            overdue_count=overdue_count,
            unread_notifications=unread_count,
            tasks=[Task.model_validate(r) for r in day_rows],
            overdue_tasks=[Task.model_validate(r) for r in overdue_rows],
            upcoming_reminders=[Reminder.model_validate(r) for r in upcoming_rows],
        )
