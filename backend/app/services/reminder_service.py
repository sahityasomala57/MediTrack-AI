"""Timezone-aware medication reminder scheduling and CRUD service."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import ASCENDING, ReturnDocument

from app.database import get_collection
from app.schemas.reminder import (
    RecurrenceType,
    ReminderCreateRequest,
    ReminderResponse,
    ReminderUpdateRequest,
    ScheduledOccurrenceResponse,
)


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize a datetime from MongoDB or input to timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_object_id(value: str, label: str = "id") -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


async def verify_medicine_ownership(
    owner_user_id: str,
    medicine_id: str,
) -> dict[str, Any]:
    med_oid = parse_object_id(medicine_id, label="medicine_id")
    doc = await get_collection("medicines").find_one(
        {"_id": med_oid, "owner_user_id": owner_user_id},
        {"_id": 1, "name": 1, "family_profile_id": 1},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )
    return doc


async def verify_family_profile_ownership(
    owner_user_id: str,
    family_profile_id: str | None,
) -> None:
    if family_profile_id is None or not family_profile_id.strip():
        return
    profile_oid = parse_object_id(family_profile_id.strip(), label="family_profile_id")
    exists = await get_collection("family_profiles").find_one(
        {"_id": profile_oid, "owner_user_id": owner_user_id},
        {"_id": 1},
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )


def generate_occurrences_for_reminder(
    doc: dict[str, Any],
    window_start_utc: datetime,
    window_end_utc: datetime,
) -> list[datetime]:
    """Return sorted UTC occurrence datetimes falling within [window_start_utc, window_end_utc]."""
    start_utc = ensure_utc(window_start_utc)
    end_utc = ensure_utc(window_end_utc)
    assert start_utc is not None and end_utc is not None

    if end_utc < start_utc:
        return []

    tz = ZoneInfo(doc.get("timezone", "UTC"))
    hour_str, minute_str = doc["reminder_time"].split(":")
    rem_time = time(hour=int(hour_str), minute=int(minute_str))

    sched_start = date.fromisoformat(doc["start_date"])
    sched_end = (
        date.fromisoformat(doc["end_date"])
        if doc.get("end_date")
        else None
    )
    recurrence = RecurrenceType(doc.get("recurrence_type", RecurrenceType.DAILY))
    weekdays = set(doc.get("weekdays", []))

    # Expand search bounds by 1 day in the reminder's timezone to prevent boundary misses
    local_start_date = max(
        sched_start,
        start_utc.astimezone(tz).date() - timedelta(days=1),
    )
    local_end_date = end_utc.astimezone(tz).date() + timedelta(days=1)
    if sched_end is not None:
        local_end_date = min(local_end_date, sched_end)

    occurrences: list[datetime] = []
    current_date = local_start_date
    while current_date <= local_end_date:
        matches = False
        if recurrence == RecurrenceType.DAILY:
            matches = True
        elif recurrence in (RecurrenceType.WEEKLY, RecurrenceType.CUSTOM_WEEKDAYS):
            matches = current_date.weekday() in weekdays
        elif recurrence == RecurrenceType.ONCE:
            matches = current_date == sched_start

        if matches:
            local_dt = datetime.combine(current_date, rem_time, tzinfo=tz)
            occ_utc = local_dt.astimezone(UTC)
            if start_utc <= occ_utc <= end_utc:
                occurrences.append(occ_utc)

        if recurrence == RecurrenceType.ONCE and current_date >= sched_start:
            break
        current_date += timedelta(days=1)

    occurrences.sort()
    return occurrences


def _compute_next_occurrence(doc: dict[str, Any]) -> datetime | None:
    if not doc.get("is_active", True):
        return None
    now = datetime.now(UTC)
    horizon = now + timedelta(days=35)
    occs = generate_occurrences_for_reminder(doc, now, horizon)
    return occs[0] if occs else None


def _serialize_reminder(doc: dict[str, Any]) -> ReminderResponse:
    return ReminderResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        medicine_id=doc["medicine_id"],
        family_profile_id=doc.get("family_profile_id"),
        title=doc["title"],
        reminder_time=doc["reminder_time"],
        timezone=doc["timezone"],
        recurrence_type=RecurrenceType(doc["recurrence_type"]),
        weekdays=list(doc.get("weekdays", [])),
        start_date=date.fromisoformat(doc["start_date"]),
        end_date=(
            date.fromisoformat(doc["end_date"])
            if doc.get("end_date")
            else None
        ),
        is_active=bool(doc.get("is_active", True)),
        next_occurrence_utc=_compute_next_occurrence(doc),
        created_at=ensure_utc(doc["created_at"]) or datetime.now(UTC),
        updated_at=ensure_utc(doc["updated_at"]) or datetime.now(UTC),
    )


async def create_reminder(
    owner_user_id: str,
    payload: ReminderCreateRequest,
) -> ReminderResponse:
    """Create a reminder for a medicine owned by the authenticated user."""
    await verify_medicine_ownership(owner_user_id, payload.medicine_id)
    await verify_family_profile_ownership(owner_user_id, payload.family_profile_id)

    now = datetime.now(UTC)
    document: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "medicine_id": payload.medicine_id,
        "family_profile_id": (
            payload.family_profile_id.strip()
            if payload.family_profile_id and payload.family_profile_id.strip()
            else None
        ),
        "title": payload.title,
        "reminder_time": payload.reminder_time,
        "timezone": payload.timezone,
        "recurrence_type": payload.recurrence_type.value,
        "weekdays": payload.weekdays if payload.recurrence_type in (RecurrenceType.WEEKLY, RecurrenceType.CUSTOM_WEEKDAYS) else [],
        "start_date": payload.start_date.isoformat(),
        "end_date": payload.end_date.isoformat() if payload.end_date else None,
        "is_active": payload.is_active,
        "created_at": now,
        "updated_at": now,
    }

    result = await get_collection("reminders").insert_one(document)
    document["_id"] = result.inserted_id
    return _serialize_reminder(document)


async def list_reminders(
    owner_user_id: str,
    medicine_id: str | None = None,
    family_profile_id: str | None = None,
    is_active: bool | None = None,
) -> list[ReminderResponse]:
    """List reminders for the authenticated user with optional filters."""
    query: dict[str, Any] = {"owner_user_id": owner_user_id}

    if medicine_id is not None and medicine_id.strip():
        await verify_medicine_ownership(owner_user_id, medicine_id.strip())
        query["medicine_id"] = medicine_id.strip()

    if family_profile_id is not None and family_profile_id.strip():
        await verify_family_profile_ownership(owner_user_id, family_profile_id.strip())
        query["family_profile_id"] = family_profile_id.strip()

    if is_active is not None:
        query["is_active"] = is_active

    cursor = get_collection("reminders").find(query).sort("reminder_time", ASCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_reminder(doc) for doc in docs]


async def get_reminder(owner_user_id: str, reminder_id: str) -> ReminderResponse:
    """Retrieve a single reminder after verifying ownership."""
    oid = parse_object_id(reminder_id, label="reminder_id")
    doc = await get_collection("reminders").find_one(
        {"_id": oid, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )
    return _serialize_reminder(doc)


async def update_reminder(
    owner_user_id: str,
    reminder_id: str,
    payload: ReminderUpdateRequest,
) -> ReminderResponse:
    """Update reminder details while validating ownership and recurrence rules."""
    oid = parse_object_id(reminder_id, label="reminder_id")
    collection = get_collection("reminders")

    existing = await collection.find_one({"_id": oid, "owner_user_id": owner_user_id})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )

    updates = payload.model_dump(exclude_unset=True)

    if "family_profile_id" in updates:
        await verify_family_profile_ownership(owner_user_id, updates["family_profile_id"])
        if updates["family_profile_id"] is not None:
            updates["family_profile_id"] = updates["family_profile_id"].strip() or None

    eff_start = updates.get("start_date", date.fromisoformat(existing["start_date"]))
    eff_end = updates.get(
        "end_date",
        date.fromisoformat(existing["end_date"]) if existing.get("end_date") else None,
    )
    eff_recurrence = updates.get(
        "recurrence_type",
        RecurrenceType(existing["recurrence_type"]),
    )
    eff_weekdays = updates.get("weekdays", existing.get("weekdays", []))

    if eff_end is not None and eff_end < eff_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="End date cannot be earlier than start date.",
        )
    if eff_recurrence in (RecurrenceType.WEEKLY, RecurrenceType.CUSTOM_WEEKDAYS) and not eff_weekdays:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one weekday is required for weekly or custom_weekdays reminders.",
        )

    if "start_date" in updates:
        updates["start_date"] = updates["start_date"].isoformat()
    if "end_date" in updates:
        updates["end_date"] = updates["end_date"].isoformat() if updates["end_date"] else None
    if "recurrence_type" in updates:
        updates["recurrence_type"] = updates["recurrence_type"].value

    updates["updated_at"] = datetime.now(UTC)

    updated = await collection.find_one_and_update(
        {"_id": oid, "owner_user_id": owner_user_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    assert updated is not None
    return _serialize_reminder(updated)


async def update_reminder_status(
    owner_user_id: str,
    reminder_id: str,
    is_active: bool,
) -> ReminderResponse:
    """Activate or deactivate an owned reminder."""
    oid = parse_object_id(reminder_id, label="reminder_id")
    updated = await get_collection("reminders").find_one_and_update(
        {"_id": oid, "owner_user_id": owner_user_id},
        {"$set": {"is_active": is_active, "updated_at": datetime.now(UTC)}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )
    return _serialize_reminder(updated)


async def delete_reminder(owner_user_id: str, reminder_id: str) -> None:
    """Delete an owned reminder."""
    oid = parse_object_id(reminder_id, label="reminder_id")
    result = await get_collection("reminders").delete_one(
        {"_id": oid, "owner_user_id": owner_user_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found.",
        )


def _validate_tz_param(tz_name: str | None) -> ZoneInfo:
    if not tz_name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(tz_name.strip())
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid timezone: '{tz_name}'.",
        ) from exc


async def get_today_reminders(
    owner_user_id: str,
    tz_name: str | None = None,
    reference_time_utc: datetime | None = None,
) -> list[ScheduledOccurrenceResponse]:
    """Return today's scheduled active reminders in the requested timezone."""
    tz = _validate_tz_param(tz_name)
    now_utc = ensure_utc(reference_time_utc) or datetime.now(UTC)
    local_today = now_utc.astimezone(tz).date()

    day_start_utc = datetime.combine(local_today, time.min, tzinfo=tz).astimezone(UTC)
    day_end_utc = datetime.combine(local_today, time.max, tzinfo=tz).astimezone(UTC)

    docs = await get_collection("reminders").find(
        {"owner_user_id": owner_user_id, "is_active": True},
    ).to_list(length=None)

    results: list[ScheduledOccurrenceResponse] = []
    for doc in docs:
        rem_tz = ZoneInfo(doc.get("timezone", "UTC"))
        for occ_utc in generate_occurrences_for_reminder(doc, day_start_utc, day_end_utc):
            results.append(
                ScheduledOccurrenceResponse(
                    reminder_id=str(doc["_id"]),
                    medicine_id=doc["medicine_id"],
                    family_profile_id=doc.get("family_profile_id"),
                    title=doc["title"],
                    reminder_time=doc["reminder_time"],
                    timezone=doc["timezone"],
                    recurrence_type=RecurrenceType(doc["recurrence_type"]),
                    scheduled_at_utc=occ_utc,
                    scheduled_local=occ_utc.astimezone(rem_tz).isoformat(),
                )
            )
    results.sort(key=lambda item: item.scheduled_at_utc)
    return results


async def get_upcoming_reminders(
    owner_user_id: str,
    days: int = 7,
    tz_name: str | None = None,
    reference_time_utc: datetime | None = None,
) -> list[ScheduledOccurrenceResponse]:
    """Return upcoming scheduled active reminders within [now, now + days]."""
    _validate_tz_param(tz_name)
    now_utc = ensure_utc(reference_time_utc) or datetime.now(UTC)
    end_utc = now_utc + timedelta(days=days)

    docs = await get_collection("reminders").find(
        {"owner_user_id": owner_user_id, "is_active": True},
    ).to_list(length=None)

    results: list[ScheduledOccurrenceResponse] = []
    for doc in docs:
        rem_tz = ZoneInfo(doc.get("timezone", "UTC"))
        for occ_utc in generate_occurrences_for_reminder(doc, now_utc, end_utc):
            results.append(
                ScheduledOccurrenceResponse(
                    reminder_id=str(doc["_id"]),
                    medicine_id=doc["medicine_id"],
                    family_profile_id=doc.get("family_profile_id"),
                    title=doc["title"],
                    reminder_time=doc["reminder_time"],
                    timezone=doc["timezone"],
                    recurrence_type=RecurrenceType(doc["recurrence_type"]),
                    scheduled_at_utc=occ_utc,
                    scheduled_local=occ_utc.astimezone(rem_tz).isoformat(),
                )
            )
    results.sort(key=lambda item: item.scheduled_at_utc)
    return results
