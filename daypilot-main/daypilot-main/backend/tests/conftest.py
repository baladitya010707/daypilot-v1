"""Shared pytest fixtures."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_extraction_rate_limiter, get_repository
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import Settings, get_settings
from app.main import create_app
from tests.fakes import FakeAppRepository, FakeDatabaseState

USER_A = UUID("11111111-1111-1111-1111-111111111111")
USER_B = UUID("22222222-2222-2222-2222-222222222222")


class MutableClock:
    def __init__(self, initial: datetime | None = None) -> None:
        self.now = initial or datetime(2026, 12, 21, 11, 30, 0, tzinfo=timezone.utc)  # 17:00 IST

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_env="test",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="test-pub-key",
        supabase_jwt_secret="super-secret-hs256-key-for-unit-tests-only",
        ai_provider="rule_based",
        ai_rate_limit_per_minute=20,
    )


@pytest.fixture
def db_state() -> FakeDatabaseState:
    return FakeDatabaseState()


@pytest.fixture
def fake_repo(db_state: FakeDatabaseState) -> FakeAppRepository:
    return FakeAppRepository(db_state)


@pytest.fixture
def make_client(test_settings: Settings, fake_repo: FakeAppRepository):
    def _factory(active_user: UUID = USER_A) -> TestClient:
        app = create_app(test_settings)
        limiter = get_extraction_rate_limiter()
        limiter.reset()
        app.dependency_overrides[get_settings] = lambda: test_settings
        app.dependency_overrides[get_repository] = lambda: fake_repo
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=active_user,
            access_token=f"fake-jwt-{active_user}",
            email="test@example.com",
        )
        return TestClient(app)

    return _factory
