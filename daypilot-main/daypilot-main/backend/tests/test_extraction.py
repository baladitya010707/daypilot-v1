"""Tests for AI extraction endpoint, rule-based parser semantics, Gemini fallback, and rate limiting."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_extraction_rate_limiter, get_extraction_service, get_repository
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.main import create_app
from app.providers.base import ProviderExtractionError, TaskExtractionProvider
from app.providers.gemini import GeminiProvider
from app.providers.rule_based import RuleBasedProvider
from app.services.extraction_service import ExtractionService
from tests.conftest import USER_A
from tests.fakes import FakeAppRepository, FakeDatabaseState

# Fixed PRD test clock: 2026-12-21 17:00 IST (11:30 UTC)
REF_NOW = datetime(2026, 12, 21, 11, 30, 0, tzinfo=timezone.utc)


async def test_rule_based_prd_four_task_example() -> None:
    parser = RuleBasedProvider()
    drafts, warnings = await parser.extract(
        text=(
            "Tomorrow I need to submit my Python assignment by 10 AM, "
            "attend a club meeting at 3:40 PM, go to the gym at 6 PM "
            "and work on my backend project for one hour."
        ),
        reference_now=REF_NOW,
        selected_date=date(2026, 12, 21),
        timezone_name="Asia/Kolkata",
        default_reminder_minutes=15,
    )
    assert len(drafts) == 4
    assert all(d.plan_date == date(2026, 12, 22) for d in drafts)

    # Task 1: deadline by 10 AM IST -> 04:30 UTC, suggested 04:15 UTC
    t1 = drafts[0]
    assert "python" in t1.title.lower()
    assert t1.scheduled_at is None
    assert t1.due_at == datetime(2026, 12, 22, 4, 30, 0, tzinfo=timezone.utc)
    assert t1.suggested_remind_at == datetime(2026, 12, 22, 4, 15, 0, tzinfo=timezone.utc)
    assert t1.category == "Academics"

    # Task 2: club meeting at 3:40 PM IST -> scheduled 10:10 UTC
    t2 = drafts[1]
    assert "club" in t2.title.lower()
    assert t2.scheduled_at == datetime(2026, 12, 22, 10, 10, 0, tzinfo=timezone.utc)
    assert t2.due_at is None
    assert t2.suggested_remind_at == datetime(2026, 12, 22, 9, 55, 0, tzinfo=timezone.utc)
    assert t2.category == "Club"

    # Task 3: gym at 6 PM IST -> scheduled 12:30 UTC
    t3 = drafts[2]
    assert "gym" in t3.title.lower()
    assert t3.scheduled_at == datetime(2026, 12, 22, 12, 30, 0, tzinfo=timezone.utc)
    assert t3.category == "Fitness"

    # Task 4: backend project for one hour -> duration 60, no fabricated time
    t4 = drafts[3]
    assert "backend" in t4.title.lower()
    assert t4.scheduled_at is None
    assert t4.due_at is None
    assert t4.estimated_duration_minutes == 60
    assert t4.suggested_remind_at is None
    assert t4.category == "Development"
    assert isinstance(warnings, list)


async def test_rule_based_ambiguous_time_and_date_only() -> None:
    parser = RuleBasedProvider()
    drafts, _ = await parser.extract(
        text="Team sync at 8 and buy groceries",
        reference_now=REF_NOW,
        selected_date=date(2026, 12, 22),
        timezone_name="Asia/Kolkata",
        default_reminder_minutes=15,
    )
    assert len(drafts) == 2

    # Ambiguous "at 8" must NOT invent AM or PM
    assert drafts[0].scheduled_at is None
    assert drafts[0].due_at is None
    assert drafts[0].needs_confirmation is True
    assert len(drafts[0].warnings) >= 1

    # Date-only task must NOT invent time or reminder
    assert drafts[1].scheduled_at is None
    assert drafts[1].due_at is None
    assert drafts[1].suggested_remind_at is None
    assert drafts[1].plan_date == date(2026, 12, 22)


def test_extract_endpoint_does_not_write_db_and_rate_limits(make_client) -> None:
    client = make_client(USER_A)
    resp = client.post(
        "/api/v1/ai/extract-tasks",
        json={"text": "Tomorrow submit Python assignment by 10 AM", "selected_date": "2026-12-21"},
    )
    assert resp.status_code == 200
    body = resp.json()["data"]
    assert body["provider"] == "rule_based"
    assert len(body["tasks"]) == 1

    # Pure endpoint: ZERO tasks written to DB
    assert client.get("/api/v1/tasks").json()["meta"]["total"] == 0

    # Validation: empty text or >4000 chars rejected
    assert client.post("/api/v1/ai/extract-tasks", json={"text": "   "}).status_code == 422
    assert client.post("/api/v1/ai/extract-tasks", json={"text": "a" * 4001}).status_code == 422


def test_gemini_failure_falls_back_with_honest_warning() -> None:
    class FailingGemini(TaskExtractionProvider):
        name = "gemini"

        async def extract(self, **_kwargs):
            raise ProviderExtractionError("AI provider quota or rate limit exceeded.", code="RATE_LIMITED")

    state = FakeDatabaseState()
    repo = FakeAppRepository(state)
    settings = Settings(
        app_env="test",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="pub",
        ai_provider="auto",
        gemini_api_key="dummy-key",
    )
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    service = ExtractionService(
        settings=settings,
        repo=repo,
        rate_limiter=limiter,
        gemini_provider=FailingGemini(),
    )

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_extraction_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_extraction_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(USER_A, "tok")
    client = TestClient(app)

    r1 = client.post("/api/v1/ai/extract-tasks", json={"text": "Go to the gym at 6 PM"})
    assert r1.status_code == 200
    data = r1.json()["data"]
    assert data["provider"] == "rule_based"
    assert any("quota" in w.lower() for w in data["warnings"])
    assert len(data["tasks"]) == 1

    # Second request allowed, third request rate-limited with 429
    assert client.post("/api/v1/ai/extract-tasks", json={"text": "Read a book"}).status_code == 200
    r3 = client.post("/api/v1/ai/extract-tasks", json={"text": "Read a book"}).json()
    assert r3["error"]["code"] == "RATE_LIMITED"


async def test_gemini_provider_handles_malformed_and_valid_responses(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = GeminiProvider(api_key="fake-key", model="")

    valid_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "tasks": [
                                        {
                                            "title": "Submit Python assignment",
                                            "description": None,
                                            "plan_date": "2026-12-22",
                                            "category": "Academics",
                                            "priority": None,
                                            "scheduled_at": None,
                                            "due_at": "2026-12-22T04:30:00Z",
                                            "estimated_duration_minutes": None,
                                            "suggested_remind_at": "2026-12-22T04:15:00Z",
                                            "needs_confirmation": False,
                                            "warnings": [],
                                        }
                                    ],
                                    "warnings": [],
                                }
                            )
                        }
                    ]
                }
            }
        ]
    }

    async def mock_post_ok(self, url, headers=None, json=None):
        assert url.endswith("/v1beta/models/gemini-3.5-flash-lite:generateContent")
        assert json["generationConfig"]["responseMimeType"] == "application/json"
        assert "tasks" in json["generationConfig"]["responseSchema"]["required"]
        assert headers["x-goog-api-key"] == "fake-key"
        assert "fake-key" not in url
        return httpx.Response(200, json=valid_payload)

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_ok)
    drafts, _ = await provider.extract(
        text="Tomorrow submit Python assignment by 10 AM",
        reference_now=REF_NOW,
        selected_date=date(2026, 12, 21),
        timezone_name="Asia/Kolkata",
        default_reminder_minutes=15,
    )
    assert len(drafts) == 1
    assert drafts[0].due_at == datetime(2026, 12, 22, 4, 30, 0, tzinfo=timezone.utc)

    async def mock_post_429(self, url, headers=None, json=None):
        return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_429)
    with pytest.raises(ProviderExtractionError) as exc_info:
        await provider.extract(
            text="test",
            reference_now=REF_NOW,
            selected_date=date(2026, 12, 21),
            timezone_name="Asia/Kolkata",
            default_reminder_minutes=15,
        )
    assert exc_info.value.code == "RATE_LIMITED"


async def test_unavailable_generation_model_is_sanitized(monkeypatch, caplog):
    async def missing(self, url, **kwargs):
        assert url.endswith("/models/gemini-custom:generateContent")
        return httpx.Response(404, json={"error": {"status": "NOT_FOUND", "message": "unsafe-detail"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", missing)
    with pytest.raises(ProviderExtractionError) as caught:
        await GeminiProvider(api_key="test-only", model="gemini-custom").extract(
            text="Read a book", reference_now=REF_NOW, selected_date=REF_NOW.date(),
            timezone_name="UTC", default_reminder_minutes=15,
        )
    assert caught.value.code == "MODEL_UNAVAILABLE"
    assert "unsafe-detail" not in caplog.text + str(caught.value)


@pytest.mark.parametrize("text", ["Read a book, at 10 AM", "At 10 AM, read a book"])
def test_dictated_time_is_not_a_task(make_client, text):
    response = make_client().post("/api/v1/ai/extract-tasks", json={"text": text})
    tasks = response.json()["data"]["tasks"]
    assert len(tasks) == 1
    assert "book" in tasks[0]["title"].lower()
    assert tasks[0]["scheduled_at"] is not None


async def test_gemini_retries_temporary_unavailability_only_once(monkeypatch):
    from unittest.mock import AsyncMock
    post = AsyncMock(return_value=httpx.Response(503))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr("app.providers.gemini.asyncio.sleep", AsyncMock())
    with pytest.raises(ProviderExtractionError, match="temporarily unavailable"):
        await GeminiProvider(api_key="test-only", model="").extract(
            text="Take a walk", reference_now=REF_NOW, selected_date=REF_NOW.date(),
            timezone_name="UTC", default_reminder_minutes=15,
        )
    assert post.await_count == 2


@pytest.mark.parametrize(("phrase", "hour"), [
    ("Lunch at 130", 13), ("Lunch at 1:30", 13), ("Lunch at 1 30", 13),
    ("Lunch at 1:30 AM", 1), ("Breakfast at 830", 8), ("Dinner at 730", 19),
])
async def test_meal_clock_in_profile_timezone(phrase, hour):
    from datetime import timedelta
    tasks, _ = await RuleBasedProvider().extract(
        text=phrase, reference_now=REF_NOW, selected_date=date(2026, 12, 22),
        timezone_name="Asia/Kolkata", default_reminder_minutes=15,
    )
    assert len(tasks) == 1
    assert tasks[0].scheduled_at == datetime(2026, 12, 22, hour, 30, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)
    assert not tasks[0].needs_confirmation
    assert tasks[0].warnings == []


@pytest.mark.parametrize("phrase, hour", [
    ("You should remind me to finish the report at 7 PM", 19),
    ("Set a reminder to finish the report", None),
])
async def test_requested_reminder_uses_exact_time_or_waits_for_review(phrase, hour):
    drafts, _ = await RuleBasedProvider().extract(
        text=phrase, selected_date=REF_NOW.date(), reference_now=REF_NOW,
        timezone_name="UTC", default_reminder_minutes=15,
    )
    draft, = drafts
    assert draft.title == "Finish the report"
    assert draft.reminder_requested
    assert draft.suggested_remind_at == (REF_NOW.replace(hour=hour, minute=0) if hour else None)
