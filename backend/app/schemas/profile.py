"""Pydantic schemas for personal user profile and family profile APIs."""

import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_PHONE_PATTERN = re.compile(r"^\+?[0-9\s\-()]{7,20}$")


def _validate_optional_phone(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _PHONE_PATTERN.match(cleaned):
        raise ValueError("Invalid phone number format.")
    digits_count = sum(char.isdigit() for char in cleaned)
    if digits_count < 7 or digits_count > 15:
        raise ValueError("Phone number must contain between 7 and 15 digits.")
    return cleaned


def _validate_optional_name(value: str | None, field_label: str) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if len(cleaned) < 2:
        raise ValueError(f"{field_label} must contain at least 2 characters.")
    return cleaned


class UserProfileResponse(BaseModel):
    """Public personal profile for the authenticated user."""

    id: str
    full_name: str
    email: EmailStr
    phone_number: str | None = None
    created_at: datetime


class UserProfileUpdateRequest(BaseModel):
    """Fields the authenticated user is allowed to update on their profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone_number: str | None = Field(default=None, max_length=25)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str | None) -> str | None:
        return _validate_optional_name(value, "Full name")

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str | None) -> str | None:
        return _validate_optional_phone(value)


class FamilyProfileCreateRequest(BaseModel):
    """Input payload for creating a family member profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=100)
    relationship: str = Field(..., min_length=2, max_length=50)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=30)
    phone_number: str | None = Field(default=None, max_length=25)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 characters.")
        return cleaned

    @field_validator("relationship")
    @classmethod
    def normalize_relationship(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Relationship must contain at least 2 characters.")
        return cleaned

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Date of birth cannot be in the future.")
        return value

    @field_validator("gender")
    @classmethod
    def normalize_gender(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str | None) -> str | None:
        return _validate_optional_phone(value)


class FamilyProfileUpdateRequest(BaseModel):
    """Input payload for updating an existing family member profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    relationship: str | None = Field(default=None, min_length=2, max_length=50)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=30)
    phone_number: str | None = Field(default=None, max_length=25)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str | None) -> str | None:
        return _validate_optional_name(value, "Full name")

    @field_validator("relationship")
    @classmethod
    def normalize_relationship(cls, value: str | None) -> str | None:
        return _validate_optional_name(value, "Relationship")

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Date of birth cannot be in the future.")
        return value

    @field_validator("gender")
    @classmethod
    def normalize_gender(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("phone_number")
    @classmethod
    def normalize_phone_number(cls, value: str | None) -> str | None:
        return _validate_optional_phone(value)


class FamilyProfileResponse(BaseModel):
    """Public representation of a family member profile."""

    id: str
    owner_user_id: str
    full_name: str
    relationship: str
    date_of_birth: date | None = None
    gender: str | None = None
    phone_number: str | None = None
    created_at: datetime
    updated_at: datetime
