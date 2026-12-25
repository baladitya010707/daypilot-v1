"""FastAPI dependency wiring for repositories and services."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.repositories.base import AppRepository
from app.repositories.supabase_rest import SupabaseRestRepository
from app.services.dashboard_service import DashboardService
from app.services.extraction_service import ExtractionService
from app.services.notification_service import NotificationService
from app.services.profile_service import ProfileService
from app.services.reminder_service import ReminderService
from app.services.task_service import TaskService


@lru_cache(maxsize=1)
def get_extraction_rate_limiter() -> SlidingWindowRateLimiter:
    settings = get_settings()
    return SlidingWindowRateLimiter(max_requests=settings.ai_rate_limit_per_minute, window_seconds=60.0)


def get_repository(request: Request, settings: Settings = Depends(get_settings)) -> AppRepository:
    return SupabaseRestRepository(settings=settings, client=getattr(request.app.state, "db_client", None))


def get_profile_service(repo: AppRepository = Depends(get_repository)) -> ProfileService:
    return ProfileService(repo=repo)


def get_task_service(
    repo: AppRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> TaskService:
    return TaskService(repo=repo, settings=settings)


def get_dashboard_service(repo: AppRepository = Depends(get_repository)) -> DashboardService:
    return DashboardService(repo=repo)


def get_reminder_service(
    repo: AppRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ReminderService:
    return ReminderService(repo=repo, settings=settings)


def get_notification_service(repo: AppRepository = Depends(get_repository)) -> NotificationService:
    return NotificationService(repo=repo)


def get_extraction_service(
    settings: Settings = Depends(get_settings),
    repo: AppRepository = Depends(get_repository),
    rate_limiter: SlidingWindowRateLimiter = Depends(get_extraction_rate_limiter),
) -> ExtractionService:
    return ExtractionService(settings=settings, repo=repo, rate_limiter=rate_limiter)
