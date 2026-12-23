"""Pydantic schemas for Prescription Intelligence (OCR, review, and confirmation).

Medical safety note:
OCR extraction is not medically authoritative. All extracted information is
unverified until reviewed and confirmed by the user. Users must verify
prescription details with a qualified doctor or pharmacist.
"""

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class PrescriptionStatus(StrEnum):
    """Lifecycle status of a prescription document and its extraction."""

    UPLOADED = "uploaded"
    PROCESSING = "processing"
    PROCESSED = "processed"
    NEEDS_REVIEW = "needs_review"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class VerificationStatus(StrEnum):
    """User verification status distinguishing OCR output from reviewed data."""

    UNVERIFIED = "unverified"
    NEEDS_REVIEW = "needs_review"
    REVIEWED = "reviewed"
    CONFIRMED = "confirmed"


class FieldReviewStatus(StrEnum):
    """Per-field review status."""

    EXTRACTED = "extracted"
    NEEDS_REVIEW = "needs_review"
    USER_CONFIRMED = "user_confirmed"


class ExtractedField(BaseModel):
    """Single extracted field preserving value, supporting OCR text, and confidence."""

    value: str | None = None
    source_text: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    review_status: FieldReviewStatus = FieldReviewStatus.NEEDS_REVIEW


class ExtractedMedicineItem(BaseModel):
    """Structured extraction for a single medicine entry on a prescription."""

    medicine_name: ExtractedField = Field(default_factory=ExtractedField)
    generic_name: ExtractedField = Field(default_factory=ExtractedField)
    strength: ExtractedField = Field(default_factory=ExtractedField)
    dosage_instructions: ExtractedField = Field(default_factory=ExtractedField)
    frequency: ExtractedField = Field(default_factory=ExtractedField)
    duration: ExtractedField = Field(default_factory=ExtractedField)
    route_of_administration: ExtractedField = Field(default_factory=ExtractedField)


class OCRPageResult(BaseModel):
    """OCR/text extraction result for a single document page."""

    page_number: int = Field(..., ge=1)
    text: str = ""
    method: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    note: str | None = None


class PrescriptionExtraction(BaseModel):
    """Structured extraction payload derived from OCR text."""

    prescription_date: ExtractedField = Field(default_factory=ExtractedField)
    prescribing_doctor: ExtractedField = Field(default_factory=ExtractedField)
    medicines: list[ExtractedMedicineItem] = Field(default_factory=list)
    requires_manual_review: bool = True
    warnings: list[str] = Field(default_factory=list)


class ReviewedMedicineInput(BaseModel):
    """User-reviewed medicine details saved during prescription review."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=150)
    generic_name: str | None = Field(default=None, max_length=150)
    strength: str | None = Field(default=None, max_length=100)
    dosage_instructions: str | None = Field(default=None, max_length=500)
    frequency: str | None = Field(default=None, max_length=200)
    duration: str | None = Field(default=None, max_length=200)
    route_of_administration: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class PrescriptionReviewRequest(BaseModel):
    """User corrections and confirmations for extracted prescription information."""

    model_config = ConfigDict(extra="forbid")

    prescription_date: date | None = None
    prescribing_doctor: str | None = Field(default=None, max_length=150)
    medicines: list[ReviewedMedicineInput] = Field(..., min_length=1)
    notes: str | None = Field(default=None, max_length=1000)


class ReviewedPrescriptionData(BaseModel):
    """Stored user-confirmed values kept separate from original OCR extraction."""

    prescription_date: date | None = None
    prescribing_doctor: str | None = None
    medicines: list[ReviewedMedicineInput] = Field(default_factory=list)
    notes: str | None = None
    reviewed_at: datetime


class PrescriptionConfirmRequest(BaseModel):
    """Explicit user confirmation request."""

    model_config = ConfigDict(extra="forbid")

    add_to_medicines: bool = False
    acknowledged_safety_disclaimer: bool = False


class PrescriptionResponse(BaseModel):
    """Public representation of a prescription record (never exposes server paths)."""

    id: str
    owner_user_id: str
    family_profile_id: str | None = None
    original_filename: str
    mime_type: str
    file_size_bytes: int
    page_count: int = 0
    uploaded_at: datetime
    ocr_text: str = ""
    ocr_pages: list[OCRPageResult] = Field(default_factory=list)
    original_extraction: PrescriptionExtraction = Field(
        default_factory=PrescriptionExtraction
    )
    reviewed_extraction: ReviewedPrescriptionData | None = None
    prescription_date: date | None = None
    processing_status: PrescriptionStatus
    verification_status: VerificationStatus
    error_message: str | None = None
    created_medicine_ids: list[str] = Field(default_factory=list)
    safety_note: str = (
        "OCR output is unverified and not medically authoritative. "
        "Please confirm all prescription details with your doctor or pharmacist."
    )
    created_at: datetime
    updated_at: datetime
