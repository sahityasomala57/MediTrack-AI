"""Persisted in-app reminder notification generation and management.

Uses MongoDB unique indexing on (owner_user_id, reminder_id, scheduled_at) so
due notifications are restart-safe and never duplicated. Designed so future
browser_push and mobile_push dispatchers can consume persisted records cleanly.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.database import get_collection
from app.schemas.notification import (
    NotificationChannel,
    NotificationGenerateResponse,
    NotificationResponse,
    UnreadCountResponse,
)
from app.services.reminder_service import (
    ensure_utc,
    generate_occurrences_for_reminder,
    parse_object_id,
)


def _serialize_notification(doc: dict[str, Any]) -> NotificationResponse:
    return NotificationResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        reminder_id=doc["reminder_id"],
        medicine_id=doc["medicine_id"],
        family_profile_id=doc.get("family_profile_id"),
        title=doc["title"],
        message=doc["message"],
        channel=NotificationChannel(doc.get("channel", NotificationChannel.IN_APP)),
        scheduled_at=ensure_utc(doc["scheduled_at"]) or datetime.now(UTC),
        is_read=bool(doc.get("is_read", False)),
        read_at=ensure_utc(doc.get("read_at")),
        created_at=ensure_utc(doc["created_at"]) or datetime.now(UTC),
    )


async def generate_due_notifications(
    owner_user_id: str,
    reference_time_utc: datetime | None = None,
    lookback_hours: int = 24,
) -> NotificationGenerateResponse:
    """Identify due reminder occurrences and persist idempotent notifications."""
    now_utc = ensure_utc(reference_time_utc) or datetime.now(UTC)
    window_start = now_utc - timedelta(hours=lookback_hours)

    reminders_col = get_collection("reminders")
    notifications_col = get_collection("notifications")

    active_reminders = await reminders_col.find(
        {"owner_user_id": owner_user_id, "is_active": True},
    ).to_list(length=None)

    created: list[NotificationResponse] = []
    created_at = datetime.now(UTC)

    for reminder in active_reminders:
        reminder_id = str(reminder["_id"])
        occurrences = generate_occurrences_for_reminder(
            reminder,
            window_start,
            now_utc,
        )
        for occ_utc in occurrences:
            doc: dict[str, Any] = {
                "owner_user_id": owner_user_id,
                "reminder_id": reminder_id,
                "medicine_id": reminder["medicine_id"],
                "family_profile_id": reminder.get("family_profile_id"),
                "title": reminder["title"],
                "message": (
                    f"Scheduled reminder due at {reminder['reminder_time']} "
                    f"({reminder['timezone']})."
                ),
                "channel": NotificationChannel.IN_APP.value,
                "scheduled_at": occ_utc,
                "is_read": False,
                "read_at": None,
                "created_at": created_at,
            }
            try:
                ins = await notifications_col.insert_one(doc)
                doc["_id"] = ins.inserted_id
                created.append(_serialize_notification(doc))
            except DuplicateKeyError:
                # Occurrence already notified — idempotent skip.
                pass

    return NotificationGenerateResponse(
        generated_count=len(created),
        checked_at_utc=now_utc,
        notifications=created,
    )


async def list_notifications(
    owner_user_id: str,
    unread_only: bool = False,
) -> list[NotificationResponse]:
    """List persisted notifications for the authenticated user (newest first)."""
    query: dict[str, Any] = {"owner_user_id": owner_user_id}
    if unread_only:
        query["is_read"] = False

    cursor = get_collection("notifications").find(query).sort(
        "scheduled_at",
        DESCENDING,
    )
    docs = await cursor.to_list(length=None)
    return [_serialize_notification(doc) for doc in docs]


async def mark_notification_read(
    owner_user_id: str,
    notification_id: str,
) -> NotificationResponse:
    """Mark a notification owned by the authenticated user as read."""
    oid = parse_object_id(notification_id, label="notification_id")
    updated = await get_collection("notifications").find_one_and_update(
        {"_id": oid, "owner_user_id": owner_user_id},
        {"$set": {"is_read": True, "read_at": datetime.now(UTC)}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return _serialize_notification(updated)


async def get_unread_count(owner_user_id: str) -> UnreadCountResponse:
    """Return the count of unread notifications for the authenticated user."""
    count = await get_collection("notifications").count_documents(
        {"owner_user_id": owner_user_id, "is_read": False},
    )
    return UnreadCountResponse(unread_count=count)
