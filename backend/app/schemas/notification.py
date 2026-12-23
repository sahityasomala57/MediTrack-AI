"""Pydantic schemas for persisted in-app reminder notifications."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class NotificationChannel(StrEnum):
    """Notification delivery channel (push channels prepared for future stages)."""

    IN_APP = "in_app"
    BROWSER_PUSH = "browser_push"
    MOBILE_PUSH = "mobile_push"


class NotificationResponse(BaseModel):
    """Public representation of a persisted notification record."""

    id: str
    owner_user_id: str
    reminder_id: str
    medicine_id: str
    family_profile_id: str | None = None
    title: str
    message: str
    channel: NotificationChannel = NotificationChannel.IN_APP
    scheduled_at: datetime
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


class UnreadCountResponse(BaseModel):
    """Count of unread in-app notifications for the authenticated user."""

    unread_count: int


class NotificationGenerateResponse(BaseModel):
    """Summary returned when due reminder notifications are generated."""

    generated_count: int
    checked_at_utc: datetime
    notifications: list[NotificationResponse]
