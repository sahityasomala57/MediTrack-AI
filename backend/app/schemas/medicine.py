"""Pydantic schemas for Medicine Management, stock tracking, and status updates.

Medical safety note:
This application organizes medication records exactly as entered by the user
or extracted from a prescription. It does not recommend medicines, infer
missing dosage details, or modify clinical instructions. Always confirm
medication instructions with a qualified doctor or pharmacist.
"""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MedicineStatus(StrEnum):
    """Allowed lifecycle statuses for a medicine record."""

    ACTIVE = "Active"
    COMPLETED = "Completed"
    DISCONTINUED = "Discontinued"


class MedicineDataSource(StrEnum):
    """Distinguishes user-entered records from prescription-extracted records."""

    USER_ENTERED = "user_entered"
    PRESCRIPTION_EXTRACTED = "prescription_extracted"


def _strip_required(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} cannot be blank.")
    return cleaned


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class MedicineCreateRequest(BaseModel):
    """Input payload for adding a new medicine record."""

    model_config = ConfigDict(extra="forbid")

    family_profile_id: str | None = None
    name: str = Field(..., min_length=1, max_length=150)
    generic_name: str | None = Field(default=None, max_length=150)
    medicine_form: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=100)
    dosage_strength: str | None = Field(default=None, max_length=100)
    dose_per_administration: str | None = Field(default=None, max_length=120)
    dosage_instructions: str | None = Field(default=None, max_length=500)
    food_instructions: str | None = Field(default=None, max_length=200)
    additional_instructions: str | None = Field(default=None, max_length=300)
    frequency_pattern: str | None = Field(default=None, max_length=40)
    frequency: str | None = Field(default=None, max_length=200)
    morning_dose: str | None = Field(default=None, max_length=40)
    afternoon_dose: str | None = Field(default=None, max_length=40)
    evening_dose: str | None = Field(default=None, max_length=40)
    bedtime_dose: str | None = Field(default=None, max_length=40)
    duration: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    stock_quantity: int = Field(default=0, ge=0)
    stock_unit: str = Field(default="tablets", min_length=1, max_length=50)
    low_stock_threshold: int = Field(default=5, ge=0)
    expiry_date: date | None = None
    notes: str | None = Field(default=None, max_length=1000)
    status: MedicineStatus = MedicineStatus.ACTIVE
    data_source: MedicineDataSource = MedicineDataSource.USER_ENTERED

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _strip_required(value, "Medicine name")

    @field_validator("stock_unit")
    @classmethod
    def validate_stock_unit(cls, value: str) -> str:
        return _strip_required(value, "Stock unit")

    @field_validator(
        "family_profile_id",
        "generic_name",
        "medicine_form",
        "category",
        "dosage_strength",
        "dose_per_administration",
        "dosage_instructions",
        "food_instructions",
        "additional_instructions",
        "frequency_pattern",
        "frequency",
        "morning_dose",
        "afternoon_dose",
        "evening_dose",
        "bedtime_dose",
        "duration",
        "notes",
    )
    @classmethod
    def clean_optional_strings(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @model_validator(mode="after")
    def validate_date_order(self) -> "MedicineCreateRequest":
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date < self.start_date
        ):
            raise ValueError("End date cannot be earlier than start date.")
        return self


class MedicineUpdateRequest(BaseModel):
    """Input payload for updating an existing medicine record."""

    model_config = ConfigDict(extra="forbid")

    family_profile_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=150)
    generic_name: str | None = Field(default=None, max_length=150)
    medicine_form: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=100)
    dosage_strength: str | None = Field(default=None, max_length=100)
    dose_per_administration: str | None = Field(default=None, max_length=120)
    dosage_instructions: str | None = Field(default=None, max_length=500)
    food_instructions: str | None = Field(default=None, max_length=200)
    additional_instructions: str | None = Field(default=None, max_length=300)
    frequency_pattern: str | None = Field(default=None, max_length=40)
    frequency: str | None = Field(default=None, max_length=200)
    morning_dose: str | None = Field(default=None, max_length=40)
    afternoon_dose: str | None = Field(default=None, max_length=40)
    evening_dose: str | None = Field(default=None, max_length=40)
    bedtime_dose: str | None = Field(default=None, max_length=40)
    duration: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    stock_quantity: int | None = Field(default=None, ge=0)
    stock_unit: str | None = Field(default=None, min_length=1, max_length=50)
    low_stock_threshold: int | None = Field(default=None, ge=0)
    expiry_date: date | None = None
    notes: str | None = Field(default=None, max_length=1000)
    status: MedicineStatus | None = None
    data_source: MedicineDataSource | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required(value, "Medicine name")

    @field_validator("stock_unit")
    @classmethod
    def validate_stock_unit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required(value, "Stock unit")

    @field_validator(
        "family_profile_id",
        "generic_name",
        "medicine_form",
        "category",
        "dosage_strength",
        "dose_per_administration",
        "dosage_instructions",
        "food_instructions",
        "additional_instructions",
        "frequency_pattern",
        "frequency",
        "morning_dose",
        "afternoon_dose",
        "evening_dose",
        "bedtime_dose",
        "duration",
        "notes",
    )
    @classmethod
    def clean_optional_strings(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @model_validator(mode="after")
    def validate_date_order(self) -> "MedicineUpdateRequest":
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date < self.start_date
        ):
            raise ValueError("End date cannot be earlier than start date.")
        return self


class MedicineStockUpdateRequest(BaseModel):
    """Adjust medicine stock by relative delta or set an absolute quantity."""

    model_config = ConfigDict(extra="forbid")

    quantity_change: int | None = None
    stock_quantity: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_exactly_one_mode(self) -> "MedicineStockUpdateRequest":
        if (self.quantity_change is None) == (self.stock_quantity is None):
            raise ValueError(
                "Provide exactly one of 'quantity_change' (add/remove) or 'stock_quantity' (absolute set)."
            )
        return self


class MedicineStatusUpdateRequest(BaseModel):
    """Update the user-managed lifecycle status of a medicine record."""

    model_config = ConfigDict(extra="forbid")

    status: MedicineStatus


class MedicineResponse(BaseModel):
    """Public representation of a medicine record."""

    id: str
    owner_user_id: str
    family_profile_id: str | None = None
    name: str
    generic_name: str | None = None
    medicine_form: str | None = None
    category: str | None = None
    dosage_strength: str | None = None
    dose_per_administration: str | None = None
    dosage_instructions: str | None = None
    food_instructions: str | None = None
    additional_instructions: str | None = None
    frequency_pattern: str | None = None
    frequency: str | None = None
    morning_dose: str | None = None
    afternoon_dose: str | None = None
    evening_dose: str | None = None
    bedtime_dose: str | None = None
    duration: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    stock_quantity: int
    stock_unit: str
    low_stock_threshold: int
    expiry_date: date | None = None
    notes: str | None = None
    status: MedicineStatus
    data_source: MedicineDataSource
    prescription_id: str | None = None
    is_low_stock: bool
    safety_note: str = (
        "Information is stored as entered for organization only. "
        "Confirm all medication instructions with your doctor or pharmacist."
    )
    created_at: datetime
    updated_at: datetime
