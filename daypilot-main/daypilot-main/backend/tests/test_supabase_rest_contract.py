"""Tests verifying SupabasePostgREST user-scoped headers, error mapping, and OpenAPI contract sync."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.time_utils import utc_now
from app.main import app
from app.repositories.supabase_rest import SupabaseRestRepository
from tests.conftest import USER_A


async def test_supabase_rest_forwards_user_jwt_never_service_role(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        app_env="test",
        supabase_url="https://proj.supabase.co",
        supabase_publishable_key="anon-pub-key",
        supabase_service_role_key="NEVER-SEND-THIS-SERVICE-KEY",
    )
    repo = SupabaseRestRepository(settings)
    user = AuthenticatedUser(user_id=USER_A, access_token="user-jwt-token-xyz")
    captured: dict = {}

    async def fake_request(self, method, url, headers=None, params=None, json=None):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = dict(headers or {})
        captured["params"] = params
        return httpx.Response(
            200,
            json=[],
            headers={"Content-Range": "*/0"},
        )

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    rows, total = await repo.list_tasks(user, now=utc_now())
    assert rows == [] and total == 0
    assert captured["headers"]["apikey"] == "anon-pub-key"
    assert captured["headers"]["Authorization"] == "Bearer user-jwt-token-xyz"
    assert "NEVER-SEND-THIS-SERVICE-KEY" not in str(captured["headers"])


@pytest.mark.parametrize(
    ("http_status", "pg_code", "expected_status", "expected_code"),
    [
        (400, "DP409", 409, "CONFLICT"),
        (400, "DP404", 404, "NOT_FOUND"),
        (400, "22023", 422, "VALIDATION_ERROR"),
        (403, "42501", 403, "FORBIDDEN"),
        (401, "PGRST301", 401, "UNAUTHENTICATED"),
    ],
)
def test_pg_error_mapping(http_status: int, pg_code: str, expected_status: int, expected_code: str) -> None:
    settings = Settings(app_env="test", supabase_url="https://proj.supabase.co", supabase_publishable_key="pub")
    repo = SupabaseRestRepository(settings)
    resp = httpx.Response(http_status, json={"code": pg_code, "message": "err"})
    err = repo._map_pg_error(resp)
    assert isinstance(err, ApiError)
    assert err.status_code == expected_status
    assert err.code == expected_code


def test_openapi_export_matches_app_and_prd_routes() -> None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    openapi_path = repo_root / "contracts" / "openapi.json"
    assert openapi_path.exists(), "contracts/openapi.json must be exported"
    saved = json.loads(openapi_path.read_text(encoding="utf-8"))
    live = app.openapi()
    assert saved == live, "contracts/openapi.json is out of sync — re-run backend/export_openapi.py"

    paths = saved["paths"]
    expected = {
        "/api/v1/health": {"get"},
        "/api/v1/profile": {"get", "patch"},
        "/api/v1/ai/extract-tasks": {"post"},
        "/api/v1/tasks": {"get", "post"},
        "/api/v1/tasks/bulk": {"post"},
        "/api/v1/tasks/{task_id}": {"get", "patch", "delete"},
        "/api/v1/dashboard": {"get"},
        "/api/v1/reminders": {"get", "post"},
        "/api/v1/reminders/{reminder_id}": {"patch", "delete"},
        "/api/v1/reminders/{reminder_id}/snooze": {"post"},
        "/api/v1/notifications": {"get"},
        "/api/v1/notifications/{notification_id}": {"patch"},
    }
    for path, methods in expected.items():
        assert path in paths, f"Missing route {path}"
        assert methods.issubset(set(paths[path].keys())), f"Missing methods for {path}"
