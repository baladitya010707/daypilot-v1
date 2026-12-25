"""Tests for health, profile, tasks CRUD, bulk idempotency, dashboard, and RLS isolation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.time_utils import format_utc_rfc3339, utc_now
from tests.conftest import USER_A, USER_B


def test_health_is_public_and_sanitized(make_client) -> None:
    client = make_client()
    # Health works even without Authorization header override
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "readiness" in body
    assert "secret" not in str(body).lower()
    assert "key" not in str(body).lower()


def test_profile_get_and_patch_validation(make_client) -> None:
    client = make_client(USER_A)
    r = client.get("/api/v1/profile")
    assert r.status_code == 200
    assert r.json()["data"]["id"] == str(USER_A)
    assert r.json()["data"]["timezone"] == "UTC"

    # Update allowed preferences
    r2 = client.patch(
        "/api/v1/profile",
        json={
            "display_name": "  Ravi  ",
            "timezone": "Asia/Kolkata",
            "default_reminder_minutes": 20,
            "in_app_enabled": True,
        },
    )
    assert r2.status_code == 200
    data = r2.json()["data"]
    assert data["display_name"] == "Ravi"
    assert data["timezone"] == "Asia/Kolkata"
    assert data["default_reminder_minutes"] == 20

    # Invalid timezone rejected
    bad_tz = client.patch("/api/v1/profile", json={"timezone": "Mars/Olympus"})
    assert bad_tz.status_code == 422
    assert bad_tz.json()["error"]["code"] == "VALIDATION_ERROR"

    # Immutable fields forbidden
    bad_id = client.patch("/api/v1/profile", json={"id": str(USER_B)})
    assert bad_id.status_code == 422


def test_task_crud_ordering_filters_and_user_id_rejected(make_client) -> None:
    client = make_client(USER_A)
    # Client user_id must be rejected
    bad = client.post(
        "/api/v1/tasks",
        json={"title": "Sneaky", "plan_date": "2026-12-22", "user_id": str(USER_B)},
    )
    assert bad.status_code == 422

    # Create untimed, due-only, and scheduled tasks
    t_untimed = client.post("/api/v1/tasks", json={"title": "Untimed task", "plan_date": "2026-12-22"})
    t_due = client.post(
        "/api/v1/tasks",
        json={
            "title": "Submit Python assignment",
            "plan_date": "2026-12-22",
            "category": "Academics",
            "due_at": "2026-12-22T10:00:00+05:30",  # converted to UTC 04:30:00Z
        },
    )
    t_sched = client.post(
        "/api/v1/tasks",
        json={
            "title": "Club meeting",
            "plan_date": "2026-12-22",
            "category": "Club",
            "scheduled_at": "2026-12-22T15:40:00+05:30",  # UTC 10:10:00Z
        },
    )
    assert t_untimed.status_code == 201
    assert t_due.status_code == 201
    assert t_sched.status_code == 201
    assert t_due.json()["data"]["due_at"] == "2026-12-22T04:30:00Z"
    assert t_sched.json()["data"]["scheduled_at"] == "2026-12-22T10:10:00Z"

    # Naive timestamp rejected
    naive = client.post(
        "/api/v1/tasks",
        json={"title": "Naive", "plan_date": "2026-12-22", "scheduled_at": "2026-12-22T10:00:00"},
    )
    assert naive.status_code == 422

    # List ordering: scheduled first, then due, then untimed
    lst = client.get("/api/v1/tasks", params={"date": "2026-12-22"})
    assert lst.status_code == 200
    titles = [t["title"] for t in lst.json()["data"]]
    assert titles == ["Club meeting", "Submit Python assignment", "Untimed task"]
    assert lst.json()["meta"] == {"limit": 50, "offset": 0, "total": 3}

    # Search q
    srch = client.get("/api/v1/tasks", params={"q": "python"})
    assert [t["title"] for t in srch.json()["data"]] == ["Submit Python assignment"]

    # Mutually exclusive date vs range
    bad_range = client.get(
        "/api/v1/tasks",
        params={"date": "2026-12-22", "start_date": "2026-12-20", "end_date": "2026-12-25"},
    )
    assert bad_range.status_code == 422

    # Inverted range
    inv = client.get(
        "/api/v1/tasks",
        params={"start_date": "2026-12-25", "end_date": "2026-12-20"},
    )
    assert inv.status_code == 422

    # Pagination
    p = client.get("/api/v1/tasks", params={"date": "2026-12-22", "limit": 2, "offset": 1})
    assert len(p.json()["data"]) == 2
    assert p.json()["meta"]["total"] == 3

    # Delete returns 204
    tid = t_untimed.json()["data"]["id"]
    d = client.delete(f"/api/v1/tasks/{tid}")
    assert d.status_code == 204
    assert client.get(f"/api/v1/tasks/{tid}").status_code == 404


def test_bulk_idempotency_and_atomic_rollback(make_client) -> None:
    client = make_client(USER_A)
    future_rem = format_utc_rfc3339(utc_now() + timedelta(hours=2))
    payload = {
        "tasks": [
            {
                "title": "Task one",
                "plan_date": "2026-12-22",
                "reminders": [{"remind_at": future_rem, "channel": "in_app"}],
            },
            {"title": "Task two", "plan_date": "2026-12-22"},
        ]
    }

    # Missing header -> 422
    assert client.post("/api/v1/tasks/bulk", json=payload).status_code == 422

    # First call succeeds
    r1 = client.post("/api/v1/tasks/bulk", json=payload, headers={"Idempotency-Key": "idem-key-1"})
    assert r1.status_code == 201
    assert len(r1.json()["data"]) == 2

    # Retry with same key + same payload replays exact same tasks (no duplicates!)
    r2 = client.post("/api/v1/tasks/bulk", json=payload, headers={"Idempotency-Key": "idem-key-1"})
    assert r2.status_code == 201
    assert [t["id"] for t in r2.json()["data"]] == [t["id"] for t in r1.json()["data"]]
    assert client.get("/api/v1/tasks").json()["meta"]["total"] == 2

    # Same key + different payload -> 409 CONFLICT
    diff = {"tasks": [{"title": "Different task", "plan_date": "2026-12-22"}]}
    r3 = client.post("/api/v1/tasks/bulk", json=diff, headers={"Idempotency-Key": "idem-key-1"})
    assert r3.status_code == 409
    assert r3.json()["error"]["code"] == "CONFLICT"

    # Invalid second item rolls back whole batch (zero partial writes!)
    past_rem = format_utc_rfc3339(utc_now() - timedelta(hours=1))
    bad_batch = {
        "tasks": [
            {"title": "Should not save", "plan_date": "2026-12-22"},
            {
                "title": "Bad reminder",
                "plan_date": "2026-12-22",
                "reminders": [{"remind_at": past_rem, "channel": "in_app"}],
            },
        ]
    }
    r4 = client.post("/api/v1/tasks/bulk", json=bad_batch, headers={"Idempotency-Key": "idem-key-2"})
    assert r4.status_code == 422
    assert client.get("/api/v1/tasks").json()["meta"]["total"] == 2


def test_complete_reopen_and_reschedule_reminder_rules(make_client) -> None:
    client = make_client(USER_A)
    rem_time = format_utc_rfc3339(utc_now() + timedelta(hours=3))
    rem_time_2 = format_utc_rfc3339(utc_now() + timedelta(hours=4))

    t = client.post(
        "/api/v1/tasks",
        json={
            "title": "Write report",
            "plan_date": "2026-12-22",
            "scheduled_at": rem_time,
            "reminders": [{"remind_at": rem_time, "channel": "in_app"}],
        },
    ).json()["data"]
    tid = t["id"]

    # Completing cancels pending reminder
    comp = client.patch(f"/api/v1/tasks/{tid}", json={"status": "completed"})
    assert comp.status_code == 200
    assert comp.json()["data"]["completed_at"] is not None
    rems = client.get("/api/v1/reminders", params={"task_id": tid}).json()["data"]
    assert len(rems) == 1 and rems[0]["status"] == "cancelled"

    # Reopening clears completed_at and does NOT restore cancelled reminder
    reopen = client.patch(f"/api/v1/tasks/{tid}", json={"status": "pending"})
    assert reopen.status_code == 200
    assert reopen.json()["data"]["completed_at"] is None
    rems_after = client.get("/api/v1/reminders", params={"task_id": tid}).json()["data"]
    assert rems_after[0]["status"] == "cancelled"

    # Add a reminder, then change plan_date without replacement -> cancelled
    client.post("/api/v1/reminders", json={"task_id": tid, "remind_at": rem_time, "channel": "in_app"})
    moved = client.patch(f"/api/v1/tasks/{tid}", json={"plan_date": "2026-12-23"})
    assert moved.status_code == 200
    pending_rems = client.get("/api/v1/reminders", params={"task_id": tid, "status": "pending"}).json()["data"]
    assert len(pending_rems) == 0

    # Change scheduled_at WITH explicit replacement -> old cancelled, replacement active
    client.post("/api/v1/reminders", json={"task_id": tid, "remind_at": rem_time, "channel": "in_app"})
    replaced = client.patch(
        f"/api/v1/tasks/{tid}",
        json={
            "scheduled_at": rem_time_2,
            "reminders": [{"remind_at": rem_time_2, "channel": "in_app"}],
        },
    )
    assert replaced.status_code == 200
    pending_rems = client.get("/api/v1/reminders", params={"task_id": tid, "status": "pending"}).json()["data"]
    assert len(pending_rems) == 1
    assert pending_rems[0]["remind_at"] == rem_time_2

    # Cannot attach pending reminders while completing
    bad_comp = client.patch(
        f"/api/v1/tasks/{tid}",
        json={"status": "completed", "reminders": [{"remind_at": rem_time_2, "channel": "in_app"}]},
    )
    assert bad_comp.status_code == 422


def test_cross_user_isolation_and_dashboard(make_client) -> None:
    client_a = make_client(USER_A)
    task_a = client_a.post(
        "/api/v1/tasks",
        json={"title": "Private A task", "plan_date": "2026-12-22"},
    ).json()["data"]
    past_due = format_utc_rfc3339(utc_now() - timedelta(days=1))
    client_a.post(
        "/api/v1/tasks",
        json={"title": "Overdue A task", "plan_date": "2026-12-20", "due_at": past_due},
    )
    future_rem = format_utc_rfc3339(utc_now() + timedelta(hours=5))
    rem_a = client_a.post(
        "/api/v1/reminders",
        json={"task_id": task_a["id"], "remind_at": future_rem, "channel": "in_app"},
    ).json()["data"]

    # Dashboard for A
    dash = client_a.get("/api/v1/dashboard", params={"date": "2026-12-22"}).json()["data"]
    assert dash["total_tasks"] == 1
    assert dash["completed_tasks"] == 0
    assert dash["pending_tasks"] == 1
    assert dash["overdue_count"] == 1
    assert len(dash["overdue_tasks"]) == 1
    assert len(dash["upcoming_reminders"]) == 1

    # Switch to User B — cannot see, edit, delete, or snooze any of User A's records
    client_b = make_client(USER_B)
    assert client_b.get(f"/api/v1/tasks/{task_a['id']}").status_code == 404
    assert client_b.patch(f"/api/v1/tasks/{task_a['id']}", json={"title": "Hacked"}).status_code == 404
    assert client_b.delete(f"/api/v1/tasks/{task_a['id']}").status_code == 404
    assert client_b.get("/api/v1/tasks").json()["data"] == []
    assert client_b.patch(f"/api/v1/reminders/{rem_a['id']}", json={"status": "cancelled"}).status_code == 404
    assert client_b.delete(f"/api/v1/reminders/{rem_a['id']}").status_code == 404
    assert client_b.post(f"/api/v1/reminders/{rem_a['id']}/snooze", json={"remind_at": future_rem}).status_code == 404
    assert (
        client_b.post(
            "/api/v1/reminders",
            json={"task_id": task_a["id"], "remind_at": future_rem, "channel": "in_app"},
        ).status_code
        == 404
    )
    dash_b = client_b.get("/api/v1/dashboard", params={"date": "2026-12-22"}).json()["data"]
    assert dash_b["total_tasks"] == 0
    assert dash_b["overdue_count"] == 0


def test_dashboard_timing_and_pagination(make_client, fake_repo, monkeypatch):
    from unittest.mock import AsyncMock

    client = make_client()
    original = fake_repo.list_tasks

    async def page(*args, **kwargs):
        if kwargs.get("exact_date"):
            return [], 105
        return await original(*args, **kwargs)

    counts = AsyncMock(return_value=(105, 47))
    monkeypatch.setattr(fake_repo, "list_tasks", page)
    monkeypatch.setattr(fake_repo, "count_tasks_for_date", counts)
    response = client.get("/api/v1/dashboard?date=2026-12-22")
    assert response.json()["data"]["pending_tasks"] == 58
    counts.assert_awaited_once()
    header = response.headers["server-timing"]
    assert all(name + ";dur=" in header for name in ("auth", "db", "endpoint"))
    assert "2026-12-22" not in header
