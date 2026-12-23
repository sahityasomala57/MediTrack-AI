"""Authentication business logic using async PyMongo."""

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from app.database import get_collection
from app.schemas.user import (
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.utils.security import create_access_token, hash_password, verify_password


def _serialize_user(document: dict[str, Any]) -> UserResponse:
    """Convert a MongoDB user document into a safe public response schema."""
    return UserResponse(
        id=str(document["_id"]),
        full_name=document["full_name"],
        email=document["email"],
        created_at=document["created_at"],
    )


async def register_user(payload: UserRegisterRequest) -> UserResponse:
    """Register a new user account with a hashed password and unique email."""
    users = get_collection("users")
    normalized_email = str(payload.email).strip().lower()

    existing = await users.find_one({"email": normalized_email}, {"_id": 1})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user_doc: dict[str, Any] = {
        "full_name": payload.full_name,
        "email": normalized_email,
        "hashed_password": hash_password(payload.password),
        "created_at": datetime.now(UTC),
    }

    try:
        result = await users.insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    user_doc["_id"] = result.inserted_id
    return _serialize_user(user_doc)


async def authenticate_user(payload: UserLoginRequest) -> TokenResponse:
    """Verify credentials and issue a signed JWT access token."""
    users = get_collection("users")
    normalized_email = str(payload.email).strip().lower()

    user_doc = await users.find_one({"email": normalized_email})
    if user_doc is None or not verify_password(
        payload.password,
        user_doc.get("hashed_password", ""),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token, expires_in = create_access_token(subject=str(user_doc["_id"]))
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
    )


async def get_user_by_id(user_id: str) -> UserResponse:
    """Fetch a public user profile by MongoDB ObjectId string."""
    try:
        object_id = ObjectId(user_id)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    users = get_collection("users")
    user_doc = await users.find_one({"_id": object_id}, {"hashed_password": 0})
    if user_doc is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return _serialize_user(user_doc)
