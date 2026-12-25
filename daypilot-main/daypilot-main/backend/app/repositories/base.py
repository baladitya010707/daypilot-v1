"""Repository protocol interfaces for user-scoped data access and worker operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from app.core.auth import AuthenticatedUser


@dataclass(frozen=True)
class ClaimedReminder:
    id: UUID
    user_id: UUID
    task_id: UUID
    task_title: str | None
    task_status: str | None
    remind_at: datetime
    channel: str
    attempt_count: int
    claim_token: UUID
    lease_expires_at: datetime | None


class AppRepository(Protocol):
    """User-scoped repository operations. Implementations MUST enforce RLS / user ownership."""

    async def get_or_create_profile(self, user: AuthenticatedUser) -> dict[str, Any]: ...

    async def update_profile(self, user: AuthenticatedUser, patch: dict[str, Any]) -> dict[str, Any]: ...

    async def is_telegram_enabled(self, user: AuthenticatedUser) -> bool: ...

    async def create_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_data: dict[str, Any],
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]: ...

    async def create_tasks_bulk(
        self,
        user: AuthenticatedUser,
        idempotency_key: str,
        request_hash: str,
        tasks_payload: list[dict[str, Any]],
    ) -> tuple[bool, list[dict[str, Any]]]: ...

    async def get_task(self, user: AuthenticatedUser, task_id: UUID) -> dict[str, Any] | None: ...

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
        now: datetime,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]: ...

    async def update_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        patch_data: dict[str, Any],
        fields_present: list[str],
        replace_reminders: bool,
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]: ...

    async def delete_task(self, user: AuthenticatedUser, task_id: UUID) -> bool: ...

    async def count_tasks_for_date(self, user: AuthenticatedUser, target_date: date) -> tuple[int, int]: ...

    async def list_reminders(
        self,
        user: AuthenticatedUser,
        *,
        status: str | None = None,
        task_id: UUID | None = None,
        start_utc: datetime | None = None,
        end_utc_exclusive: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]: ...

    async def get_upcoming_reminders(
        self,
        user: AuthenticatedUser,
        *,
        now: datetime,
        limit: int = 10,
    ) -> list[dict[str, Any]]: ...

    async def create_reminder(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        remind_at: datetime,
        channel: str,
    ) -> dict[str, Any]: ...

    async def get_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> dict[str, Any] | None: ...

    async def update_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        patch_data: dict[str, Any],
    ) -> dict[str, Any]: ...

    async def cancel_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> str: ...

    async def snooze_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        remind_at: datetime,
    ) -> dict[str, Any]: ...

    async def list_notifications(
        self,
        user: AuthenticatedUser,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]: ...

    async def count_unread_notifications(self, user: AuthenticatedUser) -> int: ...

    async def mark_notification_read(
        self,
        user: AuthenticatedUser,
        notification_id: UUID,
        read_at: datetime,
    ) -> dict[str, Any] | None: ...


class WorkerRepository(Protocol):
    """Privileged background-worker repository using service-role restricted RPCs."""

    async def claim_due_reminders(
        self,
        *,
        batch_size: int,
        lease_seconds: int,
        now: datetime,
    ) -> list[ClaimedReminder]: ...

    async def complete_in_app_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        now: datetime,
    ) -> str: ...

    async def complete_external_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        now: datetime,
    ) -> str: ...

    async def cancel_claimed_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        reason: str | None,
        now: datetime,
    ) -> str: ...

    async def mark_reminder_retry_or_failed(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        max_attempts: int,
        backoff_seconds: int,
        error: str,
        now: datetime,
    ) -> str: ...

    async def get_telegram_chat_id(self, *, user_id: UUID) -> str | None: ...
