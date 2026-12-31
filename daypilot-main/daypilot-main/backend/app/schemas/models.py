"""Shared Pydantic wire schemas matching DayPilot PRD Section 8 exactly."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

from app.core.time_utils import format_utc_rfc3339, parse_rfc3339, validate_iana_timezone

T = TypeVar("T")

Priority = Literal["low", "medium", "high"]
TaskStatus = Literal["pending", "completed"]
Channel = Literal["in_app", "telegram"]
ReminderStatus = Literal["pending", "processing", "sent", "failed", "cancelled"]
ProviderName = Literal["gemini", "rule_based"]


def _serialize_utc(dt: datetime) -> str:
    return format_utc_rfc3339(dt)


# Accepts RFC 3339 string/datetime with explicit timezone offset; always outputs UTC 'Z'.
UtcInstant = Annotated[
    datetime,
    PlainSerializer(_serialize_utc, return_type=str, when_used="json"),
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class PaginationMeta(BaseModel):
    limit: int
    offset: int
    total: int


class DataEnvelope(BaseModel, Generic[T]):
    data: T


class ListEnvelope(BaseModel, Generic[T]):
    data: list[T]
    meta: PaginationMeta


class ErrorDetail(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    readiness: dict[str, str] | None = None


# --- Profile ---


class Profile(BaseModel):
    id: UUID
    display_name: str | None
    timezone: str
    voice_language: str
    default_reminder_minutes: int
    in_app_enabled: bool
    browser_notifications_enabled: bool
    created_at: UtcInstant
    updated_at: UtcInstant


class ProfilePatch(_StrictModel):
    display_name: str | None = Field(default=None, max_length=80)
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    voice_language: str | None = Field(default=None, min_length=2, max_length=35)
    default_reminder_minutes: int | None = Field(default=None, ge=0, le=1440)
    in_app_enabled: bool | None = None
    browser_notifications_enabled: bool | None = None

    @field_validator("display_name")
    @classmethod
    def _clean_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) > 80:
            raise ValueError("Display name must be at most 80 characters.")
        return trimmed or None

    @field_validator("timezone")
    @classmethod
    def _validate_tz(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Timezone cannot be null.")
        return validate_iana_timezone(value)

    @field_validator("voice_language")
    @classmethod
    def _validate_lang(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Voice language cannot be null.")
        cleaned = value.strip()
        if not cleaned or len(cleaned) < 2:
            raise ValueError("Voice language must be a valid BCP 47 tag.")
        return cleaned

    @model_validator(mode="after")
    def _reject_null_non_nullable(self) -> ProfilePatch:
        for field_name in ("default_reminder_minutes", "in_app_enabled", "browser_notifications_enabled"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


# --- Reminders ---


class ReminderInput(_StrictModel):
    remind_at: UtcInstant
    channel: Channel

    @field_validator("remind_at", mode="before")
    @classmethod
    def _parse_remind_at(cls, value: object) -> datetime:
        return parse_rfc3339(value)  # type: ignore[arg-type]


class Reminder(BaseModel):
    id: UUID
    task_id: UUID
    task_title: str
    remind_at: UtcInstant
    channel: Channel
    status: ReminderStatus
    attempt_count: int
    sent_at: UtcInstant | None
    created_at: UtcInstant
    updated_at: UtcInstant


class ReminderCreate(_StrictModel):
    task_id: UUID
    remind_at: UtcInstant
    channel: Channel

    @field_validator("remind_at", mode="before")
    @classmethod
    def _parse_remind_at(cls, value: object) -> datetime:
        return parse_rfc3339(value)  # type: ignore[arg-type]


class ReminderPatch(_StrictModel):
    remind_at: UtcInstant | None = None
    channel: Channel | None = None
    status: Literal["cancelled"] | None = None

    @field_validator("remind_at", mode="before")
    @classmethod
    def _parse_remind_at(cls, value: object) -> datetime | None:
        if value is None:
            return None
        return parse_rfc3339(value)  # type: ignore[arg-type]

    @model_validator(mode="after")
    def _reject_nulls_and_empty(self) -> ReminderPatch:
        for field_name in ("remind_at", "channel", "status"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update.")
        return self


class ReminderSnoozeRequest(_StrictModel):
    remind_at: UtcInstant

    @field_validator("remind_at", mode="before")
    @classmethod
    def _parse_remind_at(cls, value: object) -> datetime:
        return parse_rfc3339(value)  # type: ignore[arg-type]


# --- Tasks ---


class Task(BaseModel):
    id: UUID
    title: str
    description: str | None
    plan_date: date
    category: str | None
    priority: Priority | None
    scheduled_at: UtcInstant | None
    due_at: UtcInstant | None
    estimated_duration_minutes: int | None
    status: TaskStatus
    completed_at: UtcInstant | None
    created_at: UtcInstant
    updated_at: UtcInstant


class TaskCreate(_StrictModel):
    title: str = Field(min_length=1, max_length=160)
    plan_date: date
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=40)
    priority: Priority | None = None
    scheduled_at: UtcInstant | None = None
    due_at: UtcInstant | None = None
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    reminders: list[ReminderInput] | None = Field(default=None, max_length=10)

    @field_validator("title")
    @classmethod
    def _trim_title(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Title cannot be empty.")
        if len(trimmed) > 160:
            raise ValueError("Title must be at most 160 characters.")
        return trimmed

    @field_validator("description")
    @classmethod
    def _trim_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) > 2000:
            raise ValueError("Description must be at most 2000 characters.")
        return trimmed or None

    @field_validator("category")
    @classmethod
    def _trim_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) > 40:
            raise ValueError("Category must be at most 40 characters.")
        return trimmed or None

    @field_validator("scheduled_at", "due_at", mode="before")
    @classmethod
    def _parse_optional_instant(cls, value: object) -> datetime | None:
        if value is None:
            return None
        return parse_rfc3339(value)  # type: ignore[arg-type]


class TaskBulkCreateRequest(_StrictModel):
    tasks: list[TaskCreate] = Field(min_length=1, max_length=30)


class TaskPatch(_StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    plan_date: date | None = None
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=40)
    priority: Priority | None = None
    scheduled_at: UtcInstant | None = None
    due_at: UtcInstant | None = None
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    reminders: list[ReminderInput] | None = Field(default=None, max_length=10)
    status: TaskStatus | None = None

    @field_validator("title")
    @classmethod
    def _trim_title(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Title cannot be null.")
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Title cannot be empty.")
        if len(trimmed) > 160:
            raise ValueError("Title must be at most 160 characters.")
        return trimmed

    @field_validator("description")
    @classmethod
    def _trim_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) > 2000:
            raise ValueError("Description must be at most 2000 characters.")
        return trimmed or None

    @field_validator("category")
    @classmethod
    def _trim_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if len(trimmed) > 40:
            raise ValueError("Category must be at most 40 characters.")
        return trimmed or None

    @field_validator("scheduled_at", "due_at", mode="before")
    @classmethod
    def _parse_optional_instant(cls, value: object) -> datetime | None:
        if value is None:
            return None
        return parse_rfc3339(value)  # type: ignore[arg-type]

    @model_validator(mode="after")
    def _reject_null_non_nullable(self) -> TaskPatch:
        for field_name in ("plan_date", "status"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if "reminders" in self.model_fields_set and self.reminders is None:
            raise ValueError("reminders cannot be null; pass an empty array [] to clear reminders.")
        return self


# --- AI Extraction ---


class ExtractionRequest(_StrictModel):
    text: str = Field(min_length=1, max_length=4000)
    selected_date: date | None = None

    @field_validator("text")
    @classmethod
    def _trim_text(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Text cannot be empty.")
        if len(trimmed) > 4000:
            raise ValueError("Text must be at most 4000 characters.")
        return trimmed


class EditIntent(_StrictModel):
    """A spoken reference, never a database ID or permission to write."""

    source_date: date
    source_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    source_title: str | None = Field(default=None, max_length=160)
    changes: list[Literal[
        "title", "description", "append_notes", "plan_date", "scheduled_at", "due_at",
        "priority", "category", "estimated_duration_minutes",
    ]] = Field(max_length=9)


class DraftTask(BaseModel):
    edit: EditIntent | None = None
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    plan_date: date
    category: str | None = Field(default=None, max_length=40)
    priority: Priority | None = None
    scheduled_at: UtcInstant | None = None
    due_at: UtcInstant | None = None
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    reminder_requested: bool = False
    suggested_remind_at: UtcInstant | None = None
    needs_confirmation: bool = False
    warnings: list[str] = Field(default_factory=list)

    @field_validator("scheduled_at", "due_at", "suggested_remind_at", mode="before")
    @classmethod
    def _parse_optional_instant(cls, value: object) -> datetime | None:
        if value is None or value == "":
            return None
        return parse_rfc3339(value)  # type: ignore[arg-type]


class ExtractionResult(BaseModel):
    tasks: list[DraftTask] = Field(max_length=30)
    provider: ProviderName
    warnings: list[str] = Field(default_factory=list)


# --- Notifications ---


class Notification(BaseModel):
    id: UUID
    task_id: UUID | None
    reminder_id: UUID | None
    title: str
    message: str
    read_at: UtcInstant | None
    created_at: UtcInstant


class NotificationPatch(_StrictModel):
    read: Literal[True]


# --- Dashboard ---


class Dashboard(BaseModel):
    date: date
    total_tasks: int
    completed_tasks: int
    pending_tasks: int
    overdue_count: int
    unread_notifications: int
    tasks: list[Task]
    overdue_tasks: list[Task]
    pending_reminders: list[Reminder] = Field(default_factory=list)
    upcoming_reminders: list[Reminder]
