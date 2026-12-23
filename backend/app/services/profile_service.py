"""Business logic for personal user profile and family profile management."""

from datetime import UTC, date, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import ASCENDING, ReturnDocument

from app.database import get_collection
from app.schemas.profile import (
    FamilyProfileCreateRequest,
    FamilyProfileResponse,
    FamilyProfileUpdateRequest,
    UserProfileResponse,
    UserProfileUpdateRequest,
)


def _parse_object_id(value: str, label: str = "profile_id") -> ObjectId:
    """Parse a MongoDB ObjectId string or raise HTTP 400."""
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


def _serialize_user_profile(doc: dict[str, Any]) -> UserProfileResponse:
    return UserProfileResponse(
        id=str(doc["_id"]),
        full_name=doc["full_name"],
        email=doc["email"],
        phone_number=doc.get("phone_number"),
        created_at=doc["created_at"],
    )


def _serialize_family_profile(doc: dict[str, Any]) -> FamilyProfileResponse:
    dob_raw = doc.get("date_of_birth")
    dob = date.fromisoformat(dob_raw) if isinstance(dob_raw, str) else dob_raw
    return FamilyProfileResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        full_name=doc["full_name"],
        relationship=doc["relationship"],
        date_of_birth=dob,
        gender=doc.get("gender"),
        phone_number=doc.get("phone_number"),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def get_user_profile(user_id: str) -> UserProfileResponse:
    """Return the authenticated user's profile without sensitive fields."""
    object_id = _parse_object_id(user_id, label="user_id")
    users = get_collection("users")
    doc = await users.find_one({"_id": object_id}, {"hashed_password": 0})
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )
    return _serialize_user_profile(doc)


async def update_user_profile(
    user_id: str,
    payload: UserProfileUpdateRequest,
) -> UserProfileResponse:
    """Update allowed personal profile fields (full_name, phone_number)."""
    object_id = _parse_object_id(user_id, label="user_id")
    updates = payload.model_dump(exclude_unset=True)

    users = get_collection("users")
    if not updates:
        return await get_user_profile(user_id)

    updated_doc = await users.find_one_and_update(
        {"_id": object_id},
        {"$set": updates},
        projection={"hashed_password": 0},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )
    return _serialize_user_profile(updated_doc)


async def create_family_profile(
    owner_user_id: str,
    payload: FamilyProfileCreateRequest,
) -> FamilyProfileResponse:
    """Create a family member profile owned by the authenticated user."""
    now = datetime.now(UTC)
    document: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "full_name": payload.full_name,
        "relationship": payload.relationship,
        "date_of_birth": (
            payload.date_of_birth.isoformat()
            if payload.date_of_birth is not None
            else None
        ),
        "gender": payload.gender,
        "phone_number": payload.phone_number,
        "created_at": now,
        "updated_at": now,
    }

    collection = get_collection("family_profiles")
    result = await collection.insert_one(document)
    document["_id"] = result.inserted_id
    return _serialize_family_profile(document)


async def list_family_profiles(owner_user_id: str) -> list[FamilyProfileResponse]:
    """List all family profiles owned by the authenticated user."""
    collection = get_collection("family_profiles")
    cursor = collection.find({"owner_user_id": owner_user_id}).sort(
        "created_at",
        ASCENDING,
    )
    docs = await cursor.to_list(length=None)
    return [_serialize_family_profile(doc) for doc in docs]


async def get_family_profile(
    owner_user_id: str,
    profile_id: str,
) -> FamilyProfileResponse:
    """Retrieve a single family profile owned by the authenticated user."""
    object_id = _parse_object_id(profile_id, label="profile_id")
    collection = get_collection("family_profiles")
    doc = await collection.find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )
    return _serialize_family_profile(doc)


async def update_family_profile(
    owner_user_id: str,
    profile_id: str,
    payload: FamilyProfileUpdateRequest,
) -> FamilyProfileResponse:
    """Update a family profile only if owned by the authenticated user."""
    object_id = _parse_object_id(profile_id, label="profile_id")
    updates = payload.model_dump(exclude_unset=True)

    if "date_of_birth" in updates and updates["date_of_birth"] is not None:
        updates["date_of_birth"] = updates["date_of_birth"].isoformat()

    updates["updated_at"] = datetime.now(UTC)

    collection = get_collection("family_profiles")
    updated_doc = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )
    return _serialize_family_profile(updated_doc)


async def delete_family_profile(
    owner_user_id: str,
    profile_id: str,
) -> None:
    """Delete a family profile only if owned by the authenticated user."""
    object_id = _parse_object_id(profile_id, label="profile_id")
    collection = get_collection("family_profiles")
    result = await collection.delete_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )
