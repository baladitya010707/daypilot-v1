"""User-scoped Supabase PostgREST repository.

Every request forwards the caller's verified JWT (`Authorization: Bearer <token>`)
along with the publishable key (`apikey`), so PostgreSQL RLS policies and `auth.uid()`
are enforced on every read, write, and SECURITY INVOKER RPC call.
The service-role key is NEVER used in this module.
"""

from __future__ import annotations

import logging
from time import perf_counter
from app.core.timing import timing
from datetime import date, datetime
from typing import Any
from uuid import UUID

import httpx

from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ApiError, sanitize_error_message
from app.core.time_utils import format_utc_rfc3339

logger = logging.getLogger(__name__)


def _parse_content_range_total(header_value: str | None, fallback: int) -> int:
    if not header_value:
        return fallback
    # Format: "0-9/42" or "*/0"
    if "/" not in header_value:
        return fallback
    total_part = header_value.rsplit("/", 1)[-1].strip()
    try:
        return int(total_part)
    except ValueError:
        return fallback


def _escape_ilike(query: str) -> str:
    # Escape PostgREST pattern metacharacters and commas/parens used in `or=(...)`
    return (
        query.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
        .replace(",", " ")
        .replace("(", " ")
        .replace(")", " ")
    )


def _normalize_reminder_row(row: dict[str, Any]) -> dict[str, Any]:
    task_title = row.get("task_title")
    if task_title is None and isinstance(row.get("tasks"), dict):
        task_title = row["tasks"].get("title")
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "task_title": task_title or "",
        "remind_at": row["remind_at"],
        "channel": row["channel"],
        "status": row["status"],
        "attempt_count": row.get("attempt_count", 0),
        "sent_at": row.get("sent_at"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class SupabaseRestRepository:
    """Implements AppRepository using Supabase PostgREST under the caller's JWT."""

    def __init__(self, settings: Settings, timeout_seconds: float = 15.0,
                 client: httpx.AsyncClient | None = None) -> None:
        self._client = client
        self._settings = settings
        self._timeout = timeout_seconds

    def _require_configured(self) -> str:
        if not self._settings.supabase_configured:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Supabase database is not configured on the server.",
            )
        return f"{self._settings.supabase_url}/rest/v1"

    def _headers(
        self,
        user: AuthenticatedUser,
        *,
        prefer: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "apikey": self._settings.supabase_publishable_key,
            "Authorization": f"Bearer {user.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _map_pg_error(self, resp: httpx.Response) -> ApiError:
        code = ""
        message = ""
        try:
            body = resp.json()
            if isinstance(body, dict):
                code = str(body.get("code", ""))
                message = str(body.get("message", ""))
        except Exception:
            pass

        if resp.status_code == 401 or code in ("28000", "PGRST301", "PGRST302"):
            return ApiError(
                status_code=401,
                code="UNAUTHENTICATED",
                message="Your session is invalid or expired.",
            )
        if code == "DP404":
            return ApiError(
                status_code=404,
                code="NOT_FOUND",
                message=sanitize_error_message(message or "Resource not found."),
            )
        if code == "DP409" or resp.status_code == 409:
            return ApiError(
                status_code=409,
                code="CONFLICT",
                message=sanitize_error_message(message or "Request conflicts with current resource state."),
            )
        if code in ("22023", "22P02", "23514"):
            return ApiError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=sanitize_error_message(message or "Invalid request data."),
            )
        if code == "23505":
            return ApiError(
                status_code=409,
                code="CONFLICT",
                message="A conflicting record already exists.",
            )
        if code == "42501" or resp.status_code == 403:
            return ApiError(
                status_code=403,
                code="FORBIDDEN",
                message="You do not have permission to perform this action.",
            )

        logger.warning("PostgREST error status=%s code=%s", resp.status_code, code)
        if resp.status_code >= 500:
            return ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Database service is temporarily unavailable.",
            )
        return ApiError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=sanitize_error_message(message or "Request could not be processed."),
        )

    async def _request(
        self,
        method: str,
        path: str,
        user: AuthenticatedUser,
        *,
        params: dict[str, str] | list[tuple[str, str]] | None = None,
        json_body: Any = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        base_url = self._require_configured()
        url = f"{base_url}/{path.lstrip('/')}"
        metrics = timing.get()
        if metrics:
            metrics.calls += 1
            metrics.db_start = metrics.db_start or perf_counter()
        # The pool is shared, but authorization is always scoped to this request.
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            resp = await client.request(
                method, url, headers=self._headers(user, prefer=prefer),
                params=params, json=json_body,
            )
        except httpx.HTTPError as exc:
            logger.warning("Supabase HTTP request failed: %s", type(exc).__name__)
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Database service is temporarily unavailable.",
            ) from exc

        finally:
            if metrics:
                metrics.db_end = perf_counter()
            if self._client is None:
                await client.aclose()

        if resp.status_code >= 400:
            raise self._map_pg_error(resp)
        return resp

    # --- Profile ---

    async def get_or_create_profile(self, user: AuthenticatedUser) -> dict[str, Any]:
        resp = await self._request(
            "GET",
            "profiles",
            user,
            params={"id": f"eq.{user.user_id}", "select": "*"},
        )
        rows = resp.json()
        if rows:
            return rows[0]

        # Idempotent creation for users whose profile row does not yet exist.
        insert_resp = await self._request(
            "POST",
            "profiles",
            user,
            params={"on_conflict": "id"},
            json_body={"id": str(user.user_id)},
            prefer="resolution=ignore-duplicates,return=representation",
        )
        created = insert_resp.json()
        if created:
            return created[0]

        # Re-read in case a concurrent request inserted first.
        refetch = await self._request(
            "GET",
            "profiles",
            user,
            params={"id": f"eq.{user.user_id}", "select": "*"},
        )
        refetch_rows = refetch.json()
        if not refetch_rows:
            raise ApiError(
                status_code=503,
                code="DATABASE_UNAVAILABLE",
                message="Profile could not be initialized.",
            )
        return refetch_rows[0]

    async def update_profile(self, user: AuthenticatedUser, patch: dict[str, Any]) -> dict[str, Any]:
        await self.get_or_create_profile(user)
        if not patch:
            return await self.get_or_create_profile(user)
        resp = await self._request(
            "PATCH",
            "profiles",
            user,
            params={"id": f"eq.{user.user_id}", "select": "*"},
            json_body=patch,
            prefer="return=representation",
        )
        rows = resp.json()
        if not rows:
            raise ApiError(status_code=404, code="NOT_FOUND", message="Profile not found.")
        return rows[0]

    async def is_telegram_enabled(self, user: AuthenticatedUser) -> bool:
        resp = await self._request(
            "GET",
            "telegram_connections",
            user,
            params={"user_id": f"eq.{user.user_id}", "select": "enabled"},
        )
        rows = resp.json()
        return bool(rows and rows[0].get("enabled"))

    # --- Tasks ---

    async def create_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_data: dict[str, Any],
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "rpc/dp_create_task_with_reminders",
            user,
            json_body={"p_task": task_data, "p_reminders": reminders},
        )
        return resp.json()

    async def create_tasks_bulk(
        self,
        user: AuthenticatedUser,
        idempotency_key: str,
        request_hash: str,
        tasks_payload: list[dict[str, Any]],
    ) -> tuple[bool, list[dict[str, Any]]]:
        resp = await self._request(
            "POST",
            "rpc/dp_create_tasks_bulk",
            user,
            json_body={
                "p_idempotency_key": idempotency_key,
                "p_request_hash": request_hash,
                "p_tasks": tasks_payload,
            },
        )
        body = resp.json()
        return bool(body.get("replayed", False)), list(body.get("tasks", []))

    async def get_task(self, user: AuthenticatedUser, task_id: UUID) -> dict[str, Any] | None:
        resp = await self._request(
            "GET",
            "tasks",
            user,
            params={"id": f"eq.{task_id}", "select": "*"},
        )
        rows = resp.json()
        return rows[0] if rows else None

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
    ) -> tuple[list[dict[str, Any]], int]:
        params: list[tuple[str, str]] = [
            ("select", "*"),
            ("order", "scheduled_at.asc.nullslast,due_at.asc.nullslast,created_at.asc"),
            ("limit", str(limit)),
            ("offset", str(offset)),
        ]
        if exact_date is not None:
            params.append(("plan_date", f"eq.{exact_date.isoformat()}"))
        if start_date is not None:
            params.append(("plan_date", f"gte.{start_date.isoformat()}"))
        if end_date is not None:
            params.append(("plan_date", f"lte.{end_date.isoformat()}"))
        if overdue:
            params.append(("status", "eq.pending"))
            params.append(("due_at", f"lt.{format_utc_rfc3339(now)}"))
        elif status is not None:
            params.append(("status", f"eq.{status}"))
        if category is not None:
            params.append(("category", f"eq.{category}"))
        if q:
            pattern = f"*{_escape_ilike(q.strip())}*"
            params.append(("or", f"(title.ilike.{pattern},description.ilike.{pattern})"))

        resp = await self._request(
            "GET",
            "tasks",
            user,
            params=params,
            prefer="count=exact",
        )
        rows = resp.json()
        total = _parse_content_range_total(resp.headers.get("Content-Range"), len(rows))
        return rows, total

    async def update_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        patch_data: dict[str, Any],
        fields_present: list[str],
        replace_reminders: bool,
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "rpc/dp_update_task_with_reminders",
            user,
            json_body={
                "p_task_id": str(task_id),
                "p_patch": patch_data,
                "p_fields_present": fields_present,
                "p_replace_reminders": replace_reminders,
                "p_reminders": reminders,
            },
        )
        return resp.json()

    async def delete_task(self, user: AuthenticatedUser, task_id: UUID) -> bool:
        resp = await self._request(
            "DELETE",
            "tasks",
            user,
            params={"id": f"eq.{task_id}", "select": "id"},
            prefer="return=representation",
        )
        rows = resp.json()
        return len(rows) > 0

    async def count_tasks_for_date(self, user: AuthenticatedUser, target_date: date) -> tuple[int, int]:
        # Returns (total, completed) for plan_date
        total_resp = await self._request(
            "GET",
            "tasks",
            user,
            params={
                "plan_date": f"eq.{target_date.isoformat()}",
                "select": "id",
                "limit": "1",
            },
            prefer="count=exact",
        )
        total = _parse_content_range_total(total_resp.headers.get("Content-Range"), len(total_resp.json()))

        done_resp = await self._request(
            "GET",
            "tasks",
            user,
            params={
                "plan_date": f"eq.{target_date.isoformat()}",
                "status": "eq.completed",
                "select": "id",
                "limit": "1",
            },
            prefer="count=exact",
        )
        completed = _parse_content_range_total(done_resp.headers.get("Content-Range"), len(done_resp.json()))
        return total, completed

    # --- Reminders ---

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
    ) -> tuple[list[dict[str, Any]], int]:
        params: list[tuple[str, str]] = [
            ("select", "*,tasks(title)"),
            ("order", "remind_at.asc,created_at.asc"),
            ("limit", str(limit)),
            ("offset", str(offset)),
        ]
        if status is not None:
            params.append(("status", f"eq.{status}"))
        if task_id is not None:
            params.append(("task_id", f"eq.{task_id}"))
        if start_utc is not None:
            params.append(("remind_at", f"gte.{format_utc_rfc3339(start_utc)}"))
        if end_utc_exclusive is not None:
            params.append(("remind_at", f"lt.{format_utc_rfc3339(end_utc_exclusive)}"))

        resp = await self._request(
            "GET",
            "reminders",
            user,
            params=params,
            prefer="count=exact",
        )
        rows = [_normalize_reminder_row(r) for r in resp.json()]
        total = _parse_content_range_total(resp.headers.get("Content-Range"), len(rows))
        return rows, total

    async def get_upcoming_reminders(
        self,
        user: AuthenticatedUser,
        *,
        now: datetime,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        resp = await self._request(
            "GET",
            "reminders",
            user,
            params=[
                ("select", "*,tasks(title)"),
                ("status", "eq.pending"),
                ("remind_at", f"gt.{format_utc_rfc3339(now)}"),
                ("order", "remind_at.asc,created_at.asc"),
                ("limit", str(limit)),
            ],
        )
        return [_normalize_reminder_row(r) for r in resp.json()]

    async def create_reminder(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        remind_at: datetime,
        channel: str,
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "reminders",
            user,
            params={"select": "*,tasks(title)"},
            json_body={
                "user_id": str(user.user_id),
                "task_id": str(task_id),
                "remind_at": format_utc_rfc3339(remind_at),
                "channel": channel,
                "status": "pending",
            },
            prefer="return=representation",
        )
        rows = resp.json()
        if not rows:
            raise ApiError(status_code=503, code="DATABASE_UNAVAILABLE", message="Reminder could not be created.")
        return _normalize_reminder_row(rows[0])

    async def get_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> dict[str, Any] | None:
        resp = await self._request(
            "GET",
            "reminders",
            user,
            params={"id": f"eq.{reminder_id}", "select": "*,tasks(title)"},
        )
        rows = resp.json()
        return _normalize_reminder_row(rows[0]) if rows else None

    async def update_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        patch_data: dict[str, Any],
    ) -> dict[str, Any]:
        resp = await self._request(
            "PATCH",
            "reminders",
            user,
            params={
                "id": f"eq.{reminder_id}",
                "status": "eq.pending",
                "select": "*,tasks(title)",
            },
            json_body=patch_data,
            prefer="return=representation",
        )
        rows = resp.json()
        if not rows:
            raise ApiError(
                status_code=409,
                code="CONFLICT",
                message="Only pending reminders can be updated.",
            )
        return _normalize_reminder_row(rows[0])

    async def cancel_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> str:
        existing = await self.get_reminder(user, reminder_id)
        if not existing:
            return "not_found"
        if existing["status"] == "cancelled":
            return "already_cancelled"
        if existing["status"] != "pending":
            return "conflict"

        resp = await self._request(
            "PATCH",
            "reminders",
            user,
            params={
                "id": f"eq.{reminder_id}",
                "status": "eq.pending",
                "select": "id,status",
            },
            json_body={"status": "cancelled", "claim_token": None, "lease_expires_at": None},
            prefer="return=representation",
        )
        return "cancelled" if resp.json() else "conflict"

    async def snooze_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        remind_at: datetime,
    ) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "rpc/dp_snooze_reminder",
            user,
            json_body={
                "p_reminder_id": str(reminder_id),
                "p_remind_at": format_utc_rfc3339(remind_at),
            },
        )
        return resp.json()

    # --- Notifications ---

    async def list_notifications(
        self,
        user: AuthenticatedUser,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        params: list[tuple[str, str]] = [
            ("select", "*"),
            ("order", "created_at.desc"),
            ("limit", str(limit)),
            ("offset", str(offset)),
        ]
        if unread_only:
            params.append(("read_at", "is.null"))

        resp = await self._request(
            "GET",
            "notifications",
            user,
            params=params,
            prefer="count=exact",
        )
        rows = resp.json()
        total = _parse_content_range_total(resp.headers.get("Content-Range"), len(rows))
        return rows, total

    async def count_unread_notifications(self, user: AuthenticatedUser) -> int:
        resp = await self._request(
            "GET",
            "notifications",
            user,
            params={"read_at": "is.null", "select": "id", "limit": "1"},
            prefer="count=exact",
        )
        return _parse_content_range_total(resp.headers.get("Content-Range"), len(resp.json()))

    async def mark_notification_read(
        self,
        user: AuthenticatedUser,
        notification_id: UUID,
        read_at: datetime,
    ) -> dict[str, Any] | None:
        resp = await self._request(
            "GET",
            "notifications",
            user,
            params={"id": f"eq.{notification_id}", "select": "*"},
        )
        rows = resp.json()
        if not rows:
            return None
        current = rows[0]
        if current.get("read_at") is not None:
            return current

        update_resp = await self._request(
            "PATCH",
            "notifications",
            user,
            params={"id": f"eq.{notification_id}", "select": "*"},
            json_body={"read_at": format_utc_rfc3339(read_at)},
            prefer="return=representation",
        )
        updated = update_resp.json()
        return updated[0] if updated else current
