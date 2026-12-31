"""Tests for reminder APIs, notifications inbox, and restart-safe background worker."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.time_utils import format_utc_rfc3339, utc_now
from app.workers.reminder_worker import ReminderWorker, compute_backoff_seconds
from tests.conftest import USER_A
from tests.fakes import FakeWorkerRepository


def test_reminder_validation_snooze_and_cancel(make_client, db_state) -> None:
    client = make_client(USER_A)
    task = client.post(
        "/api/v1/tasks",
        json={"title": "Demo task", "plan_date": "2026-12-22"},
    ).json()["data"]
    tid = task["id"]

    # Past remind_at rejected
    past = format_utc_rfc3339(utc_now() - timedelta(minutes=10))
    assert (
        client.post("/api/v1/reminders", json={"task_id": tid, "remind_at": past, "channel": "in_app"}).status_code
        == 422
    )

    # Unconfigured telegram rejected with actionable validation error
    fut1 = format_utc_rfc3339(utc_now() + timedelta(hours=1))
    fut2 = format_utc_rfc3339(utc_now() + timedelta(hours=2))
    tg = client.post("/api/v1/reminders", json={"task_id": tid, "remind_at": fut1, "channel": "telegram"})
    assert tg.status_code == 422
    assert tg.json()["error"]["code"] == "VALIDATION_ERROR"

    # Create valid in-app reminder
    rem = client.post("/api/v1/reminders", json={"task_id": tid, "remind_at": fut1, "channel": "in_app"})
    assert rem.status_code == 201
    rid = rem.json()["data"]["id"]
    assert rem.json()["data"]["task_title"] == "Demo task"

    # Snooze pending reminder: cancels original, creates new pending reminder (201)
    snoozed = client.post(f"/api/v1/reminders/{rid}/snooze", json={"remind_at": fut2})
    assert snoozed.status_code == 201
    new_rid = snoozed.json()["data"]["id"]
    assert new_rid != rid
    assert db_state.reminders[UUID(rid)]["status"] == "cancelled"
    assert db_state.reminders[UUID(new_rid)]["status"] == "pending"

    # DELETE cancels pending and is idempotent on already-cancelled
    assert client.delete(f"/api/v1/reminders/{new_rid}").status_code == 204
    assert client.delete(f"/api/v1/reminders/{new_rid}").status_code == 204

    # Simulate sent reminder -> snooze preserves 'sent' history and creates new pending reminder
    db_state.reminders[UUID(new_rid)]["status"] = "sent"
    snoozed_sent = client.post(f"/api/v1/reminders/{new_rid}/snooze", json={"remind_at": fut2})
    assert snoozed_sent.status_code == 201
    assert db_state.reminders[UUID(new_rid)]["status"] == "sent"
    # Cannot DELETE a sent reminder
    assert client.delete(f"/api/v1/reminders/{new_rid}").status_code == 409

    # Complete task -> snooze rejected (409)
    client.patch(f"/api/v1/tasks/{tid}", json={"status": "completed"})
    assert (
        client.post(f"/api/v1/reminders/{new_rid}/snooze", json={"remind_at": fut2}).status_code
        == 409
    )


def test_reminder_local_date_boundaries(make_client) -> None:
    client = make_client(USER_A)
    client.patch("/api/v1/profile", json={"timezone": "Asia/Kolkata"})
    # 2027-01-10 00:30 IST == 2027-01-09 19:00 UTC
    task = client.post("/api/v1/tasks", json={"title": "Midnight IST task", "plan_date": "2027-01-10"}).json()["data"]
    client.post(
        "/api/v1/reminders",
        json={"task_id": task["id"], "remind_at": "2027-01-09T19:00:00Z", "channel": "in_app"},
    )
    # Querying 2027-01-10 in IST MUST include 2027-01-09T19:00:00Z
    res_10 = client.get("/api/v1/reminders", params={"start_date": "2027-01-10", "end_date": "2027-01-10"}).json()
    assert len(res_10["data"]) == 1
    res_09 = client.get("/api/v1/reminders", params={"start_date": "2027-01-09", "end_date": "2027-01-09"}).json()
    assert len(res_09["data"]) == 0

    def pending(day):
        return client.get("/api/v1/dashboard", params={"date": day}).json()["data"]["pending_reminders"]

    assert pending("2027-01-09") == []
    assert [r["task_id"] for r in pending("2027-01-10")] == [task["id"]]
    client.patch(f"/api/v1/tasks/{task['id']}", json={"status": "completed"})
    assert pending("2027-01-10") == []


async def test_worker_atomic_claim_dedup_and_concurrent_workers(make_client, test_settings, db_state) -> None:
    client = make_client(USER_A)
    due_soon = utc_now() + timedelta(seconds=10)
    task = client.post("/api/v1/tasks", json={"title": "Take break", "plan_date": "2026-12-22"}).json()["data"]
    rem = client.post(
        "/api/v1/reminders",
        json={"task_id": task["id"], "remind_at": format_utc_rfc3339(due_soon), "channel": "in_app"},
    ).json()["data"]
    rid = UUID(rem["id"])

    # Advance worker clock past remind_at
    worker_now = due_soon + timedelta(seconds=5)
    repo = FakeWorkerRepository(db_state)
    w1 = ReminderWorker(settings=test_settings, repo=repo, clock=lambda: worker_now)
    w2 = ReminderWorker(settings=test_settings, repo=repo, clock=lambda: worker_now)

    # Two concurrent workers race — exactly ONE claims and creates ONE notification
    c1, c2 = await asyncio.gather(w1.run_once(), w2.run_once())
    assert c1 + c2 == 1
    assert db_state.reminders[rid]["status"] == "sent"
    assert len(db_state.notifications) == 1

    # Inbox returns unread notification; mark read is idempotent
    notifs = client.get("/api/v1/notifications", params={"unread_only": True}).json()
    assert notifs["meta"]["total"] == 1
    nid = notifs["data"][0]["id"]
    first_read = client.patch(f"/api/v1/notifications/{nid}", json={"read": True}).json()["data"]
    assert first_read["read_at"] is not None
    second_read = client.patch(f"/api/v1/notifications/{nid}", json={"read": True}).json()["data"]
    assert second_read["read_at"] == first_read["read_at"]
    assert client.get("/api/v1/notifications", params={"unread_only": True}).json()["meta"]["total"] == 0

    # Deleting task preserves notification text with null links
    assert client.delete(f"/api/v1/tasks/{task['id']}").status_code == 204
    kept = client.get("/api/v1/notifications").json()["data"][0]
    assert kept["task_id"] is None
    assert kept["reminder_id"] is None
    assert "Take break" in kept["title"]


async def test_worker_lease_recovery_retries_and_task_recheck(make_client, test_settings, db_state) -> None:
    client = make_client(USER_A)
    now = utc_now()
    due_at = now + timedelta(seconds=10)
    task = client.post("/api/v1/tasks", json={"title": "Backup DB", "plan_date": "2026-12-22"}).json()["data"]
    rem = client.post(
        "/api/v1/reminders",
        json={"task_id": task["id"], "remind_at": format_utc_rfc3339(due_at), "channel": "in_app"},
    ).json()["data"]
    rid = UUID(rem["id"])

    # Simulate crashed worker holding an expired lease
    db_state.reminders[rid]["status"] = "processing"
    db_state.reminders[rid]["claim_token"] = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    db_state.reminders[rid]["attempt_count"] = 1
    db_state.reminders[rid]["lease_expires_at"] = format_utc_rfc3339(now - timedelta(seconds=30))

    # First recovery fails transiently -> rescheduled with sanitized error (no Bearer secret leaked!)
    repo = FakeWorkerRepository(db_state, fail_next_complete=1)
    worker = ReminderWorker(
        settings=test_settings.model_copy(update={"reminder_max_attempts": 3}),
        repo=repo,
        clock=lambda: due_at + timedelta(seconds=60),
    )
    await worker.run_once()
    assert db_state.reminders[rid]["status"] == "pending"
    assert db_state.reminders[rid]["attempt_count"] == 2
    assert "secret" not in (db_state.reminders[rid]["last_error"] or "").lower()
    assert "bearer" not in (db_state.reminders[rid]["last_error"] or "").lower()

    # After backoff elapses, worker succeeds and marks sent
    later = due_at + timedelta(seconds=120)
    worker_later = ReminderWorker(settings=test_settings, repo=repo, clock=lambda: later)
    await worker_later.run_once()
    assert db_state.reminders[rid]["status"] == "sent"
    assert len(db_state.notifications) == 1

    # Complete-before-delivery test: worker cancels instead of creating notification
    task2 = client.post("/api/v1/tasks", json={"title": "Cancel race", "plan_date": "2026-12-22"}).json()["data"]
    rem2 = client.post(
        "/api/v1/reminders",
        json={"task_id": task2["id"], "remind_at": format_utc_rfc3339(due_at), "channel": "in_app"},
    ).json()["data"]
    db_state.tasks[UUID(task2["id"])]["status"] = "completed"
    await worker_later.run_once()
    assert db_state.reminders[UUID(rem2["id"])]["status"] == "cancelled"
    assert len(db_state.notifications) == 1  # unchanged

    # Backoff bounds check
    assert compute_backoff_seconds(1) == 15
    assert compute_backoff_seconds(2) == 30
    assert compute_backoff_seconds(10) == 300
