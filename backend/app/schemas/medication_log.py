"""Pydantic schemas for medication adherence logs and reports."""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class MedicationLogStatus(StrEnum):
    """Allowed statuses for a user's recorded medication activity."""

    TAKEN = "Taken"
    MISSED = "Missed"
    SKIPPED = "Skipped"


class MedicationLogCreateRequest(BaseModel):
    """Record a Taken, Missed, or Skipped medication activity."""

    model_config = ConfigDict(extra="forbid")

    medicine_id: str
    family_profile_id: str | None = None
    reminder_id: str | None = None
    scheduled_at: datetime | None = None
    recorded_at: datetime | None = None
    status: MedicationLogStatus
    note: str | None = Field(default=None, max_length=500)


class MedicationLogUpdateRequest(BaseModel):
    """Explicitly correct an existing medication log entry."""

    model_config = ConfigDict(extra="forbid")

    status: MedicationLogStatus | None = None
    recorded_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


class MedicationLogResponse(BaseModel):
    """Public representation of a medication adherence log entry."""

    id: str
    owner_user_id: str
    medicine_id: str
    family_profile_id: str | None = None
    reminder_id: str | None = None
    scheduled_at: datetime | None = None
    recorded_at: datetime
    status: MedicationLogStatus
    note: str | None = None
    auto_marked_missed: bool = False
    safety_note: str = (
        "Never take a double or extra dose to make up for a missed dose "
        "without consulting your doctor or pharmacist."
    )
    created_at: datetime
    updated_at: datetime


class AdherenceSummaryResponse(BaseModel):
    """Overall adherence summary for the authenticated user."""

    start_date: date | None = None
    end_date: date | None = None
    total_scheduled_occurrences: int
    taken_count: int
    missed_count: int
    skipped_count: int
    recorded_or_finalized_count: int
    adherence_percentage: float | None = None
    denominator_note: str = (
        "Adherence percentage = (Taken / (Taken + Missed + Skipped)) * 100. "
        "Future occurrences and duplicate logs are excluded; missing logs are not "
        "treated as proof of missed medication."
    )


class WeeklyAdherencePoint(BaseModel):
    """Single week bucket in a weekly adherence trend report."""

    week_start: date
    week_end: date
    taken_count: int
    missed_count: int
    skipped_count: int
    total_recorded: int
    adherence_percentage: float | None = None


class WeeklyAdherenceResponse(BaseModel):
    """Multi-week adherence trend for the authenticated user."""

    weeks: int
    data: list[WeeklyAdherencePoint]
    denominator_note: str = (
        "Weekly adherence = (Taken / (Taken + Missed + Skipped)) * 100 per week. "
        "Weeks with no recorded or finalized occurrences report null instead of 0%."
    )


class MedicineAdherenceResponse(BaseModel):
    """Medicine-specific adherence summary."""

    medicine_id: str
    medicine_name: str
    start_date: date | None = None
    end_date: date | None = None
    total_scheduled_occurrences: int
    taken_count: int
    missed_count: int
    skipped_count: int
    recorded_or_finalized_count: int
    adherence_percentage: float | None = None
    denominator_note: str = (
        "Adherence percentage = (Taken / (Taken + Missed + Skipped)) * 100. "
        "Future occurrences and duplicate logs are excluded."
    )
