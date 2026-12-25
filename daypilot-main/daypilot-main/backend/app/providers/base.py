"""Task extraction provider interface and shared errors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

from app.schemas.models import DraftTask


class ProviderExtractionError(Exception):
    """Sanitized error raised when an AI provider cannot produce valid drafts."""

    def __init__(self, user_message: str, *, code: str = "PROVIDER_UNAVAILABLE") -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code


class TaskExtractionProvider(ABC):
    """Pure extraction interface. Implementations MUST NOT write to any database or execute actions."""

    name: str

    @abstractmethod
    async def extract(
        self,
        *,
        text: str,
        reference_now: datetime,
        selected_date: date,
        timezone_name: str,
        default_reminder_minutes: int,
    ) -> tuple[list[DraftTask], list[str]]:
        """Return (draft_tasks, top_level_warnings)."""
