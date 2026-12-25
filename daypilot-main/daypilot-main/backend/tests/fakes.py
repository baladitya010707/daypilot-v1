"""Isolated in-memory repositories for backend unit/API tests.

Mirrors the PostgreSQL schema, RLS ownership checks, composite FK semantics,
atomic bulk save + idempotency, reminder cancellation/snooze invariants,
and atomic worker claim/lease/deduplication rules.
ONLY used in pytest — never imported by production code.
"""

from __future__ import annotations

import copy
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from app.core.auth import AuthenticatedUser
from app.core.errors import ApiError
from app.core.time_utils import format_utc_rfc3339, parse_rfc3339, utc_now
from app.repositories.base import ClaimedReminder


class FakeDatabaseState:
    """Shared backing store so API tests and worker tests can inspect the same durable state."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.profiles: dict[UUID, dict[str, Any]] = {}
        self.tasks: dict[UUID, dict[str, Any]] = {}
        self.reminders: dict[UUID, dict[str, Any]] = {}
        self.notifications: dict[UUID, dict[str, Any]] = {}
        self.idempotency: dict[tuple[UUID, str], tuple[str, list[dict[str, Any]]]] = {}
        self.telegram_connections: dict[UUID, dict[str, Any]] = {}

    def ensure_profile(self, user_id: UUID, now: datetime | None = None) -> dict[str, Any]:
        with self.lock:
            if user_id not in self.profiles:
                ts = format_utc_rfc3339(now or utc_now())
                self.profiles[user_id] = {
                    "id": str(user_id),
                    "display_name": None,
                    "timezone": "UTC",
                    "voice_language": "en-IN",
                    "default_reminder_minutes": 15,
                    "in_app_enabled": True,
                    "browser_notifications_enabled": False,
                    "created_at": ts,
                    "updated_at": ts,
                }
            return copy.deepcopy(self.profiles[user_id])


class FakeAppRepository:
    def __init__(self, state: FakeDatabaseState, clock=utc_now) -> None:
        self.state = state
        self._clock = clock

    def _public_task(self, row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in copy.deepcopy(row).items() if k != "user_id"}

    def _public_reminder(self, row: dict[str, Any]) -> dict[str, Any]:
        task = self.state.tasks.get(UUID(row["task_id"]))
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "task_title": task["title"] if task else "",
            "remind_at": row["remind_at"],
            "channel": row["channel"],
            "status": row["status"],
            "attempt_count": row["attempt_count"],
            "sent_at": row["sent_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _public_notification(self, row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in copy.deepcopy(row).items() if k != "user_id"}

    async def get_or_create_profile(self, user: AuthenticatedUser) -> dict[str, Any]:
        return self.state.ensure_profile(user.user_id, self._clock())

    async def update_profile(self, user: AuthenticatedUser, patch: dict[str, Any]) -> dict[str, Any]:
        with self.state.lock:
            prof = self.state.ensure_profile(user.user_id, self._clock())
            prof.update(patch)
            prof["updated_at"] = format_utc_rfc3339(self._clock())
            self.state.profiles[user.user_id] = prof
            return copy.deepcopy(prof)

    async def is_telegram_enabled(self, user: AuthenticatedUser) -> bool:
        with self.state.lock:
            conn = self.state.telegram_connections.get(user.user_id)
            return bool(conn and conn.get("enabled"))

    def _insert_task_unlocked(
        self,
        user_id: UUID,
        task_data: dict[str, Any],
        reminders: list[dict[str, Any]],
        now: datetime,
    ) -> dict[str, Any]:
        self.state.ensure_profile(user_id, now)
        task_id = uuid4()
        ts = format_utc_rfc3339(now)
        row = {
            "id": str(task_id),
            "user_id": str(user_id),
            "title": task_data["title"].strip(),
            "description": task_data.get("description"),
            "plan_date": task_data["plan_date"],
            "category": task_data.get("category"),
            "priority": task_data.get("priority"),
            "scheduled_at": task_data.get("scheduled_at"),
            "due_at": task_data.get("due_at"),
            "estimated_duration_minutes": task_data.get("estimated_duration_minutes"),
            "status": "pending",
            "completed_at": None,
            "created_at": ts,
            "updated_at": ts,
        }
        self.state.tasks[task_id] = row

        for rem in reminders:
            rem_dt = parse_rfc3339(rem["remind_at"])
            if rem_dt <= now:
                raise ApiError(status_code=422, code="VALIDATION_ERROR", message="Must be in the future.")
            rem_id = uuid4()
            self.state.reminders[rem_id] = {
                "id": str(rem_id),
                "user_id": str(user_id),
                "task_id": str(task_id),
                "remind_at": format_utc_rfc3339(rem_dt),
                "channel": rem["channel"],
                "status": "pending",
                "attempt_count": 0,
                "claim_token": None,
                "claimed_at": None,
                "lease_expires_at": None,
                "next_attempt_at": None,
                "sent_at": None,
                "last_error": None,
                "created_at": ts,
                "updated_at": ts,
            }
        return self._public_task(row)

    async def create_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_data: dict[str, Any],
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self.state.lock:
            snapshot_tasks = copy.deepcopy(self.state.tasks)
            snapshot_rems = copy.deepcopy(self.state.reminders)
            try:
                return self._insert_task_unlocked(user.user_id, task_data, reminders, self._clock())
            except Exception:
                self.state.tasks = snapshot_tasks
                self.state.reminders = snapshot_rems
                raise

    async def create_tasks_bulk(
        self,
        user: AuthenticatedUser,
        idempotency_key: str,
        request_hash: str,
        tasks_payload: list[dict[str, Any]],
    ) -> tuple[bool, list[dict[str, Any]]]:
        with self.state.lock:
            key = (user.user_id, idempotency_key)
            if key in self.state.idempotency:
                saved_hash, saved_tasks = self.state.idempotency[key]
                if saved_hash != request_hash:
                    raise ApiError(
                        status_code=409,
                        code="CONFLICT",
                        message="Idempotency-Key was already used with a different payload.",
                    )
                return True, copy.deepcopy(saved_tasks)

            snapshot_tasks = copy.deepcopy(self.state.tasks)
            snapshot_rems = copy.deepcopy(self.state.reminders)
            now = self._clock()
            created: list[dict[str, Any]] = []
            try:
                for item in tasks_payload:
                    created.append(
                        self._insert_task_unlocked(
                            user.user_id,
                            item,
                            item.get("reminders", []),
                            now,
                        )
                    )
            except Exception:
                # Full atomic rollback
                self.state.tasks = snapshot_tasks
                self.state.reminders = snapshot_rems
                raise

            self.state.idempotency[key] = (request_hash, copy.deepcopy(created))
            return False, created

    async def get_task(self, user: AuthenticatedUser, task_id: UUID) -> dict[str, Any] | None:
        with self.state.lock:
            row = self.state.tasks.get(task_id)
            if not row or row["user_id"] != str(user.user_id):
                return None
            return self._public_task(row)

    def _task_sort_key(self, row: dict[str, Any]) -> tuple:
        sched = row.get("scheduled_at")
        due = row.get("due_at")
        return (
            sched is None,
            parse_rfc3339(sched) if sched else datetime.max.replace(tzinfo=timezone.utc),
            due is None,
            parse_rfc3339(due) if due else datetime.max.replace(tzinfo=timezone.utc),
            parse_rfc3339(row["created_at"]),
        )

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
        with self.state.lock:
            rows = [r for r in self.state.tasks.values() if r["user_id"] == str(user.user_id)]
            if exact_date is not None:
                rows = [r for r in rows if r["plan_date"] == exact_date.isoformat()]
            if start_date is not None:
                rows = [r for r in rows if r["plan_date"] >= start_date.isoformat()]
            if end_date is not None:
                rows = [r for r in rows if r["plan_date"] <= end_date.isoformat()]
            if overdue:
                rows = [
                    r
                    for r in rows
                    if r["status"] == "pending"
                    and r.get("due_at") is not None
                    and parse_rfc3339(r["due_at"]) < now
                ]
            elif status is not None:
                rows = [r for r in rows if r["status"] == status]
            if category is not None:
                rows = [r for r in rows if r.get("category") == category]
            if q:
                needle = q.strip().lower()
                rows = [
                    r
                    for r in rows
                    if needle in r["title"].lower() or needle in (r.get("description") or "").lower()
                ]
            rows.sort(key=self._task_sort_key)
            total = len(rows)
            sliced = rows[offset : offset + limit]
            return [self._public_task(r) for r in sliced], total

    async def update_task_with_reminders(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        patch_data: dict[str, Any],
        fields_present: list[str],
        replace_reminders: bool,
        reminders: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self.state.lock:
            row = self.state.tasks.get(task_id)
            if not row or row["user_id"] != str(user.user_id):
                raise ApiError(status_code=404, code="NOT_FOUND", message="Task not found.")

            now = self._clock()
            ts = format_utc_rfc3339(now)
            old_status = row["status"]
            old_plan_date = row["plan_date"]
            old_sched = row["scheduled_at"]
            old_due = row["due_at"]

            for f in fields_present:
                row[f] = patch_data[f]

            new_status = row["status"]
            if new_status == "completed" and old_status != "completed":
                row["completed_at"] = ts
            elif new_status == "pending" and old_status != "pending":
                row["completed_at"] = None

            row["updated_at"] = ts

            schedule_changed = (
                row["plan_date"] != old_plan_date
                or row["scheduled_at"] != old_sched
                or row["due_at"] != old_due
            )

            if new_status == "completed":
                for rem in self.state.reminders.values():
                    if rem["task_id"] == str(task_id) and rem["status"] in ("pending", "processing"):
                        rem["status"] = "cancelled"
                        rem["claim_token"] = None
                        rem["lease_expires_at"] = None
                        rem["updated_at"] = ts
            elif replace_reminders:
                for rem in self.state.reminders.values():
                    if (
                        rem["task_id"] == str(task_id)
                        and rem["status"] in ("pending", "processing")
                        and parse_rfc3339(rem["remind_at"]) > now
                    ):
                        rem["status"] = "cancelled"
                        rem["claim_token"] = None
                        rem["lease_expires_at"] = None
                        rem["updated_at"] = ts
                for rem_in in reminders:
                    rem_id = uuid4()
                    self.state.reminders[rem_id] = {
                        "id": str(rem_id),
                        "user_id": str(user.user_id),
                        "task_id": str(task_id),
                        "remind_at": rem_in["remind_at"],
                        "channel": rem_in["channel"],
                        "status": "pending",
                        "attempt_count": 0,
                        "claim_token": None,
                        "claimed_at": None,
                        "lease_expires_at": None,
                        "next_attempt_at": None,
                        "sent_at": None,
                        "last_error": None,
                        "created_at": ts,
                        "updated_at": ts,
                    }
            elif schedule_changed:
                for rem in self.state.reminders.values():
                    if (
                        rem["task_id"] == str(task_id)
                        and rem["status"] in ("pending", "processing")
                        and parse_rfc3339(rem["remind_at"]) > now
                    ):
                        rem["status"] = "cancelled"
                        rem["claim_token"] = None
                        rem["lease_expires_at"] = None
                        rem["updated_at"] = ts

            return self._public_task(row)

    async def delete_task(self, user: AuthenticatedUser, task_id: UUID) -> bool:
        with self.state.lock:
            row = self.state.tasks.get(task_id)
            if not row or row["user_id"] != str(user.user_id):
                return False
            del self.state.tasks[task_id]
            # Cascade delete reminders; set null on notifications (retain text!)
            rem_ids_to_del = [rid for rid, r in self.state.reminders.items() if r["task_id"] == str(task_id)]
            for rid in rem_ids_to_del:
                del self.state.reminders[rid]
            rem_id_strs = {str(rid) for rid in rem_ids_to_del}
            for notif in self.state.notifications.values():
                if notif.get("task_id") == str(task_id):
                    notif["task_id"] = None
                if notif.get("reminder_id") in rem_id_strs:
                    notif["reminder_id"] = None
            return True

    async def count_tasks_for_date(self, user: AuthenticatedUser, target_date: date) -> tuple[int, int]:
        with self.state.lock:
            rows = [
                r
                for r in self.state.tasks.values()
                if r["user_id"] == str(user.user_id) and r["plan_date"] == target_date.isoformat()
            ]
            completed = sum(1 for r in rows if r["status"] == "completed")
            return len(rows), completed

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
        with self.state.lock:
            rows = [r for r in self.state.reminders.values() if r["user_id"] == str(user.user_id)]
            if status is not None:
                rows = [r for r in rows if r["status"] == status]
            if task_id is not None:
                rows = [r for r in rows if r["task_id"] == str(task_id)]
            if start_utc is not None:
                rows = [r for r in rows if parse_rfc3339(r["remind_at"]) >= start_utc]
            if end_utc_exclusive is not None:
                rows = [r for r in rows if parse_rfc3339(r["remind_at"]) < end_utc_exclusive]
            rows.sort(key=lambda r: (parse_rfc3339(r["remind_at"]), parse_rfc3339(r["created_at"])))
            total = len(rows)
            sliced = rows[offset : offset + limit]
            return [self._public_reminder(r) for r in sliced], total

    async def get_upcoming_reminders(
        self,
        user: AuthenticatedUser,
        *,
        now: datetime,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        with self.state.lock:
            rows = [
                r
                for r in self.state.reminders.values()
                if r["user_id"] == str(user.user_id)
                and r["status"] == "pending"
                and parse_rfc3339(r["remind_at"]) > now
            ]
            rows.sort(key=lambda r: (parse_rfc3339(r["remind_at"]), parse_rfc3339(r["created_at"])))
            return [self._public_reminder(r) for r in rows[:limit]]

    async def create_reminder(
        self,
        user: AuthenticatedUser,
        task_id: UUID,
        remind_at: datetime,
        channel: str,
    ) -> dict[str, Any]:
        with self.state.lock:
            ts = format_utc_rfc3339(self._clock())
            rem_id = uuid4()
            row = {
                "id": str(rem_id),
                "user_id": str(user.user_id),
                "task_id": str(task_id),
                "remind_at": format_utc_rfc3339(remind_at),
                "channel": channel,
                "status": "pending",
                "attempt_count": 0,
                "claim_token": None,
                "claimed_at": None,
                "lease_expires_at": None,
                "next_attempt_at": None,
                "sent_at": None,
                "last_error": None,
                "created_at": ts,
                "updated_at": ts,
            }
            self.state.reminders[rem_id] = row
            return self._public_reminder(row)

    async def get_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> dict[str, Any] | None:
        with self.state.lock:
            row = self.state.reminders.get(reminder_id)
            if not row or row["user_id"] != str(user.user_id):
                return None
            return self._public_reminder(row)

    async def update_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        patch_data: dict[str, Any],
    ) -> dict[str, Any]:
        with self.state.lock:
            row = self.state.reminders.get(reminder_id)
            if not row or row["user_id"] != str(user.user_id) or row["status"] != "pending":
                raise ApiError(
                    status_code=409,
                    code="CONFLICT",
                    message="Only pending reminders can be updated.",
                )
            row.update(patch_data)
            row["updated_at"] = format_utc_rfc3339(self._clock())
            return self._public_reminder(row)

    async def cancel_reminder(self, user: AuthenticatedUser, reminder_id: UUID) -> str:
        with self.state.lock:
            row = self.state.reminders.get(reminder_id)
            if not row or row["user_id"] != str(user.user_id):
                return "not_found"
            if row["status"] == "cancelled":
                return "already_cancelled"
            if row["status"] != "pending":
                return "conflict"
            row["status"] = "cancelled"
            row["claim_token"] = None
            row["lease_expires_at"] = None
            row["updated_at"] = format_utc_rfc3339(self._clock())
            return "cancelled"

    async def snooze_reminder(
        self,
        user: AuthenticatedUser,
        reminder_id: UUID,
        remind_at: datetime,
    ) -> dict[str, Any]:
        with self.state.lock:
            orig = self.state.reminders.get(reminder_id)
            if not orig or orig["user_id"] != str(user.user_id):
                raise ApiError(status_code=404, code="NOT_FOUND", message="Reminder not found.")
            task = self.state.tasks.get(UUID(orig["task_id"]))
            if not task or task["user_id"] != str(user.user_id):
                raise ApiError(status_code=404, code="NOT_FOUND", message="Associated task not found.")
            if task["status"] != "pending":
                raise ApiError(
                    status_code=409,
                    code="CONFLICT",
                    message="Cannot snooze reminder for a completed task.",
                )
            now = self._clock()
            ts = format_utc_rfc3339(now)
            if orig["status"] == "pending":
                orig["status"] = "cancelled"
                orig["claim_token"] = None
                orig["lease_expires_at"] = None
                orig["updated_at"] = ts
            elif orig["status"] not in ("sent", "failed"):
                raise ApiError(
                    status_code=409,
                    code="CONFLICT",
                    message=f"Reminder cannot be snoozed from status {orig['status']}.",
                )
            new_id = uuid4()
            new_row = {
                "id": str(new_id),
                "user_id": str(user.user_id),
                "task_id": orig["task_id"],
                "remind_at": format_utc_rfc3339(remind_at),
                "channel": orig["channel"],
                "status": "pending",
                "attempt_count": 0,
                "claim_token": None,
                "claimed_at": None,
                "lease_expires_at": None,
                "next_attempt_at": None,
                "sent_at": None,
                "last_error": None,
                "created_at": ts,
                "updated_at": ts,
            }
            self.state.reminders[new_id] = new_row
            return self._public_reminder(new_row)

    async def list_notifications(
        self,
        user: AuthenticatedUser,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        with self.state.lock:
            rows = [n for n in self.state.notifications.values() if n["user_id"] == str(user.user_id)]
            if unread_only:
                rows = [n for n in rows if n.get("read_at") is None]
            rows.sort(key=lambda n: parse_rfc3339(n["created_at"]), reverse=True)
            total = len(rows)
            return [self._public_notification(n) for n in rows[offset : offset + limit]], total

    async def count_unread_notifications(self, user: AuthenticatedUser) -> int:
        with self.state.lock:
            return sum(
                1
                for n in self.state.notifications.values()
                if n["user_id"] == str(user.user_id) and n.get("read_at") is None
            )

    async def mark_notification_read(
        self,
        user: AuthenticatedUser,
        notification_id: UUID,
        read_at: datetime,
    ) -> dict[str, Any] | None:
        with self.state.lock:
            row = self.state.notifications.get(notification_id)
            if not row or row["user_id"] != str(user.user_id):
                return None
            if row.get("read_at") is None:
                row["read_at"] = format_utc_rfc3339(read_at)
            return self._public_notification(row)


class FakeWorkerRepository:
    def __init__(self, state: FakeDatabaseState, *, fail_next_complete: int = 0) -> None:
        self.state = state
        self.fail_next_complete = fail_next_complete

    async def claim_due_reminders(
        self,
        *,
        batch_size: int,
        lease_seconds: int,
        now: datetime,
    ) -> list[ClaimedReminder]:
        with self.state.lock:
            eligible: list[dict[str, Any]] = []
            for r in self.state.reminders.values():
                remind_dt = parse_rfc3339(r["remind_at"])
                next_dt = parse_rfc3339(r["next_attempt_at"]) if r.get("next_attempt_at") else None
                lease_dt = parse_rfc3339(r["lease_expires_at"]) if r.get("lease_expires_at") else None
                if (
                    r["status"] == "pending"
                    and remind_dt <= now
                    and (next_dt is None or next_dt <= now)
                ) or (r["status"] == "processing" and lease_dt is not None and lease_dt <= now):
                    eligible.append(r)

            eligible.sort(key=lambda r: (parse_rfc3339(r["remind_at"]), parse_rfc3339(r["created_at"])))
            claimed: list[ClaimedReminder] = []
            for r in eligible[:batch_size]:
                token = uuid4()
                lease_exp = now + timedelta(seconds=max(15, lease_seconds))
                r["status"] = "processing"
                r["attempt_count"] += 1
                r["claim_token"] = str(token)
                r["claimed_at"] = format_utc_rfc3339(now)
                r["lease_expires_at"] = format_utc_rfc3339(lease_exp)
                r["updated_at"] = format_utc_rfc3339(now)
                task = self.state.tasks.get(UUID(r["task_id"]))
                claimed.append(
                    ClaimedReminder(
                        id=UUID(r["id"]),
                        user_id=UUID(r["user_id"]),
                        task_id=UUID(r["task_id"]),
                        task_title=task["title"] if task else None,
                        task_status=task["status"] if task else None,
                        remind_at=parse_rfc3339(r["remind_at"]),
                        channel=r["channel"],
                        attempt_count=r["attempt_count"],
                        claim_token=token,
                        lease_expires_at=lease_exp,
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
        with self.state.lock:
            if self.fail_next_complete > 0:
                self.fail_next_complete -= 1
                raise RuntimeError("Transient DB write error Bearer secret-should-be-redacted")
            rem = self.state.reminders.get(reminder_id)
            if not rem:
                return "missing"
            if rem["status"] != "processing" or rem["claim_token"] != str(claim_token):
                return "stale_claim"
            task = self.state.tasks.get(UUID(rem["task_id"]))
            if not task or task["status"] != "pending":
                rem["status"] = "cancelled"
                rem["claim_token"] = None
                rem["lease_expires_at"] = None
                rem["last_error"] = None
                return "cancelled_task_inactive"

            # Unique reminder_id deduplication
            already = any(
                n.get("reminder_id") == str(reminder_id) for n in self.state.notifications.values()
            )
            if not already:
                nid = uuid4()
                self.state.notifications[nid] = {
                    "id": str(nid),
                    "user_id": rem["user_id"],
                    "task_id": task["id"],
                    "reminder_id": str(reminder_id),
                    "title": f"Reminder: {task['title']}"[:200],
                    "message": f'Scheduled reminder for "{task["title"]}".'[:1000],
                    "read_at": None,
                    "created_at": format_utc_rfc3339(now),
                }
            rem["status"] = "sent"
            rem["sent_at"] = format_utc_rfc3339(now)
            rem["claim_token"] = None
            rem["lease_expires_at"] = None
            rem["next_attempt_at"] = None
            rem["last_error"] = None
            return "sent"

    async def complete_external_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        now: datetime,
    ) -> str:
        with self.state.lock:
            rem = self.state.reminders.get(reminder_id)
            if not rem:
                return "missing"
            if rem["status"] != "processing" or rem["claim_token"] != str(claim_token):
                return "stale_claim"
            rem["status"] = "sent"
            rem["sent_at"] = format_utc_rfc3339(now)
            rem["claim_token"] = None
            rem["lease_expires_at"] = None
            rem["next_attempt_at"] = None
            rem["last_error"] = None
            return "sent"

    async def cancel_claimed_reminder(
        self,
        *,
        reminder_id: UUID,
        claim_token: UUID,
        reason: str | None,
        now: datetime,
    ) -> str:
        with self.state.lock:
            rem = self.state.reminders.get(reminder_id)
            if not rem:
                return "missing"
            if rem["status"] != "processing" or rem["claim_token"] != str(claim_token):
                return "stale_claim"
            rem["status"] = "cancelled"
            rem["claim_token"] = None
            rem["lease_expires_at"] = None
            rem["last_error"] = reason
            rem["updated_at"] = format_utc_rfc3339(now)
            return "cancelled"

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
        with self.state.lock:
            rem = self.state.reminders.get(reminder_id)
            if not rem:
                return "missing"
            if rem["status"] != "processing" or rem["claim_token"] != str(claim_token):
                return "stale_claim"
            if rem["attempt_count"] >= max_attempts:
                rem["status"] = "failed"
                rem["claim_token"] = None
                rem["lease_expires_at"] = None
                rem["next_attempt_at"] = None
                rem["last_error"] = error
                return "failed"
            rem["status"] = "pending"
            rem["claim_token"] = None
            rem["lease_expires_at"] = None
            rem["next_attempt_at"] = format_utc_rfc3339(now + timedelta(seconds=backoff_seconds))
            rem["last_error"] = error
            return "pending"

    async def get_telegram_chat_id(self, *, user_id: UUID) -> str | None:
        with self.state.lock:
            conn = self.state.telegram_connections.get(user_id)
            if conn and conn.get("enabled") and conn.get("telegram_chat_id"):
                return str(conn["telegram_chat_id"])
            return None
