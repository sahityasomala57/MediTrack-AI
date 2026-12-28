"""Async MongoDB business logic for Medicine Management and stock tracking."""

import logging
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import ASCENDING, ReturnDocument

from app.database import get_collection
from app.schemas.medicine import (
    MedicineCreateRequest,
    MedicineDataSource,
    MedicineResponse,
    MedicineStatus,
    MedicineStockUpdateRequest,
    MedicineUpdateRequest,
)

logger = logging.getLogger(__name__)


def _parse_object_id(value: str, label: str = "medicine_id") -> ObjectId:
    """Parse a MongoDB ObjectId string or raise HTTP 400."""
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


def _to_iso_date(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _from_iso_date(value: Any) -> date | None:
    if isinstance(value, str):
        return date.fromisoformat(value)
    return value


def _serialize_medicine(doc: dict[str, Any]) -> MedicineResponse:
    stock_quantity = int(doc.get("stock_quantity", 0))
    low_stock_threshold = int(doc.get("low_stock_threshold", 0))
    return MedicineResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        family_profile_id=doc.get("family_profile_id"),
        name=doc["name"],
        generic_name=doc.get("generic_name"),
        medicine_form=doc.get("medicine_form"),
        category=doc.get("category"),
        dosage_strength=doc.get("dosage_strength"),
        dose_per_administration=doc.get("dose_per_administration"),
        dosage_instructions=doc.get("dosage_instructions"),
        food_instructions=doc.get("food_instructions"),
        additional_instructions=doc.get("additional_instructions"),
        frequency_pattern=doc.get("frequency_pattern"),
        frequency=doc.get("frequency"),
        morning_dose=doc.get("morning_dose"),
        afternoon_dose=doc.get("afternoon_dose"),
        evening_dose=doc.get("evening_dose"),
        bedtime_dose=doc.get("bedtime_dose"),
        duration=doc.get("duration"),
        start_date=_from_iso_date(doc.get("start_date")),
        end_date=_from_iso_date(doc.get("end_date")),
        stock_quantity=stock_quantity,
        stock_unit=doc.get("stock_unit", "tablets"),
        low_stock_threshold=low_stock_threshold,
        expiry_date=_from_iso_date(doc.get("expiry_date")),
        notes=doc.get("notes"),
        status=MedicineStatus(doc.get("status", MedicineStatus.ACTIVE)),
        data_source=MedicineDataSource(
            doc.get("data_source", MedicineDataSource.USER_ENTERED)
        ),
        prescription_id=doc.get("prescription_id"),
        is_low_stock=stock_quantity <= low_stock_threshold,
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def _verify_family_profile_ownership(
    owner_user_id: str,
    family_profile_id: str | None,
) -> None:
    """Ensure the referenced family profile exists and belongs to the user."""
    if family_profile_id is None:
        return

    profile_oid = _parse_object_id(family_profile_id, label="family_profile_id")
    family_profiles = get_collection("family_profiles")
    exists = await family_profiles.find_one(
        {"_id": profile_oid, "owner_user_id": owner_user_id},
        {"_id": 1},
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )


async def create_medicine(
    owner_user_id: str,
    payload: MedicineCreateRequest,
) -> MedicineResponse:
    """Add a new medicine record for the authenticated user."""
    await _verify_family_profile_ownership(owner_user_id, payload.family_profile_id)

    now = datetime.now(UTC)
    document: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "family_profile_id": payload.family_profile_id,
        "name": payload.name,
        "generic_name": payload.generic_name,
        "medicine_form": payload.medicine_form,
        "category": payload.category,
        "dosage_strength": payload.dosage_strength,
        "dose_per_administration": payload.dose_per_administration,
        "dosage_instructions": payload.dosage_instructions,
        "food_instructions": payload.food_instructions,
        "additional_instructions": payload.additional_instructions,
        "frequency_pattern": payload.frequency_pattern,
        "frequency": payload.frequency,
        "morning_dose": payload.morning_dose,
        "afternoon_dose": payload.afternoon_dose,
        "evening_dose": payload.evening_dose,
        "bedtime_dose": payload.bedtime_dose,
        "duration": payload.duration,
        "start_date": _to_iso_date(payload.start_date),
        "end_date": _to_iso_date(payload.end_date),
        "stock_quantity": payload.stock_quantity,
        "stock_unit": payload.stock_unit,
        "low_stock_threshold": payload.low_stock_threshold,
        "expiry_date": _to_iso_date(payload.expiry_date),
        "notes": payload.notes,
        "status": payload.status.value,
        "data_source": payload.data_source.value,
        "created_at": now,
        "updated_at": now,
    }

    collection = get_collection("medicines")
    result = await collection.insert_one(document)
    document["_id"] = result.inserted_id

    # Auto-generate reminders strictly when the user supplied a valid frequency/dose slots & finite duration/end_date.
    has_schedule_hint = bool(
        payload.frequency
        or payload.frequency_pattern
        or payload.morning_dose
        or payload.afternoon_dose
        or payload.evening_dose
        or payload.bedtime_dose
    )
    if payload.status == MedicineStatus.ACTIVE and has_schedule_hint:
        try:
            from app.services.reminder_service import sync_reminders_for_medicine

            await sync_reminders_for_medicine(owner_user_id, str(result.inserted_id))
        except Exception as exc:
            logger.warning(
                "Auto-reminder sync failed after creating medicine %s (%s).",
                result.inserted_id,
                type(exc).__name__,
            )

    return _serialize_medicine(document)


async def list_medicines(
    owner_user_id: str,
    name: str | None = None,
    family_profile_id: str | None = None,
    medicine_status: MedicineStatus | None = None,
) -> list[MedicineResponse]:
    """List medicines belonging to the authenticated user with optional filters."""
    query: dict[str, Any] = {"owner_user_id": owner_user_id}

    if name is not None and name.strip():
        escaped = re.escape(name.strip())
        query["name"] = {"$regex": escaped, "$options": "i"}

    if family_profile_id is not None and family_profile_id.strip():
        await _verify_family_profile_ownership(
            owner_user_id,
            family_profile_id.strip(),
        )
        query["family_profile_id"] = family_profile_id.strip()

    if medicine_status is not None:
        query["status"] = medicine_status.value

    collection = get_collection("medicines")
    cursor = collection.find(query).sort("name", ASCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_medicine(doc) for doc in docs]


async def get_medicine(
    owner_user_id: str,
    medicine_id: str,
) -> MedicineResponse:
    """Retrieve a single medicine record owned by the authenticated user."""
    object_id = _parse_object_id(medicine_id, label="medicine_id")
    collection = get_collection("medicines")
    doc = await collection.find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )
    return _serialize_medicine(doc)


async def update_medicine(
    owner_user_id: str,
    medicine_id: str,
    payload: MedicineUpdateRequest,
) -> MedicineResponse:
    """Update a medicine record after verifying ownership and profile link."""
    object_id = _parse_object_id(medicine_id, label="medicine_id")
    collection = get_collection("medicines")

    existing = await collection.find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )

    updates = payload.model_dump(exclude_unset=True)

    if "family_profile_id" in updates:
        await _verify_family_profile_ownership(
            owner_user_id,
            updates["family_profile_id"],
        )

    # Validate effective start/end date order against existing record
    effective_start = updates.get(
        "start_date",
        _from_iso_date(existing.get("start_date")),
    )
    effective_end = updates.get(
        "end_date",
        _from_iso_date(existing.get("end_date")),
    )
    if (
        effective_start is not None
        and effective_end is not None
        and effective_end < effective_start
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="End date cannot be earlier than start date.",
        )

    for date_field in ("start_date", "end_date", "expiry_date"):
        if date_field in updates:
            updates[date_field] = _to_iso_date(updates[date_field])

    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value

    if "data_source" in updates and updates["data_source"] is not None:
        updates["data_source"] = updates["data_source"].value

    updates["updated_at"] = datetime.now(UTC)

    updated_doc = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )

    rem_sync: dict[str, Any] = {}
    if "status" in updates:
        rem_sync["is_active"] = updates["status"] == MedicineStatus.ACTIVE.value
    if "end_date" in updates:
        rem_sync["end_date"] = updates["end_date"]
    if "start_date" in updates and updates["start_date"] is not None:
        rem_sync["start_date"] = updates["start_date"]
    for sync_key in ("food_instructions", "additional_instructions", "dosage_strength", "dose_per_administration"):
        if sync_key in updates:
            rem_sync[sync_key] = updates[sync_key]
    if rem_sync:
        rem_sync["updated_at"] = updates["updated_at"]
        await get_collection("reminders").update_many(
            {"owner_user_id": owner_user_id, "medicine_id": medicine_id},
            {"$set": rem_sync},
        )

    # Sync/create/update slot reminders if an active medicine is updated with schedule info.
    schedule_keys = {
        "frequency",
        "frequency_pattern",
        "morning_dose",
        "afternoon_dose",
        "evening_dose",
        "bedtime_dose",
        "duration",
        "start_date",
        "end_date",
        "status",
        "dosage_strength",
        "food_instructions",
        "additional_instructions",
        "dose_per_administration",
    }
    if updated_doc.get("status") == MedicineStatus.ACTIVE.value and (schedule_keys & updates.keys()):
        try:
            from app.services.reminder_service import sync_reminders_for_medicine

            await sync_reminders_for_medicine(owner_user_id, medicine_id)
        except Exception as exc:
            logger.warning(
                "Auto-reminder sync failed after updating medicine %s (%s).",
                medicine_id,
                type(exc).__name__,
            )

    return _serialize_medicine(updated_doc)


async def delete_medicine(
    owner_user_id: str,
    medicine_id: str,
) -> None:
    """Delete a medicine record and clean up its associated reminders."""
    object_id = _parse_object_id(medicine_id, label="medicine_id")
    collection = get_collection("medicines")
    result = await collection.delete_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )
    await get_collection("reminders").delete_many(
        {"owner_user_id": owner_user_id, "medicine_id": medicine_id},
    )


async def update_medicine_stock(
    owner_user_id: str,
    medicine_id: str,
    payload: MedicineStockUpdateRequest,
) -> MedicineResponse:
    """Adjust stock quantity while preventing negative stock values."""
    object_id = _parse_object_id(medicine_id, label="medicine_id")
    collection = get_collection("medicines")
    now = datetime.now(UTC)

    if payload.stock_quantity is not None:
        updated_doc = await collection.find_one_and_update(
            {"_id": object_id, "owner_user_id": owner_user_id},
            {"$set": {"stock_quantity": payload.stock_quantity, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if updated_doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Medicine not found.",
            )
        return _serialize_medicine(updated_doc)

    delta = payload.quantity_change
    assert delta is not None

    if delta < 0:
        # Atomic guard prevents concurrent requests from driving stock negative.
        min_required = abs(delta)
        updated_doc = await collection.find_one_and_update(
            {
                "_id": object_id,
                "owner_user_id": owner_user_id,
                "stock_quantity": {"$gte": min_required},
            },
            {"$inc": {"stock_quantity": delta}, "$set": {"updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if updated_doc is not None:
            return _serialize_medicine(updated_doc)

        # Distinguish missing/unowned record from insufficient stock
        exists = await collection.find_one(
            {"_id": object_id, "owner_user_id": owner_user_id},
            {"_id": 1},
        )
        if exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Medicine not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient stock. Stock quantity cannot be negative.",
        )

    updated_doc = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$inc": {"stock_quantity": delta}, "$set": {"updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )
    return _serialize_medicine(updated_doc)


async def update_medicine_status(
    owner_user_id: str,
    medicine_id: str,
    new_status: MedicineStatus,
) -> MedicineResponse:
    """Update a medicine's status explicitly upon user request."""
    object_id = _parse_object_id(medicine_id, label="medicine_id")
    collection = get_collection("medicines")
    updated_doc = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": {"status": new_status.value, "updated_at": datetime.now(UTC)}},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Medicine not found.",
        )
    await get_collection("reminders").update_many(
        {"owner_user_id": owner_user_id, "medicine_id": medicine_id},
        {
            "$set": {
                "is_active": new_status == MedicineStatus.ACTIVE,
                "updated_at": datetime.now(UTC),
            }
        },
    )
    return _serialize_medicine(updated_doc)


async def list_low_stock_medicines(owner_user_id: str) -> list[MedicineResponse]:
    """Return medicines whose stock quantity is at or below low_stock_threshold."""
    collection = get_collection("medicines")
    query: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "$expr": {"$lte": ["$stock_quantity", "$low_stock_threshold"]},
    }
    cursor = collection.find(query).sort("stock_quantity", ASCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_medicine(doc) for doc in docs]


async def list_expiring_medicines(
    owner_user_id: str,
    days: int = 30,
) -> list[MedicineResponse]:
    """Return medicines expiring within [today, today + days].

    Excludes medicines that have already expired before today.
    """
    today = date.today()
    cutoff = today + timedelta(days=days)

    collection = get_collection("medicines")
    query: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "expiry_date": {
            "$gte": today.isoformat(),
            "$lte": cutoff.isoformat(),
        },
    }
    cursor = collection.find(query).sort("expiry_date", ASCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_medicine(doc) for doc in docs]
