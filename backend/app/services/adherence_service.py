"""Medication adherence logging, missed-dose tracking, and report service.

Adherence formula:
    Adherence % = (Taken / (Taken + Missed + Skipped)) * 100
If there are zero recorded/finalized occurrences, adherence_percentage is None
so missing data is never misrepresented as missed medication.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from fastapi import HTTPException, status
from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.database import get_collection
from app.schemas.medication_log import (
    AdherenceSummaryResponse,
    MedicationLogCreateRequest,
    MedicationLogResponse,
    MedicationLogStatus,
    MedicationLogUpdateRequest,
    MedicineAdherenceResponse,
    WeeklyAdherencePoint,
    WeeklyAdherenceResponse,
)
from app.services.reminder_service import (
    ensure_utc,
    generate_occurrences_for_reminder,
    parse_object_id,
    verify_family_profile_ownership,
    verify_medicine_ownership,
)


def _serialize_log(doc: dict[str, Any]) -> MedicationLogResponse:
    return MedicationLogResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        medicine_id=doc["medicine_id"],
        family_profile_id=doc.get("family_profile_id"),
        reminder_id=doc.get("reminder_id"),
        scheduled_at=ensure_utc(doc.get("scheduled_at")),
        recorded_at=ensure_utc(doc["recorded_at"]) or datetime.now(UTC),
        status=MedicationLogStatus(doc["status"]),
        note=doc.get("note"),
        auto_marked_missed=bool(doc.get("auto_marked_missed", False)),
        created_at=ensure_utc(doc["created_at"]) or datetime.now(UTC),
        updated_at=ensure_utc(doc["updated_at"]) or datetime.now(UTC),
    )


def _calc_adherence_pct(taken: int, total: int) -> float | None:
    if total == 0:
        return None
    return round((taken / total) * 100.0, 2)


async def create_medication_log(
    owner_user_id: str,
    payload: MedicationLogCreateRequest,
) -> MedicationLogResponse:
    """Record a Taken, Missed, or Skipped dose while preventing duplicate logs."""
    await verify_medicine_ownership(owner_user_id, payload.medicine_id)
    await verify_family_profile_ownership(owner_user_id, payload.family_profile_id)

    if payload.reminder_id is not None and payload.reminder_id.strip():
        rem_oid = parse_object_id(payload.reminder_id.strip(), label="reminder_id")
        rem_doc = await get_collection("reminders").find_one(
            {"_id": rem_oid, "owner_user_id": owner_user_id},
            {"_id": 1},
        )
        if rem_doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Reminder not found.",
            )

    now = datetime.now(UTC)
    scheduled_utc = ensure_utc(payload.scheduled_at)
    recorded_utc = ensure_utc(payload.recorded_at) or now

    clean_reminder_id = (
        payload.reminder_id.strip()
        if payload.reminder_id and payload.reminder_id.strip()
        else None
    )

    doc: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "medicine_id": payload.medicine_id,
        "family_profile_id": (
            payload.family_profile_id.strip()
            if payload.family_profile_id and payload.family_profile_id.strip()
            else None
        ),
        "reminder_id": clean_reminder_id,
        "scheduled_at": scheduled_utc,
        "recorded_at": recorded_utc,
        "status": payload.status.value,
        "note": payload.note.strip() if payload.note else None,
        "auto_marked_missed": False,
        "created_at": now,
        "updated_at": now,
    }

    try:
        result = await get_collection("medication_logs").insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A medication log already exists for this reminder occurrence. "
                "Use PUT /medication-logs/{log_id} to correct it explicitly."
            ),
        ) from exc

    doc["_id"] = result.inserted_id
    return _serialize_log(doc)


async def list_medication_logs(
    owner_user_id: str,
    medicine_id: str | None = None,
    family_profile_id: str | None = None,
    log_status: MedicationLogStatus | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[MedicationLogResponse]:
    """List medication logs belonging to the authenticated user with filters."""
    query: dict[str, Any] = {"owner_user_id": owner_user_id}

    if medicine_id is not None and medicine_id.strip():
        await verify_medicine_ownership(owner_user_id, medicine_id.strip())
        query["medicine_id"] = medicine_id.strip()

    if family_profile_id is not None and family_profile_id.strip():
        await verify_family_profile_ownership(owner_user_id, family_profile_id.strip())
        query["family_profile_id"] = family_profile_id.strip()

    if log_status is not None:
        query["status"] = log_status.value

    if start_date is not None or end_date is not None:
        dt_filter: dict[str, datetime] = {}
        if start_date is not None:
            dt_filter["$gte"] = datetime.combine(start_date, time.min, tzinfo=UTC)
        if end_date is not None:
            dt_filter["$lte"] = datetime.combine(end_date, time.max, tzinfo=UTC)
        query["recorded_at"] = dt_filter

    cursor = get_collection("medication_logs").find(query).sort(
        "recorded_at",
        DESCENDING,
    )
    docs = await cursor.to_list(length=None)
    return [_serialize_log(doc) for doc in docs]


async def get_medication_log(
    owner_user_id: str,
    log_id: str,
) -> MedicationLogResponse:
    """Retrieve a single medication log entry owned by the authenticated user."""
    oid = parse_object_id(log_id, label="log_id")
    doc = await get_collection("medication_logs").find_one(
        {"_id": oid, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medication log not found.",
        )
    return _serialize_log(doc)


async def update_medication_log(
    owner_user_id: str,
    log_id: str,
    payload: MedicationLogUpdateRequest,
) -> MedicationLogResponse:
    """Explicitly correct an existing medication log (e.g., missed -> taken)."""
    oid = parse_object_id(log_id, label="log_id")
    updates = payload.model_dump(exclude_unset=True)

    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value
        updates["auto_marked_missed"] = False
    if "recorded_at" in updates and updates["recorded_at"] is not None:
        updates["recorded_at"] = ensure_utc(updates["recorded_at"])
    if "note" in updates and updates["note"] is not None:
        updates["note"] = updates["note"].strip() or None

    updates["updated_at"] = datetime.now(UTC)

    updated = await get_collection("medication_logs").find_one_and_update(
        {"_id": oid, "owner_user_id": owner_user_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medication log not found.",
        )
    return _serialize_log(updated)


async def identify_and_record_missed_doses(
    owner_user_id: str,
    reference_time_utc: datetime | None = None,
    lookback_days: int = 7,
    grace_minutes: int | None = None,
) -> list[MedicationLogResponse]:
    """Identify past due occurrences without Taken/Skipped logs after grace period.

    Never treats future reminders as missed, and prevents duplicate missed records.
    """
    now_utc = ensure_utc(reference_time_utc) or datetime.now(UTC)
    grace = (
        grace_minutes
        if grace_minutes is not None
        else settings.MISSED_DOSE_GRACE_MINUTES
    )
    cutoff_utc = now_utc - timedelta(minutes=grace)
    window_start = now_utc - timedelta(days=lookback_days)

    reminders = await get_collection("reminders").find(
        {"owner_user_id": owner_user_id, "is_active": True},
    ).to_list(length=None)

    logs_col = get_collection("medication_logs")
    now_stamp = datetime.now(UTC)

    for reminder in reminders:
        reminder_id = str(reminder["_id"])
        occurrences = generate_occurrences_for_reminder(
            reminder,
            window_start,
            cutoff_utc,
        )
        for occ_utc in occurrences:
            # Never mark future or within-grace occurrences as missed
            if occ_utc > cutoff_utc:
                continue

            missed_doc: dict[str, Any] = {
                "owner_user_id": owner_user_id,
                "medicine_id": reminder["medicine_id"],
                "family_profile_id": reminder.get("family_profile_id"),
                "reminder_id": reminder_id,
                "scheduled_at": occ_utc,
                "recorded_at": occ_utc,
                "status": MedicationLogStatus.MISSED.value,
                "note": "No taken or skipped record found after grace period.",
                "auto_marked_missed": True,
                "created_at": now_stamp,
                "updated_at": now_stamp,
            }
            try:
                await logs_col.insert_one(missed_doc)
            except DuplicateKeyError:
                # Existing Taken, Skipped, or Missed log already present.
                pass

    cursor = logs_col.find(
        {"owner_user_id": owner_user_id, "status": MedicationLogStatus.MISSED.value},
    ).sort("scheduled_at", DESCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_log(doc) for doc in docs]


def _log_in_date_range(
    doc: dict[str, Any],
    start_dt: datetime | None,
    end_dt: datetime | None,
) -> bool:
    ref = ensure_utc(doc.get("scheduled_at")) or ensure_utc(doc.get("recorded_at"))
    if ref is None:
        return False
    if start_dt is not None and ref < start_dt:
        return False
    if end_dt is not None and ref > end_dt:
        return False
    return True


async def _count_scheduled_past(
    owner_user_id: str,
    window_start: datetime,
    window_end: datetime,
    medicine_id: str | None = None,
) -> int:
    query: dict[str, Any] = {"owner_user_id": owner_user_id}
    if medicine_id is not None:
        query["medicine_id"] = medicine_id
    reminders = await get_collection("reminders").find(query).to_list(length=None)
    total = 0
    for reminder in reminders:
        total += len(
            generate_occurrences_for_reminder(reminder, window_start, window_end)
        )
    return total


async def get_adherence_summary(
    owner_user_id: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> AdherenceSummaryResponse:
    """Compute overall adherence summary for the authenticated user."""
    now_utc = datetime.now(UTC)
    start_dt = (
        datetime.combine(start_date, time.min, tzinfo=UTC)
        if start_date is not None
        else now_utc - timedelta(days=30)
    )
    end_dt = (
        min(datetime.combine(end_date, time.max, tzinfo=UTC), now_utc)
        if end_date is not None
        else now_utc
    )

    logs = await get_collection("medication_logs").find(
        {"owner_user_id": owner_user_id},
    ).to_list(length=None)

    filtered = [doc for doc in logs if _log_in_date_range(doc, start_dt, end_dt)]

    taken = sum(1 for d in filtered if d["status"] == MedicationLogStatus.TAKEN.value)
    missed = sum(1 for d in filtered if d["status"] == MedicationLogStatus.MISSED.value)
    skipped = sum(1 for d in filtered if d["status"] == MedicationLogStatus.SKIPPED.value)
    recorded_total = taken + missed + skipped

    scheduled_total = await _count_scheduled_past(owner_user_id, start_dt, end_dt)

    return AdherenceSummaryResponse(
        start_date=start_date or start_dt.date(),
        end_date=end_date or end_dt.date(),
        total_scheduled_occurrences=scheduled_total,
        taken_count=taken,
        missed_count=missed,
        skipped_count=skipped,
        recorded_or_finalized_count=recorded_total,
        adherence_percentage=_calc_adherence_pct(taken, recorded_total),
    )


async def get_weekly_adherence(
    owner_user_id: str,
    weeks: int = 4,
) -> WeeklyAdherenceResponse:
    """Return week-by-week adherence trend for the most recent `weeks` weeks."""
    today_utc = datetime.now(UTC).date()
    current_monday = today_utc - timedelta(days=today_utc.weekday())

    logs = await get_collection("medication_logs").find(
        {"owner_user_id": owner_user_id},
    ).to_list(length=None)

    points: list[WeeklyAdherencePoint] = []
    for offset in range(weeks - 1, -1, -1):
        wk_start = current_monday - timedelta(weeks=offset)
        wk_end = wk_start + timedelta(days=6)
        start_dt = datetime.combine(wk_start, time.min, tzinfo=UTC)
        end_dt = datetime.combine(wk_end, time.max, tzinfo=UTC)

        bucket = [doc for doc in logs if _log_in_date_range(doc, start_dt, end_dt)]
        taken = sum(1 for d in bucket if d["status"] == MedicationLogStatus.TAKEN.value)
        missed = sum(1 for d in bucket if d["status"] == MedicationLogStatus.MISSED.value)
        skipped = sum(1 for d in bucket if d["status"] == MedicationLogStatus.SKIPPED.value)
        total = taken + missed + skipped

        points.append(
            WeeklyAdherencePoint(
                week_start=wk_start,
                week_end=wk_end,
                taken_count=taken,
                missed_count=missed,
                skipped_count=skipped,
                total_recorded=total,
                adherence_percentage=_calc_adherence_pct(taken, total),
            )
        )

    return WeeklyAdherenceResponse(weeks=weeks, data=points)


async def get_medicine_adherence(
    owner_user_id: str,
    medicine_id: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> MedicineAdherenceResponse:
    """Compute adherence summary for a single owned medicine."""
    medicine_doc = await verify_medicine_ownership(owner_user_id, medicine_id)

    now_utc = datetime.now(UTC)
    start_dt = (
        datetime.combine(start_date, time.min, tzinfo=UTC)
        if start_date is not None
        else now_utc - timedelta(days=30)
    )
    end_dt = (
        min(datetime.combine(end_date, time.max, tzinfo=UTC), now_utc)
        if end_date is not None
        else now_utc
    )

    logs = await get_collection("medication_logs").find(
        {"owner_user_id": owner_user_id, "medicine_id": medicine_id},
    ).to_list(length=None)
    filtered = [doc for doc in logs if _log_in_date_range(doc, start_dt, end_dt)]

    taken = sum(1 for d in filtered if d["status"] == MedicationLogStatus.TAKEN.value)
    missed = sum(1 for d in filtered if d["status"] == MedicationLogStatus.MISSED.value)
    skipped = sum(1 for d in filtered if d["status"] == MedicationLogStatus.SKIPPED.value)
    recorded_total = taken + missed + skipped

    scheduled_total = await _count_scheduled_past(
        owner_user_id,
        start_dt,
        end_dt,
        medicine_id=medicine_id,
    )

    return MedicineAdherenceResponse(
        medicine_id=medicine_id,
        medicine_name=medicine_doc["name"],
        start_date=start_date or start_dt.date(),
        end_date=end_date or end_dt.date(),
        total_scheduled_occurrences=scheduled_total,
        taken_count=taken,
        missed_count=missed,
        skipped_count=skipped,
        recorded_or_finalized_count=recorded_total,
        adherence_percentage=_calc_adherence_pct(taken, recorded_total),
    )
