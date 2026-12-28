"""Timezone-aware medication reminder scheduling, confirmation proposals, and CRUD service."""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import ASCENDING, ReturnDocument

from app.database import get_collection
from app.schemas.profile import DEFAULT_REMINDER_TIMES
from app.schemas.prescription import (
    MedicineReminderProposal,
    PrescriptionCreateRemindersRequest,
    PrescriptionCreateRemindersResponse,
    PrescriptionReminderProposalsResponse,
    ProposedReminderSlot,
    VerificationStatus,
)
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
        {"_id": 1, "name": 1, "family_profile_id": 1, "dosage_strength": 1, "dose_per_administration": 1},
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
        food_instructions=doc.get("food_instructions"),
        additional_instructions=doc.get("additional_instructions"),
        dosage_strength=doc.get("dosage_strength"),
        dose_per_administration=doc.get("dose_per_administration"),
        slot_period=doc.get("slot_period"),
        prescription_id=doc.get("prescription_id"),
        source_type=doc.get("source_type") or ("prescription_confirmed" if doc.get("prescription_id") else "manual"),
        is_active=bool(doc.get("is_active", True)),
        next_occurrence_utc=_compute_next_occurrence(doc),
        created_at=ensure_utc(doc["created_at"]) or datetime.now(UTC),
        updated_at=ensure_utc(doc["updated_at"]) or datetime.now(UTC),
    )


_DURATION_PARSE_RE = re.compile(
    r"(?:(?:for|x)\s*)?(\d+)\s*(day|days|wk|wks|week|weeks|mo|month|months)",
    re.IGNORECASE,
)


def _is_positive_dose_value(value: str | None) -> bool:
    """Return True when a per-slot dose string indicates an active dose (not blank/0/none)."""
    cleaned = (value or "").strip().lower()
    return bool(cleaned and cleaned not in ("0", "none", "nil", "-", "no", "false"))


def _resolve_schedule_slots(
    frequency_pattern: str | None,
    frequency: str | None,
    *,
    morning_dose: str | None = None,
    afternoon_dose: str | None = None,
    evening_dose: str | None = None,
    bedtime_dose: str | None = None,
) -> list[tuple[str, str]]:
    """Map an explicitly confirmed frequency/pattern or explicit dose slots into ordered (slot_key, label) pairs.

    Returns an empty list when frequency is missing, PRN ('as needed'), or ambiguous,
    and NEVER invents a frequency solely from food instructions or dose units.
    """
    resolved_slots: list[tuple[str, str]] = []
    candidates = [c.strip() for c in (frequency_pattern, frequency) if c and c.strip()]
    for raw in candidates:
        compact = re.sub(r"\s+", "", raw.lower())
        if re.match(r"^(?:1/2|[01])-(?:1/2|[01])-(?:1/2|[01])$", compact):
            m_val, a_val, e_val = compact.split("-")
            if m_val != "0":
                resolved_slots.append(("morning", "Morning"))
            if a_val != "0":
                resolved_slots.append(("afternoon", "Afternoon"))
            if e_val != "0":
                resolved_slots.append(("evening", "Evening"))
            break
        if re.match(r"^(?:1/2|[01])-(?:1/2|[01])-(?:1/2|[01])-(?:1/2|[01])$", compact):
            m_val, a_val, e_val, b_val = compact.split("-")
            if m_val != "0":
                resolved_slots.append(("morning", "Morning"))
            if a_val != "0":
                resolved_slots.append(("afternoon", "Afternoon"))
            if e_val != "0":
                resolved_slots.append(("evening", "Evening"))
            if b_val != "0":
                resolved_slots.append(("bedtime", "Bedtime"))
            break

    if not resolved_slots:
        freq_low = (frequency or "").strip().lower()
        if freq_low and "as needed" not in freq_low and not re.search(r"\bprn\b", freq_low):
            if any(k in freq_low for k in ("four times", "4 times", "4x daily", "4x a day", "every 6 hour", "every 6 hr")) or re.search(r"\bqid\b", freq_low):
                resolved_slots = [
                    ("morning", "Morning"),
                    ("afternoon", "Afternoon"),
                    ("evening", "Evening"),
                    ("bedtime", "Bedtime"),
                ]
            elif any(k in freq_low for k in ("three times", "3 times", "3x daily", "3x a day", "thrice", "every 8 hour", "every 8 hr")) or re.search(r"\b(tds|tid)\b", freq_low):
                resolved_slots = [
                    ("morning", "Morning"),
                    ("afternoon", "Afternoon"),
                    ("evening", "Evening"),
                ]
            elif any(k in freq_low for k in ("twice", "2 times", "2x daily", "2x a day", "every 12 hour", "every 12 hr")) or re.search(r"\b(bd|bid)\b", freq_low):
                resolved_slots = [
                    ("morning", "Morning"),
                    ("evening", "Evening"),
                ]
            elif (
                any(k in freq_low for k in ("once daily", "once a day", "1x daily", "1x a day", "every 24 hour", "every day", "every morning", "every afternoon", "every evening", "every night"))
                or re.search(r"\b(od|qd|daily)\b", freq_low)
            ):
                if "afternoon" in freq_low or "midday" in freq_low or "noon" in freq_low:
                    resolved_slots = [("afternoon", "Afternoon")]
                elif "evening" in freq_low:
                    resolved_slots = [("evening", "Evening")]
                elif "bedtime" in freq_low or "night" in freq_low:
                    resolved_slots = [("bedtime", "Bedtime")]
                else:
                    resolved_slots = [("morning", "Morning")]
            elif "bedtime" in freq_low or "at night" in freq_low or re.search(r"\bhs\b", freq_low):
                resolved_slots = [("bedtime", "Bedtime")]

    # Merge any explicitly entered per-slot doses without inventing absent slots.
    explicit_slot_pairs = (
        ("morning", "Morning", morning_dose),
        ("afternoon", "Afternoon", afternoon_dose),
        ("evening", "Evening", evening_dose),
        ("bedtime", "Bedtime", bedtime_dose),
    )
    for slot_key, slot_label, dose_val in explicit_slot_pairs:
        if _is_positive_dose_value(dose_val) and (slot_key, slot_label) not in resolved_slots:
            resolved_slots.append((slot_key, slot_label))

    return resolved_slots


def parse_frequency_and_duration(
    frequency: str | None,
    duration: str | None,
    start_date: date | None = None,
    frequency_pattern: str | None = None,
    *,
    morning_dose: str | None = None,
    afternoon_dose: str | None = None,
    evening_dose: str | None = None,
    bedtime_dose: str | None = None,
) -> tuple[bool, list[str], int | None, date | None]:
    """Translate explicitly confirmed frequency & duration into proposed slot counts & end date.

    NEVER infers clock times from food instructions and NEVER invents missing duration/end dates.
    """
    resolved = _resolve_schedule_slots(
        frequency_pattern,
        frequency,
        morning_dose=morning_dose,
        afternoon_dose=afternoon_dose,
        evening_dose=evening_dose,
        bedtime_dose=bedtime_dose,
    )
    slots: list[str] = []
    freq_low = (frequency or "").strip().lower()
    compact_reg = re.sub(r"\s+", "", (frequency_pattern or frequency or "").strip().lower())
    if re.match(r"^(?:1/2|[01])-(?:1/2|[01])-(?:1/2|[01])$", compact_reg):
        slots = [
            "Evening / Night" if key == "evening" and "m" not in compact_reg else ("Evening" if key == "evening" and len(resolved) > 1 else ("Evening / Night" if key == "evening" else lbl))
            for key, lbl in resolved
        ]
        # Keep backward-compatible M-A-E labeling when M-A-E only
        if not any(lbl == "Bedtime" for _, lbl in resolved):
            slots = [
                "Evening / Night" if key == "evening" else lbl
                for key, lbl in resolved
            ]
    elif any(k in freq_low for k in ("four times", "4 times", "every 6 hour", "every 6 hr")) or re.search(r"\bqid\b", freq_low):
        slots = ["Morning", "Midday", "Evening", "Night"]
    elif any(k in freq_low for k in ("three times", "3 times", "thrice", "every 8 hour", "every 8 hr")) or re.search(r"\b(tds|tid)\b", freq_low):
        slots = ["Morning", "Afternoon", "Night"]
    elif any(k in freq_low for k in ("twice", "2 times", "every 12 hour", "every 12 hr")) or re.search(r"\b(bd|bid)\b", freq_low):
        slots = ["Morning", "Evening"]
    elif resolved:
        slots = [
            "Evening / Bedtime" if key == "bedtime" else ("Daily dose" if key == "morning" and len(resolved) == 1 and "morning" not in freq_low else lbl)
            for key, lbl in resolved
        ]

    duration_days: int | None = None
    proposed_end: date | None = None
    dur_match = _DURATION_PARSE_RE.search(duration or "")
    if dur_match:
        qty = int(dur_match.group(1))
        unit = dur_match.group(2).lower()
        if qty >= 1:
            if unit.startswith("wk") or unit.startswith("week"):
                duration_days = qty * 7
            elif unit.startswith("mo"):
                duration_days = qty * 30
            else:
                duration_days = qty
            if start_date is not None and duration_days >= 1:
                proposed_end = start_date + timedelta(days=duration_days - 1)

    return bool(slots), slots, duration_days, proposed_end


async def create_reminder(
    owner_user_id: str,
    payload: ReminderCreateRequest,
) -> ReminderResponse:
    """Create a reminder for a medicine owned by the authenticated user."""
    med_doc = await verify_medicine_ownership(owner_user_id, payload.medicine_id)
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
        "food_instructions": payload.food_instructions,
        "additional_instructions": payload.additional_instructions,
        "dosage_strength": med_doc.get("dosage_strength"),
        "dose_per_administration": med_doc.get("dose_per_administration"),
        "slot_period": None,
        "prescription_id": None,
        "source_type": "manual",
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
                    food_instructions=doc.get("food_instructions"),
                    additional_instructions=doc.get("additional_instructions"),
                    dosage_strength=doc.get("dosage_strength"),
                    dose_per_administration=doc.get("dose_per_administration"),
                    slot_period=doc.get("slot_period"),
                    prescription_id=doc.get("prescription_id"),
                    source_type=doc.get("source_type") or ("prescription_confirmed" if doc.get("prescription_id") else "manual"),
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
                    food_instructions=doc.get("food_instructions"),
                    additional_instructions=doc.get("additional_instructions"),
                    dosage_strength=doc.get("dosage_strength"),
                    dose_per_administration=doc.get("dose_per_administration"),
                    slot_period=doc.get("slot_period"),
                    prescription_id=doc.get("prescription_id"),
                    source_type=doc.get("source_type") or ("prescription_confirmed" if doc.get("prescription_id") else "manual"),
                    scheduled_at_utc=occ_utc,
                    scheduled_local=occ_utc.astimezone(rem_tz).isoformat(),
                )
            )
    results.sort(key=lambda item: item.scheduled_at_utc)
    return results


async def get_prescription_reminder_proposals(
    owner_user_id: str,
    prescription_id: str,
) -> PrescriptionReminderProposalsResponse:
    """Build proposed reminder slot skeletons strictly for a confirmed prescription.

    Requires explicit user confirmation of the prescription and never applies
    to unverified OCR drafts or manually added medicines.
    """
    rx_oid = parse_object_id(prescription_id, label="prescription_id")
    rx_doc = await get_collection("prescriptions").find_one(
        {"_id": rx_oid, "owner_user_id": owner_user_id},
    )
    if rx_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )

    verif_status = VerificationStatus(rx_doc.get("verification_status", VerificationStatus.UNVERIFIED))
    if verif_status != VerificationStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reminders can only be proposed after explicitly confirming the prescription.",
        )

    created_med_ids = [mid for mid in (rx_doc.get("created_medicine_ids") or []) if isinstance(mid, str)]
    if not created_med_ids:
        return PrescriptionReminderProposalsResponse(
            prescription_id=prescription_id,
            original_filename=rx_doc.get("original_filename", "Prescription"),
            prescription_date=date.fromisoformat(rx_doc["prescription_date"]) if isinstance(rx_doc.get("prescription_date"), str) else None,
            verification_status=verif_status,
            proposals=[],
        )

    med_oids: list[ObjectId] = []
    for mid in created_med_ids:
        try:
            med_oids.append(ObjectId(mid))
        except InvalidId:
            continue

    med_docs = await get_collection("medicines").find(
        {
            "_id": {"$in": med_oids},
            "owner_user_id": owner_user_id,
            "data_source": "prescription_extracted",
        }
    ).to_list(length=None)
    med_by_id = {str(m["_id"]): m for m in med_docs}

    existing_rems = await get_collection("reminders").find(
        {"owner_user_id": owner_user_id, "prescription_id": prescription_id},
    ).to_list(length=None)
    rems_by_med: dict[str, list[dict[str, Any]]] = {}
    for rem in existing_rems:
        rems_by_med.setdefault(rem["medicine_id"], []).append(rem)

    raw_rx_date = rx_doc.get("prescription_date")
    rx_start_date: date | None = None
    if isinstance(raw_rx_date, str):
        try:
            rx_start_date = date.fromisoformat(raw_rx_date)
        except ValueError:
            rx_start_date = None

    proposals: list[MedicineReminderProposal] = []
    for mid in created_med_ids:
        med = med_by_id.get(mid)
        if med is None:
            continue

        start_dt = rx_start_date
        start_source = "confirmed_prescription" if start_dt is not None else "needs_user_selection"
        understood, slot_labels, dur_days, prop_end = parse_frequency_and_duration(
            med.get("frequency"),
            med.get("duration"),
            start_dt,
            frequency_pattern=med.get("frequency_pattern"),
        )
        med_rems = rems_by_med.get(mid, [])
        existing_times = [r["reminder_time"] for r in med_rems if r.get("reminder_time")]

        proposed_slots = [
            ProposedReminderSlot(slot_index=idx + 1, slot_label=label, suggested_time=None)
            for idx, label in enumerate(slot_labels)
        ]

        notes_parts: list[str] = []
        if not understood:
            notes_parts.append("Confirmed frequency was absent or unrecognized; select custom reminder time(s) manually.")
        if dur_days is None:
            notes_parts.append("Duration not specified; confirm an end date or leave ongoing.")

        proposals.append(
            MedicineReminderProposal(
                medicine_id=mid,
                medicine_name=med["name"],
                strength=med.get("dosage_strength"),
                frequency=med.get("frequency"),
                duration=med.get("duration"),
                food_instructions=med.get("food_instructions"),
                dosage_instructions=med.get("dosage_instructions"),
                frequency_understood=understood,
                proposed_slot_count=len(proposed_slots),
                proposed_slots=proposed_slots,
                start_date=start_dt,
                start_date_source=start_source,
                proposed_end_date=prop_end,
                duration_days=dur_days,
                duration_missing=dur_days is None,
                already_has_reminders=len(med_rems) > 0,
                existing_reminder_ids=[str(r["_id"]) for r in med_rems],
                existing_times=sorted(existing_times),
                notes=" ".join(notes_parts) if notes_parts else None,
            )
        )

    return PrescriptionReminderProposalsResponse(
        prescription_id=prescription_id,
        original_filename=rx_doc.get("original_filename", "Prescription"),
        prescription_date=rx_start_date,
        verification_status=verif_status,
        proposals=proposals,
    )


async def create_reminders_for_confirmed_prescription(
    owner_user_id: str,
    prescription_id: str,
    payload: PrescriptionCreateRemindersRequest,
) -> PrescriptionCreateRemindersResponse:
    """Create explicit user-approved reminders strictly for confirmed prescription medicines."""
    rx_oid = parse_object_id(prescription_id, label="prescription_id")
    rx_doc = await get_collection("prescriptions").find_one(
        {"_id": rx_oid, "owner_user_id": owner_user_id},
    )
    if rx_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )

    if VerificationStatus(rx_doc.get("verification_status", VerificationStatus.UNVERIFIED)) != VerificationStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot generate prescription reminders before the prescription is confirmed.",
        )

    allowed_med_ids = set(rx_doc.get("created_medicine_ids") or [])
    rem_col = get_collection("reminders")
    med_col = get_collection("medicines")
    created_reminders: list[ReminderResponse] = []
    skipped_duplicates = 0
    replaced_count = 0
    now = datetime.now(UTC)

    for item in payload.items:
        if item.medicine_id not in allowed_med_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Reminders can only be generated for medicines confirmed from this prescription.",
            )
        med_oid = parse_object_id(item.medicine_id, label="medicine_id")
        med_doc = await med_col.find_one(
            {
                "_id": med_oid,
                "owner_user_id": owner_user_id,
                "data_source": "prescription_extracted",
            }
        )
        if med_doc is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirmed prescription medicine record could not be verified.",
            )

        if item.end_date is not None and item.end_date < item.start_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="End date cannot be earlier than start date.",
            )

        existing_for_med = await rem_col.find(
            {
                "owner_user_id": owner_user_id,
                "prescription_id": prescription_id,
                "medicine_id": item.medicine_id,
            }
        ).to_list(length=None)

        if existing_for_med and item.replace_existing:
            del_res = await rem_col.delete_many(
                {
                    "owner_user_id": owner_user_id,
                    "prescription_id": prescription_id,
                    "medicine_id": item.medicine_id,
                }
            )
            replaced_count += int(del_res.deleted_count)
            existing_times_set: set[str] = set()
        elif existing_for_med and not item.replace_existing:
            # Preserve existing reminders unless user explicitly chooses to replace/update them.
            skipped_duplicates += len(item.schedule_times)
            continue
        else:
            existing_times_set = {r.get("reminder_time", "") for r in existing_for_med}

        strength = med_doc.get("dosage_strength")
        default_title = f"{med_doc['name']} ({strength})" if strength else med_doc["name"]
        base_title = (item.title or default_title)[:150]
        eff_food = item.food_instructions if item.food_instructions is not None else med_doc.get("food_instructions")

        for time_str in item.schedule_times:
            if time_str in existing_times_set:
                skipped_duplicates += 1
                continue
            doc: dict[str, Any] = {
                "owner_user_id": owner_user_id,
                "medicine_id": item.medicine_id,
                "family_profile_id": med_doc.get("family_profile_id"),
                "title": base_title,
                "reminder_time": time_str,
                "timezone": payload.timezone,
                "recurrence_type": item.recurrence_type.value,
                "weekdays": [],
                "start_date": item.start_date.isoformat(),
                "end_date": item.end_date.isoformat() if item.end_date else None,
                "food_instructions": eff_food,
                "additional_instructions": med_doc.get("additional_instructions"),
                "dosage_strength": strength,
                "dose_per_administration": med_doc.get("dose_per_administration"),
                "slot_period": None,
                "prescription_id": prescription_id,
                "source_type": "prescription_confirmed",
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
            ins = await rem_col.insert_one(doc)
            doc["_id"] = ins.inserted_id
            created_reminders.append(_serialize_reminder(doc))

        # Keep confirmed medicine start/end dates aligned when explicitly scheduled
        await med_col.update_one(
            {"_id": med_oid, "owner_user_id": owner_user_id},
            {
                "$set": {
                    "start_date": item.start_date.isoformat(),
                    "end_date": item.end_date.isoformat() if item.end_date else med_doc.get("end_date"),
                    "updated_at": now,
                }
            },
        )

    return PrescriptionCreateRemindersResponse(
        prescription_id=prescription_id,
        created_reminders=created_reminders,
        skipped_duplicates=skipped_duplicates,
        replaced_count=replaced_count,
    )


async def _sync_medicine_reminder_slots(
    owner_user_id: str,
    med_doc: dict[str, Any],
    *,
    source_type: str,
    prescription_id: str | None = None,
    user_times: dict[str, str] | None = None,
    timezone_name: str = "Asia/Kolkata",
    fallback_start_date: date | None = None,
    update_existing: bool = True,
    prune_stale: bool = True,
) -> tuple[list[str], list[str], str | None]:
    """Shared idempotent reminder slot synchronization for manual & prescription medicines.

    - Respects authenticated-user ownership (`owner_user_id`), preferred timezone, and slot times.
    - Never fabricates reminders when frequency/dose slots or duration/end_date are missing.
    - Updates existing slot reminders in-place (preserving `_id` & medication logs) when schedule changes.
    - Deduplicates by `slot_period` and `reminder_time`.
    Returns `(active_reminder_ids, created_reminder_ids, skip_reason)`.
    """
    med_id = str(med_doc["_id"])
    slots = _resolve_schedule_slots(
        med_doc.get("frequency_pattern"),
        med_doc.get("frequency"),
        morning_dose=med_doc.get("morning_dose"),
        afternoon_dose=med_doc.get("afternoon_dose"),
        evening_dose=med_doc.get("evening_dose"),
        bedtime_dose=med_doc.get("bedtime_dose"),
    )
    rem_col = get_collection("reminders")
    med_col = get_collection("medicines")

    scoped_query: dict[str, Any] = {"owner_user_id": owner_user_id, "medicine_id": med_id}
    if prescription_id is not None:
        scoped_query["prescription_id"] = prescription_id

    if not slots:
        if prune_stale:
            await rem_col.delete_many({**scoped_query, "source_type": source_type})
        return [], [], "Missing or unclear frequency"

    tz = _validate_tz_param(timezone_name)
    now = datetime.now(UTC)
    local_today = now.astimezone(tz).date()

    med_start: date | None = None
    if isinstance(med_doc.get("start_date"), str):
        try:
            med_start = date.fromisoformat(med_doc["start_date"])
        except ValueError:
            med_start = None
    if med_start is None:
        med_start = fallback_start_date or local_today

    _, _, _dur_days, computed_end = parse_frequency_and_duration(
        med_doc.get("frequency"),
        med_doc.get("duration"),
        med_start,
        frequency_pattern=med_doc.get("frequency_pattern"),
        morning_dose=med_doc.get("morning_dose"),
        afternoon_dose=med_doc.get("afternoon_dose"),
        evening_dose=med_doc.get("evening_dose"),
        bedtime_dose=med_doc.get("bedtime_dose"),
    )
    explicit_end: date | None = None
    if isinstance(med_doc.get("end_date"), str):
        try:
            explicit_end = date.fromisoformat(med_doc["end_date"])
        except ValueError:
            explicit_end = None
    med_end: date | None = explicit_end if explicit_end is not None else computed_end
    if med_end is not None and med_end < med_start:
        med_end = med_start

    if med_end is None:
        if prune_stale:
            await rem_col.delete_many({**scoped_query, "source_type": source_type})
        return [], [], "Missing or unclear duration — please confirm a duration or end date"

    if (
        med_doc.get("start_date") != med_start.isoformat()
        or med_doc.get("end_date") != med_end.isoformat()
    ):
        update_one_fn = getattr(med_col, "update_one", None)
        if callable(update_one_fn):
            await update_one_fn(
                {"_id": med_doc["_id"], "owner_user_id": owner_user_id},
                {
                    "$set": {
                        "start_date": med_start.isoformat(),
                        "end_date": med_end.isoformat(),
                        "updated_at": now,
                    }
                },
            )

    resolved_times = user_times or dict(DEFAULT_REMINDER_TIMES)
    target_slots = {
        slot_key: resolved_times.get(slot_key, DEFAULT_REMINDER_TIMES[slot_key])
        for slot_key, _ in slots
    }

    existing_for_med = await rem_col.find(scoped_query).to_list(length=None)
    existing_by_slot: dict[str, dict[str, Any]] = {}
    stale_ids: list[ObjectId] = []
    for rem in existing_for_med:
        same_source = rem.get("source_type") == source_type
        if not same_source:
            continue
        sp = rem.get("slot_period")
        if sp in target_slots and sp not in existing_by_slot:
            existing_by_slot[sp] = rem
        elif sp is None:
            matched_slot = next(
                (k for k, t in target_slots.items() if t == rem.get("reminder_time") and k not in existing_by_slot),
                None,
            )
            if matched_slot:
                existing_by_slot[matched_slot] = rem
            else:
                stale_ids.append(rem["_id"])
        else:
            stale_ids.append(rem["_id"])

    if prune_stale and stale_ids:
        await rem_col.delete_many({"_id": {"$in": stale_ids}, "owner_user_id": owner_user_id})

    strength = med_doc.get("dosage_strength")
    base_title = f"{med_doc['name']} ({strength})" if strength else med_doc["name"]
    is_med_active = (med_doc.get("status") or "Active") == "Active"
    active_reminder_ids: list[str] = []
    created_reminder_ids: list[str] = []

    for slot_key, time_hhmm in target_slots.items():
        fields = {
            "family_profile_id": med_doc.get("family_profile_id"),
            "title": base_title[:150],
            "reminder_time": time_hhmm,
            "timezone": timezone_name,
            "recurrence_type": RecurrenceType.DAILY.value,
            "weekdays": [],
            "start_date": med_start.isoformat(),
            "end_date": med_end.isoformat(),
            "food_instructions": med_doc.get("food_instructions"),
            "additional_instructions": med_doc.get("additional_instructions"),
            "dosage_strength": strength,
            "dose_per_administration": med_doc.get("dose_per_administration"),
            "slot_period": slot_key,
            "is_active": is_med_active,
            "updated_at": now,
        }
        existing_rem = existing_by_slot.get(slot_key)
        if existing_rem is not None:
            if update_existing:
                update_rem_fn = getattr(rem_col, "update_one", None)
                if callable(update_rem_fn):
                    await update_rem_fn(
                        {"_id": existing_rem["_id"], "owner_user_id": owner_user_id},
                        {"$set": fields},
                    )
            if existing_rem.get("_id") is not None:
                active_reminder_ids.append(str(existing_rem["_id"]))
            continue

        # Avoid duplicating if another reminder of the same source already uses this exact time string
        if any(
            r.get("source_type") == source_type
            and r.get("reminder_time") == time_hhmm
            and r.get("_id") not in stale_ids
            for r in existing_for_med
        ):
            continue

        ins_doc: dict[str, Any] = {
            "owner_user_id": owner_user_id,
            "medicine_id": med_id,
            "prescription_id": prescription_id if prescription_id is not None else med_doc.get("prescription_id"),
            "source_type": source_type,
            "created_at": now,
            **fields,
        }
        ins = await rem_col.insert_one(ins_doc)
        new_id = str(ins.inserted_id)
        active_reminder_ids.append(new_id)
        created_reminder_ids.append(new_id)

    return active_reminder_ids, created_reminder_ids, None


async def _load_user_reminder_preferences(
    owner_user_id: str,
    override_timezone: str | None = None,
) -> tuple[dict[str, str], str]:
    user_doc = await get_collection("users").find_one({"supabase_user_id": owner_user_id})
    user_times = dict(DEFAULT_REMINDER_TIMES)
    if isinstance(user_doc, dict) and isinstance(user_doc.get("reminder_times"), dict):
        for key in ("morning", "afternoon", "evening", "bedtime"):
            val = user_doc["reminder_times"].get(key)
            if isinstance(val, str) and re.match(r"^(?:[01]\d|2[0-3]):[0-5]\d$", val):
                user_times[key] = val
    raw_tz = (
        override_timezone
        or (user_doc.get("preferred_timezone") if isinstance(user_doc, dict) else None)
        or "Asia/Kolkata"
    )
    _validate_tz_param(raw_tz)
    return user_times, raw_tz


async def sync_confirmed_prescription_reminders(
    owner_user_id: str,
    prescription_id: str,
    *,
    timezone_name: str | None = None,
    override_start_date: date | None = None,
) -> tuple[list[str], list[dict[str, str]]]:
    """Synchronize automatic slot reminders for a confirmed prescription without duplicates."""
    rx_oid = parse_object_id(prescription_id, label="prescription_id")
    rx_doc = await get_collection("prescriptions").find_one(
        {"_id": rx_oid, "owner_user_id": owner_user_id},
    )
    if rx_doc is None or VerificationStatus(rx_doc.get("verification_status", VerificationStatus.UNVERIFIED)) != VerificationStatus.CONFIRMED:
        return [], []

    user_times, raw_tz = await _load_user_reminder_preferences(owner_user_id, override_timezone=timezone_name)
    created_med_ids = [mid for mid in (rx_doc.get("created_medicine_ids") or []) if isinstance(mid, str)]
    rem_col = get_collection("reminders")
    med_col = get_collection("medicines")

    if created_med_ids:
        await rem_col.delete_many(
            {
                "owner_user_id": owner_user_id,
                "prescription_id": prescription_id,
                "source_type": "prescription_confirmed",
                "medicine_id": {"$nin": created_med_ids},
            }
        )
    else:
        await rem_col.delete_many(
            {
                "owner_user_id": owner_user_id,
                "prescription_id": prescription_id,
                "source_type": "prescription_confirmed",
            }
        )
        return [], []

    med_oids: list[ObjectId] = []
    for mid in created_med_ids:
        try:
            med_oids.append(ObjectId(mid))
        except InvalidId:
            continue

    med_docs = await med_col.find(
        {"_id": {"$in": med_oids}, "owner_user_id": owner_user_id},
    ).to_list(length=None)
    med_by_id = {str(m["_id"]): m for m in med_docs}

    rx_date: date | None = None
    if isinstance(rx_doc.get("prescription_date"), str):
        try:
            rx_date = date.fromisoformat(rx_doc["prescription_date"])
        except ValueError:
            rx_date = None

    active_reminder_ids: list[str] = []
    skipped_meds: list[dict[str, str]] = []

    for mid in created_med_ids:
        med_doc = med_by_id.get(mid)
        if med_doc is None:
            continue
        rem_ids, _created_ids, skip_reason = await _sync_medicine_reminder_slots(
            owner_user_id,
            med_doc,
            source_type="prescription_confirmed",
            prescription_id=prescription_id,
            user_times=user_times,
            timezone_name=raw_tz,
            fallback_start_date=override_start_date or rx_date,
            update_existing=True,
            prune_stale=True,
        )
        if skip_reason is not None:
            skipped_meds.append(
                {
                    "medicine_id": mid,
                    "name": med_doc["name"],
                    "reason": skip_reason,
                }
            )
        else:
            active_reminder_ids.extend(rem_ids)

    return active_reminder_ids, skipped_meds


async def sync_reminders_for_medicine(
    owner_user_id: str,
    medicine_id: str,
) -> list[str]:
    """Auto-create/update slot reminders for a manually added medicine with a valid schedule.

    Uses the same shared `_sync_medicine_reminder_slots` engine as confirmed prescriptions.
    Never fabricates a reminder schedule when frequency or duration/end_date is missing.
    """
    med_oid = parse_object_id(medicine_id, label="medicine_id")
    med_doc = await get_collection("medicines").find_one(
        {"_id": med_oid, "owner_user_id": owner_user_id},
    )
    if med_doc is None:
        return []
    if (med_doc.get("status") or "Active") != "Active":
        await get_collection("reminders").update_many(
            {
                "owner_user_id": owner_user_id,
                "medicine_id": medicine_id,
                "source_type": "manual",
            },
            {
                "$set": {
                    "is_active": False,
                    "updated_at": datetime.now(UTC),
                }
            },
        )
        return []

    user_times, raw_tz = await _load_user_reminder_preferences(owner_user_id)
    _active_ids, created_ids, _skip_reason = await _sync_medicine_reminder_slots(
        owner_user_id,
        med_doc,
        source_type="manual",
        prescription_id=med_doc.get("prescription_id"),
        user_times=user_times,
        timezone_name=raw_tz,
        update_existing=True,
        prune_stale=True,
    )
    return created_ids
