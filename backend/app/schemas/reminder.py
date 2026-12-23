"""Pydantic schemas for medication reminders and timezone-aware schedules."""

import re
from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class RecurrenceType(StrEnum):
    """Supported reminder recurrence patterns."""

    DAILY = "daily"
    WEEKLY = "weekly"
    CUSTOM_WEEKDAYS = "custom_weekdays"
    ONCE = "once"


def _validate_timezone(value: str) -> str:
    cleaned = value.strip()
    try:
        ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid IANA timezone: '{cleaned}'.") from exc
    return cleaned


def _validate_time_str(value: str) -> str:
    cleaned = value.strip()
    if not _TIME_RE.match(cleaned):
        raise ValueError("Reminder time must be in 24-hour HH:MM format.")
    return cleaned


def _validate_weekdays(value: list[int] | None) -> list[int]:
    if value is None:
        return []
    unique = sorted(set(value))
    for day in unique:
        if day < 0 or day > 6:
            raise ValueError("Weekdays must be integers between 0 (Monday) and 6 (Sunday).")
    return unique


class ReminderCreateRequest(BaseModel):
    """Input payload for creating a medication reminder."""

    model_config = ConfigDict(extra="forbid")

    medicine_id: str
    family_profile_id: str | None = None
    title: str = Field(..., min_length=2, max_length=150)
    reminder_time: str = Field(..., description="24-hour HH:MM time in the specified timezone")
    timezone: str = Field(default="UTC", description="IANA timezone name, e.g. Asia/Kolkata")
    recurrence_type: RecurrenceType = RecurrenceType.DAILY
    weekdays: list[int] = Field(
        default_factory=list,
        description="Weekdays (0=Monday .. 6=Sunday) for weekly/custom_weekdays schedules",
    )
    start_date: date
    end_date: date | None = None
    is_active: bool = True

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Reminder title must contain at least 2 characters.")
        return cleaned

    @field_validator("reminder_time")
    @classmethod
    def check_time(cls, value: str) -> str:
        return _validate_time_str(value)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        return _validate_timezone(value)

    @field_validator("weekdays")
    @classmethod
    def check_weekdays(cls, value: list[int]) -> list[int]:
        return _validate_weekdays(value)

    @model_validator(mode="after")
    def validate_schedule_rules(self) -> "ReminderCreateRequest":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date cannot be earlier than start date.")
        if self.recurrence_type in (
            RecurrenceType.WEEKLY,
            RecurrenceType.CUSTOM_WEEKDAYS,
        ) and not self.weekdays:
            raise ValueError(
                "At least one weekday (0=Monday..6=Sunday) is required for weekly or custom_weekdays reminders."
            )
        if self.recurrence_type == RecurrenceType.ONCE and self.end_date is not None and self.end_date != self.start_date:
            raise ValueError("One-time reminders cannot span multiple dates.")
        return self


class ReminderUpdateRequest(BaseModel):
    """Input payload for updating an existing reminder."""

    model_config = ConfigDict(extra="forbid")

    family_profile_id: str | None = None
    title: str | None = Field(default=None, min_length=2, max_length=150)
    reminder_time: str | None = None
    timezone: str | None = None
    recurrence_type: RecurrenceType | None = None
    weekdays: list[int] | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_active: bool | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Reminder title must contain at least 2 characters.")
        return cleaned

    @field_validator("reminder_time")
    @classmethod
    def check_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_time_str(value)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_timezone(value)

    @field_validator("weekdays")
    @classmethod
    def check_weekdays(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        return _validate_weekdays(value)


class ReminderStatusUpdateRequest(BaseModel):
    """Activate or deactivate a reminder."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool


class ReminderResponse(BaseModel):
    """Public representation of a reminder schedule."""

    id: str
    owner_user_id: str
    medicine_id: str
    family_profile_id: str | None = None
    title: str
    reminder_time: str
    timezone: str
    recurrence_type: RecurrenceType
    weekdays: list[int]
    start_date: date
    end_date: date | None = None
    is_active: bool
    next_occurrence_utc: datetime | None = None
    safety_note: str = (
        "Reminders are organizational aids only and not a substitute for "
        "professional medical advice."
    )
    created_at: datetime
    updated_at: datetime


class ScheduledOccurrenceResponse(BaseModel):
    """Concrete scheduled reminder occurrence for today/upcoming views."""

    reminder_id: str
    medicine_id: str
    family_profile_id: str | None = None
    title: str
    reminder_time: str
    timezone: str
    recurrence_type: RecurrenceType
    scheduled_at_utc: datetime
    scheduled_local: str
