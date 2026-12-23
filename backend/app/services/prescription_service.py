"""Async MongoDB business logic for Prescription Intelligence workflow."""

import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, UploadFile, status
from pymongo import DESCENDING, ReturnDocument

from app.database import get_collection
from app.schemas.medicine import MedicineDataSource, MedicineStatus
from app.schemas.prescription import (
    OCRPageResult,
    PrescriptionConfirmRequest,
    PrescriptionExtraction,
    PrescriptionResponse,
    PrescriptionReviewRequest,
    PrescriptionStatus,
    ReviewedPrescriptionData,
    VerificationStatus,
)
from app.services.ocr_service import (
    extract_text_from_document,
    parse_prescription_text,
)
from app.utils.file_validation import (
    delete_stored_file,
    resolve_stored_file,
    validate_and_save_prescription_upload,
)

logger = logging.getLogger(__name__)


def _parse_object_id(value: str, label: str = "prescription_id") -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


def _from_iso_date(value: Any) -> date | None:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return value


def _serialize_prescription(doc: dict[str, Any]) -> PrescriptionResponse:
    ocr_pages = [OCRPageResult(**p) for p in doc.get("ocr_pages", [])]
    original_extraction = PrescriptionExtraction(
        **doc.get("original_extraction", {})
    )
    reviewed_raw = doc.get("reviewed_extraction")
    reviewed_extraction = (
        ReviewedPrescriptionData(
            prescription_date=_from_iso_date(reviewed_raw.get("prescription_date")),
            prescribing_doctor=reviewed_raw.get("prescribing_doctor"),
            medicines=reviewed_raw.get("medicines", []),
            notes=reviewed_raw.get("notes"),
            reviewed_at=reviewed_raw["reviewed_at"],
        )
        if reviewed_raw
        else None
    )

    return PrescriptionResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        family_profile_id=doc.get("family_profile_id"),
        original_filename=doc["original_filename"],
        mime_type=doc["mime_type"],
        file_size_bytes=int(doc.get("file_size_bytes", 0)),
        page_count=int(doc.get("page_count", 0)),
        uploaded_at=doc["uploaded_at"],
        ocr_text=doc.get("ocr_text", ""),
        ocr_pages=ocr_pages,
        original_extraction=original_extraction,
        reviewed_extraction=reviewed_extraction,
        prescription_date=_from_iso_date(doc.get("prescription_date")),
        processing_status=PrescriptionStatus(
            doc.get("processing_status", PrescriptionStatus.UPLOADED)
        ),
        verification_status=VerificationStatus(
            doc.get("verification_status", VerificationStatus.UNVERIFIED)
        ),
        error_message=doc.get("error_message"),
        created_medicine_ids=doc.get("created_medicine_ids", []),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def _verify_family_profile_ownership(
    owner_user_id: str,
    family_profile_id: str | None,
) -> None:
    if family_profile_id is None:
        return
    cleaned = family_profile_id.strip()
    if not cleaned:
        return
    profile_oid = _parse_object_id(cleaned, label="family_profile_id")
    exists = await get_collection("family_profiles").find_one(
        {"_id": profile_oid, "owner_user_id": owner_user_id},
        {"_id": 1},
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family profile not found.",
        )


async def _run_ocr_and_update(doc: dict[str, Any]) -> dict[str, Any]:
    """Run OCR & structured extraction on a stored prescription record."""
    collection = get_collection("prescriptions")
    object_id = doc["_id"]
    now = datetime.now(UTC)

    await collection.update_one(
        {"_id": object_id},
        {
            "$set": {
                "processing_status": PrescriptionStatus.PROCESSING.value,
                "updated_at": now,
            }
        },
    )

    file_path = resolve_stored_file(doc["storage_filename"])
    pages, combined_text, error_msg = extract_text_from_document(
        file_path,
        doc["mime_type"],
    )

    conf_values = [p.confidence for p in pages if p.confidence is not None]
    mean_conf = (
        round(sum(conf_values) / len(conf_values), 3) if conf_values else None
    )

    if error_msg and not combined_text:
        new_status = PrescriptionStatus.FAILED
        new_verif = VerificationStatus.NEEDS_REVIEW
        extraction = PrescriptionExtraction(
            requires_manual_review=True,
            warnings=[error_msg],
        )
    else:
        extraction = parse_prescription_text(combined_text, overall_confidence=mean_conf)
        new_status = (
            PrescriptionStatus.NEEDS_REVIEW
            if extraction.requires_manual_review
            else PrescriptionStatus.PROCESSED
        )
        new_verif = VerificationStatus.NEEDS_REVIEW

    extracted_date_iso: str | None = None
    if extraction.prescription_date.value:
        extracted_date_iso = extraction.prescription_date.value

    updated = await collection.find_one_and_update(
        {"_id": object_id},
        {
            "$set": {
                "page_count": len(pages),
                "ocr_text": combined_text,
                "ocr_pages": [p.model_dump() for p in pages],
                "original_extraction": extraction.model_dump(mode="json"),
                "prescription_date": doc.get("prescription_date") or extracted_date_iso,
                "processing_status": new_status.value,
                "verification_status": (
                    doc.get("verification_status")
                    if doc.get("reviewed_extraction")
                    else new_verif.value
                ),
                "error_message": error_msg,
                "updated_at": datetime.now(UTC),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    assert updated is not None
    logger.info("Processed prescription record (status=%s).", new_status.value)
    return updated


async def upload_prescription(
    owner_user_id: str,
    upload: UploadFile,
    family_profile_id: str | None = None,
) -> PrescriptionResponse:
    """Validate, store securely, persist metadata, and run initial OCR."""
    clean_profile_id = (
        family_profile_id.strip() if family_profile_id and family_profile_id.strip() else None
    )
    await _verify_family_profile_ownership(owner_user_id, clean_profile_id)

    original_name, storage_filename, mime_type, size_bytes = (
        await validate_and_save_prescription_upload(upload)
    )

    now = datetime.now(UTC)
    document: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "family_profile_id": clean_profile_id,
        "original_filename": original_name,
        "storage_filename": storage_filename,
        "mime_type": mime_type,
        "file_size_bytes": size_bytes,
        "page_count": 0,
        "uploaded_at": now,
        "ocr_text": "",
        "ocr_pages": [],
        "original_extraction": PrescriptionExtraction().model_dump(mode="json"),
        "reviewed_extraction": None,
        "prescription_date": None,
        "processing_status": PrescriptionStatus.UPLOADED.value,
        "verification_status": VerificationStatus.UNVERIFIED.value,
        "error_message": None,
        "created_medicine_ids": [],
        "created_at": now,
        "updated_at": now,
    }

    collection = get_collection("prescriptions")
    result = await collection.insert_one(document)
    document["_id"] = result.inserted_id

    updated = await _run_ocr_and_update(document)
    return _serialize_prescription(updated)


async def list_prescriptions(owner_user_id: str) -> list[PrescriptionResponse]:
    """List all prescriptions owned by the authenticated user (newest first)."""
    cursor = get_collection("prescriptions").find(
        {"owner_user_id": owner_user_id}
    ).sort("uploaded_at", DESCENDING)
    docs = await cursor.to_list(length=None)
    return [_serialize_prescription(doc) for doc in docs]


async def get_prescription(
    owner_user_id: str,
    prescription_id: str,
) -> PrescriptionResponse:
    """Retrieve a single prescription after verifying ownership."""
    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    return _serialize_prescription(doc)


async def get_prescription_document_info(
    owner_user_id: str,
    prescription_id: str,
) -> tuple[Path, str, str]:
    """Verify ownership and return (file_path, mime_type, original_filename)."""
    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"storage_filename": 1, "mime_type": 1, "original_filename": 1},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    file_path = resolve_stored_file(doc["storage_filename"])
    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription document file is missing.",
        )
    return file_path, doc["mime_type"], doc["original_filename"]


async def process_prescription(
    owner_user_id: str,
    prescription_id: str,
) -> PrescriptionResponse:
    """Run or rerun OCR extraction on an owned prescription."""
    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    updated = await _run_ocr_and_update(doc)
    return _serialize_prescription(updated)


async def review_prescription(
    owner_user_id: str,
    prescription_id: str,
    payload: PrescriptionReviewRequest,
) -> PrescriptionResponse:
    """Save user-reviewed corrections separately from original OCR extraction."""
    object_id = _parse_object_id(prescription_id)
    collection = get_collection("prescriptions")
    now = datetime.now(UTC)

    reviewed_doc: dict[str, Any] = {
        "prescription_date": (
            payload.prescription_date.isoformat()
            if payload.prescription_date is not None
            else None
        ),
        "prescribing_doctor": payload.prescribing_doctor,
        "medicines": [item.model_dump() for item in payload.medicines],
        "notes": payload.notes,
        "reviewed_at": now,
    }

    update_fields: dict[str, Any] = {
        "reviewed_extraction": reviewed_doc,
        "verification_status": VerificationStatus.REVIEWED.value,
        "processing_status": PrescriptionStatus.PROCESSED.value,
        "updated_at": now,
    }
    if payload.prescription_date is not None:
        update_fields["prescription_date"] = payload.prescription_date.isoformat()

    updated = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": update_fields},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    return _serialize_prescription(updated)


async def confirm_prescription(
    owner_user_id: str,
    prescription_id: str,
    payload: PrescriptionConfirmRequest,
) -> PrescriptionResponse:
    """Confirm a reviewed prescription and optionally add medicines to the list.

    Never auto-adds OCR output to medicines before explicit confirmation.
    """
    object_id = _parse_object_id(prescription_id)
    collection = get_collection("prescriptions")
    doc = await collection.find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )

    reviewed = doc.get("reviewed_extraction")
    if not reviewed or not reviewed.get("medicines"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Prescription must be reviewed with at least one medicine entry before confirmation.",
        )

    if payload.add_to_medicines and not payload.acknowledged_safety_disclaimer:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please acknowledge the safety disclaimer before adding medicines.",
        )

    now = datetime.now(UTC)
    created_ids: list[str] = list(doc.get("created_medicine_ids", []))

    if payload.add_to_medicines and not created_ids:
        medicines_col = get_collection("medicines")
        for item in reviewed["medicines"]:
            med_doc: dict[str, Any] = {
                "owner_user_id": owner_user_id,
                "family_profile_id": doc.get("family_profile_id"),
                "name": item["name"],
                "generic_name": item.get("generic_name"),
                "category": None,
                "dosage_strength": item.get("strength"),
                "dosage_instructions": item.get("dosage_instructions"),
                "frequency": item.get("frequency"),
                "duration": item.get("duration"),
                "start_date": None,
                "end_date": None,
                "stock_quantity": 0,
                "stock_unit": "tablets",
                "low_stock_threshold": 5,
                "expiry_date": None,
                "notes": item.get("notes") or "Added from user-confirmed prescription.",
                "status": MedicineStatus.ACTIVE.value,
                "data_source": MedicineDataSource.PRESCRIPTION_EXTRACTED.value,
                "created_at": now,
                "updated_at": now,
            }
            ins = await medicines_col.insert_one(med_doc)
            created_ids.append(str(ins.inserted_id))

    updated = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {
            "$set": {
                "processing_status": PrescriptionStatus.CONFIRMED.value,
                "verification_status": VerificationStatus.CONFIRMED.value,
                "created_medicine_ids": created_ids,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    assert updated is not None
    return _serialize_prescription(updated)


async def delete_prescription(
    owner_user_id: str,
    prescription_id: str,
) -> None:
    """Delete an owned prescription record and its associated stored file."""
    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one_and_delete(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    storage_filename = doc.get("storage_filename")
    if isinstance(storage_filename, str) and storage_filename:
        delete_stored_file(storage_filename)
