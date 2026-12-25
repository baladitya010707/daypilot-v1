"""Worker-only Supabase repository using restricted service-role RPCs.

This module MUST ONLY be imported/used by the separate reminder worker process.
It never exposes or logs the service-role key or raw Telegram chat IDs.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from app.core.config import Settings
from app.core.time_utils import format_utc_rfc3339, parse_rfc3339
from app.repositories.base import ClaimedReminder

logger = logging.getLogger(__name__)


class WorkerRepositoryError(RuntimeError):
    """Sanitized runtime error raised during worker RPC calls."""


class SupabaseWorkerRepository:
    """Calls SECURITY DEFINER worker_* RPCs via PostgREST using service_role credentials."""

    def __init__(self, settings: Settings, timeout_seconds: float = 15.0) -> None:
        if not settings.worker_configured:
            raise WorkerRepositoryError(
                "Worker requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to be configured."
            )
        self._base_url = f"{settings.supabase_url}/rest/v1"
        self._service_role_key = settings.supabase_service_role_key
        self._timeout = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self._service_role_key,
            "Authorization": f"Bearer {self._service_role_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _rpc(self, name: str, payload: dict[str, Any]) -> Any:
        url = f"{self._base_url}/rpc/{name}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise WorkerRepositoryError(f"Worker RPC {name} network error: {type(exc).__name__}") from exc

        if resp.status_code >= 400:
            logger.warning("Worker RPC %s failed with status=%s", name, resp.status_code)
            raise WorkerRepositoryError(f"Worker RPC {name} failed (HTTP {resp.status_code}).")
        return resp.json()

    async def claim_due_reminders(
        self,
        *,
        batch_size: int,
        lease_seconds: int,
        now: datetime,
    ) -> list[ClaimedReminder]:
        rows = await self._rpc(
            "worker_claim_due_reminders",
            {
                "p_batch_size": batch_size,
                "p_lease_seconds": lease_seconds,
                "p_now": format_utc_rfc3339(now),
            },
        )
        claimed: list[ClaimedReminder] = []
        if not isinstance(rows, list):
            return claimed
        for row in rows:
            claimed.append(
                ClaimedReminder(
                    id=UUID(str(row["id"])),
                    user_id=UUID(str(row["user_id"])),
                    task_id=UUID(str(row["task_id"])),
                    task_title=row.get("task_title"),
                    task_status=row.get("task_status"),
                    remind_at=parse_rfc3339(row["remind_at"]),
                    channel=str(row["channel"]),
                    attempt_count=int(row["attempt_count"]),
                    claim_token=UUID(str(row["claim_token"])),
                    lease_expires_at=(
                        parse_rfc3339(row["lease_expires_at"])
                        if row.get("lease_expires_at")
                        else None
                    ),
                )
            )
        return claimed

    async def complete_in_app_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        now: datetime,
    ) -> str:
        result = await self._rpc(
            "worker_complete_in_app_reminder",
            {
                "p_reminder_id": str(reminder_id),
                "p_claim_token": str(claim_token),
                "p_now": format_utc_rfc3339(now),
            },
        )
        return str(result)

    async def complete_external_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        now: datetime,
    ) -> str:
        result = await self._rpc(
            "worker_complete_external_reminder",
            {
                "p_reminder_id": str(reminder_id),
                "p_claim_token": str(claim_token),
                "p_now": format_utc_rfc3339(now),
            },
        )
        return str(result)

    async def cancel_claimed_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        reason: str | None,
        now: datetime,
    ) -> str:
        result = await self._rpc(
            "worker_cancel_claimed_reminder",
            {
                "p_reminder_id": str(reminder_id),
                "p_claim_token": str(claim_token),
                "p_reason": reason,
                "p_now": format_utc_rfc3339(now),
            },
        )
        return str(result)

    async def mark_reminder_retry_or_failed(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        max_attempts: int,
        backoff_seconds: int,
        error: str,
        now: datetime,
    ) -> str:
        result = await self._rpc(
            "worker_mark_reminder_retry_or_failed",
            {
                "p_reminder_id": str(reminder_id),
                "p_claim_token": str(claim_token),
                "p_max_attempts": max_attempts,
                "p_backoff_seconds": backoff_seconds,
                "p_error": error,
                "p_now": format_utc_rfc3339(now),
            },
        )
        return str(result)

    async def get_telegram_chat_id(self, *, user_id: UUID) -> str | None:
        result = await self._rpc(
            "worker_get_telegram_chat_id",
            {"p_user_id": str(user_id)},
        )
        if result is None or result == "":
            return None
        return str(result)
