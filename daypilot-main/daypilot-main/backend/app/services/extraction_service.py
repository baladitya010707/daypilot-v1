"""Extraction orchestration service with rate limiting and honest fallback."""

from __future__ import annotations

import logging
from datetime import date, datetime

from app.core.auth import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.time_utils import today_in_timezone, utc_now
from app.providers.base import ProviderExtractionError, TaskExtractionProvider
from app.providers.gemini import GeminiProvider
from app.providers.rule_based import RuleBasedProvider
from app.repositories.base import AppRepository
from app.schemas.models import ExtractionRequest, ExtractionResult

logger = logging.getLogger(__name__)


class ExtractionService:
    """Coordinates profile timezone lookup, rate limiting, Gemini provider, and rule-based fallback."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: AppRepository,
        rate_limiter: SlidingWindowRateLimiter,
        gemini_provider: TaskExtractionProvider | None = None,
        rule_provider: TaskExtractionProvider | None = None,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._rate_limiter = rate_limiter
        self._rule_provider = rule_provider or RuleBasedProvider()
        if gemini_provider is not None:
            self._gemini_provider: TaskExtractionProvider | None = gemini_provider
        elif settings.gemini_api_key.strip():
            self._gemini_provider = GeminiProvider(
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                timeout_seconds=settings.ai_request_timeout_seconds,
            )
        else:
            self._gemini_provider = None

    async def extract_tasks(
        self,
        user: AuthenticatedUser,
        request: ExtractionRequest,
        *,
        reference_now: datetime | None = None,
    ) -> ExtractionResult:
        allowed, retry_after = self._rate_limiter.check_and_record(str(user.user_id))
        if not allowed:
            raise ApiError(
                status_code=429,
                code="RATE_LIMITED",
                message="Too many extraction requests. Please wait a moment and try again.",
                headers={"Retry-After": str(retry_after)},
            )

        profile = await self._repo.get_or_create_profile(user)
        tz_name = str(profile.get("timezone") or "UTC")
        lead_minutes = int(profile.get("default_reminder_minutes", 15))
        now = reference_now or utc_now()
        selected_date: date = request.selected_date or today_in_timezone(tz_name, now)

        mode = self._settings.ai_provider
        should_try_gemini = mode in ("auto", "gemini") and self._gemini_provider is not None

        if should_try_gemini and self._gemini_provider is not None:
            try:
                drafts, warnings = await self._gemini_provider.extract(
                    text=request.text,
                    reference_now=now,
                    selected_date=selected_date,
                    timezone_name=tz_name,
                    default_reminder_minutes=lead_minutes,
                )
                return ExtractionResult(
                    tasks=drafts,
                    provider="gemini",
                    warnings=warnings,
                )
            except ProviderExtractionError as exc:
                logger.info("Falling back to rule_based extraction: %s", exc.code)
                drafts, fb_warnings = await self._rule_provider.extract(
                    text=request.text,
                    reference_now=now,
                    selected_date=selected_date,
                    timezone_name=tz_name,
                    default_reminder_minutes=lead_minutes,
                )
                return ExtractionResult(
                    tasks=drafts,
                    provider="rule_based",
                    warnings=[
                        f"{exc.user_message} Used limited local parser instead — please review every task carefully.",
                        *fb_warnings,
                    ],
                )

        # Rule-based path (explicitly selected or Gemini key absent)
        drafts, rb_warnings = await self._rule_provider.extract(
            text=request.text,
            reference_now=now,
            selected_date=selected_date,
            timezone_name=tz_name,
            default_reminder_minutes=lead_minutes,
        )
        warnings = list(rb_warnings)
        if mode == "gemini" and self._gemini_provider is None:
            warnings.insert(
                0,
                "Gemini API key is not configured. Used limited local parser instead — please review carefully.",
            )
        elif mode == "auto" and self._gemini_provider is None:
            warnings.insert(
                0,
                "AI extraction is not configured; used limited local parser. Please review all drafts before saving.",
            )

        return ExtractionResult(
            tasks=drafts,
            provider="rule_based",
            warnings=warnings,
        )
