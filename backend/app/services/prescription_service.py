"""Async MongoDB business logic for Prescription Intelligence workflow."""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, UploadFile, status
from pymongo import DESCENDING, ReturnDocument

from app.config import settings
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
    structure_prescription_with_optional_groq,
)
from app.services.reminder_service import (
    parse_frequency_and_duration,
    sync_confirmed_prescription_reminders,
)
from app.utils.file_validation import (
    delete_stored_file,
    resolve_stored_file,
    validate_and_save_prescription_upload,
)

logger = logging.getLogger(__name__)
_background_ocr_tasks: set[asyncio.Task[None]] = set()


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
    local_ocr_raw = doc.get("local_ocr_extraction")
    local_ocr_extraction = (
        PrescriptionExtraction(**local_ocr_raw) if isinstance(local_ocr_raw, dict) else None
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
        local_ocr_extraction=local_ocr_extraction,
        reviewed_extraction=reviewed_extraction,
        prescription_date=_from_iso_date(doc.get("prescription_date")),
        processing_status=PrescriptionStatus(
            doc.get("processing_status", PrescriptionStatus.UPLOADED)
        ),
        processing_stage=doc.get("processing_stage"),
        verification_status=VerificationStatus(
            doc.get("verification_status", VerificationStatus.UNVERIFIED)
        ),
        error_message=doc.get("error_message"),
        created_medicine_ids=doc.get("created_medicine_ids", []),
        created_reminder_ids=doc.get("created_reminder_ids", []),
        skipped_reminder_medicines=doc.get("skipped_reminder_medicines", []),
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


async def _update_processing_stage(
    collection: Any,
    object_id: ObjectId,
    stage: str,
) -> None:
    try:
        await collection.update_one(
            {"_id": object_id},
            {"$set": {"processing_stage": stage, "updated_at": datetime.now(UTC)}},
        )
    except Exception:
        pass


def _extract_and_cleanup_temp(
    target_path: Path,
    mime_type: str,
    on_stage: Callable[[str], None],
    temp_path: Path | None,
) -> tuple[list[Any], str, str | None]:
    """Run OCR in a worker thread and delete any temporary copy only after it finishes."""
    try:
        return extract_text_from_document(target_path, mime_type, on_stage)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning(
                    "Failed to delete temporary OCR file (%s).",
                    type(exc).__name__,
                )


async def _mark_prescription_ocr_interrupted(
    collection: Any,
    object_id: ObjectId,
    doc: dict[str, Any],
    *,
    stage: str = "cancelled",
    error_message: str = "OCR processing was cancelled. You can retry processing.",
) -> None:
    """Persist a retryable interrupted/failed state so records never stay stuck in PROCESSING."""
    try:
        await collection.update_one(
            {
                "_id": object_id,
                "processing_status": PrescriptionStatus.PROCESSING.value,
            },
            {
                "$set": {
                    "processing_status": PrescriptionStatus.FAILED.value,
                    "processing_stage": stage,
                    "verification_status": (
                        doc.get("verification_status")
                        if doc.get("reviewed_extraction")
                        else VerificationStatus.NEEDS_REVIEW.value
                    ),
                    "error_message": error_message,
                    "updated_at": datetime.now(UTC),
                }
            },
        )
    except Exception as exc:
        logger.warning(
            "Failed to persist interrupted OCR status for prescription %s (%s).",
            object_id,
            type(exc).__name__,
        )


async def _run_ocr_and_update(doc: dict[str, Any]) -> dict[str, Any] | None:
    """Run OCR & structured extraction on a stored prescription record.

    Returns None if the prescription record was deleted before or during OCR.
    """
    collection = get_collection("prescriptions")
    object_id = doc["_id"]
    now = datetime.now(UTC)
    loop = asyncio.get_running_loop()

    claim = await collection.update_one(
        {"_id": object_id},
        {
            "$set": {
                "processing_status": PrescriptionStatus.PROCESSING.value,
                "processing_stage": "preparing_document",
                "error_message": None,
                "updated_at": now,
            }
        },
    )
    if claim.matched_count == 0:
        logger.info("Skipping OCR because prescription %s no longer exists.", object_id)
        return None

    last_stage = "preparing_document"

    def _on_stage(stage: str) -> None:
        nonlocal last_stage
        if stage == last_stage:
            return
        last_stage = stage
        try:
            asyncio.run_coroutine_threadsafe(
                _update_processing_stage(collection, object_id, stage),
                loop,
            )
        except Exception:
            pass

    total_t0 = time.perf_counter()
    storage_backend = (doc.get("storage_backend") or "local").strip().lower()
    storage_ref = doc.get("storage_reference") or doc["storage_filename"]
    tmp_ocr_path: Path | None = None
    handed_off_to_worker = False

    # Local extraction pipeline:
    # 1. Digital PDF -> native text via PyMuPDF
    # 2. Scanned PDF / image -> local CPU TrOCR (printed + handwritten, table-aware)
    t_local0 = time.perf_counter()
    try:
        try:
            if storage_backend == "supabase":
                from app.services.storage_service import read_private_document_bytes

                raw_bytes = await read_private_document_bytes(storage_backend, storage_ref)
                tmp_ocr_path = resolve_stored_file(
                    f"_ocr_tmp_{uuid4().hex}_{Path(doc['storage_filename']).name}"
                )
                tmp_ocr_path.write_bytes(raw_bytes)
                file_path = tmp_ocr_path
            else:
                file_path = resolve_stored_file(doc["storage_filename"])

            # Once passed to asyncio.to_thread, only the worker thread may unlink tmp_ocr_path.
            handed_off_to_worker = True
            pages, combined_text, error_msg = await asyncio.to_thread(
                _extract_and_cleanup_temp,
                file_path,
                doc["mime_type"],
                _on_stage,
                tmp_ocr_path,
            )
        finally:
            if tmp_ocr_path is not None and not handed_off_to_worker:
                tmp_ocr_path.unlink(missing_ok=True)
        local_ocr_ms = round((time.perf_counter() - t_local0) * 1000, 1)

        conf_values = [p.confidence for p in pages if p.confidence is not None]
        mean_conf = (
            round(sum(conf_values) / len(conf_values), 3) if conf_values else None
        )
        used_trocr = any(p.method.startswith("trocr") for p in pages)
        local_ocr_backup: dict[str, Any] | None = None

        t_parse0 = time.perf_counter()
        if error_msg and not combined_text:
            new_status = PrescriptionStatus.FAILED
            new_stage = "failed"
            new_verif = VerificationStatus.NEEDS_REVIEW
            extraction = PrescriptionExtraction(
                requires_manual_review=True,
                warnings=[error_msg],
                structuring_method="local_parser",
                structuring_status="empty_ocr_text",
            )
        else:
            await _update_processing_stage(collection, object_id, "identifying_medicine_details")
            extraction = await structure_prescription_with_optional_groq(
                combined_text,
                overall_confidence=mean_conf,
                from_uncalibrated_ocr=used_trocr,
            )
            # Keep the deterministic local OCR extraction separate whenever Groq text structuring succeeds
            if extraction.structuring_method == "groq_text_structuring":
                local_parsed = parse_prescription_text(
                    combined_text,
                    overall_confidence=mean_conf,
                    from_uncalibrated_ocr=used_trocr,
                )
                local_parsed.structuring_method = "local_parser"
                local_parsed.structuring_status = "preserved_before_groq"
                local_ocr_backup = local_parsed.model_dump(mode="json")

        parsing_ms = round((time.perf_counter() - t_parse0) * 1000, 1)
        total_ms = round((time.perf_counter() - total_t0) * 1000, 1)
        extraction.timings_ms = {
            "local_ocr_ms": local_ocr_ms,
            "parsing_ms": parsing_ms,
            "total_ms": total_ms,
        }

        if not (error_msg and not combined_text):
            await _update_processing_stage(collection, object_id, "preparing_review")
            new_status = (
                PrescriptionStatus.NEEDS_REVIEW
                if extraction.requires_manual_review
                else PrescriptionStatus.PROCESSED
            )
            new_stage = "completed"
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
                    "local_ocr_extraction": local_ocr_backup,
                    "prescription_date": doc.get("prescription_date") or extracted_date_iso,
                    "processing_status": new_status.value,
                    "processing_stage": new_stage,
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
    except asyncio.CancelledError:
        logger.info("OCR processing cancelled for prescription %s; marking retryable.", object_id)
        try:
            await asyncio.wait_for(
                asyncio.shield(
                    _mark_prescription_ocr_interrupted(collection, object_id, doc)
                ),
                timeout=2.0,
            )
        except Exception:
            pass
        raise
    except Exception as exc:
        logger.warning(
            "OCR processing failed for prescription %s (%s); marking as failed/retryable.",
            object_id,
            type(exc).__name__,
        )
        try:
            updated = await collection.find_one_and_update(
                {"_id": object_id},
                {
                    "$set": {
                        "processing_status": PrescriptionStatus.FAILED.value,
                        "processing_stage": "failed",
                        "verification_status": (
                            doc.get("verification_status")
                            if doc.get("reviewed_extraction")
                            else VerificationStatus.NEEDS_REVIEW.value
                        ),
                        "error_message": "OCR processing encountered an unexpected error. You can retry processing.",
                        "updated_at": datetime.now(UTC),
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
        except Exception as db_exc:
            logger.warning(
                "Failed to persist OCR failure status for prescription %s (%s).",
                object_id,
                type(db_exc).__name__,
            )
            raise exc from db_exc
        if updated is None:
            logger.info("Prescription %s was deleted during OCR failure handling.", object_id)
            return None
        return updated

    if updated is None:
        logger.info("Prescription %s was deleted while OCR was running; discarding result.", object_id)
        return None
    logger.info("Processed prescription record (status=%s).", new_status.value)
    return updated


async def _safe_background_ocr(doc: dict[str, Any]) -> None:
    try:
        await _run_ocr_and_update(doc)
    except asyncio.CancelledError:
        logger.info("Background OCR task cancelled for prescription %s.", doc.get("_id"))
        raise
    except Exception as exc:
        logger.warning("Background OCR execution failed (%s).", type(exc).__name__)
        try:
            await get_collection("prescriptions").update_one(
                {"_id": doc["_id"]},
                {
                    "$set": {
                        "processing_status": PrescriptionStatus.FAILED.value,
                        "processing_stage": "failed",
                        "error_message": "OCR processing encountered an unexpected error.",
                        "updated_at": datetime.now(UTC),
                    }
                },
            )
        except Exception:
            pass


def _spawn_ocr_task(doc: dict[str, Any]) -> None:
    task = asyncio.create_task(_safe_background_ocr(doc))
    _background_ocr_tasks.add(task)
    task.add_done_callback(_background_ocr_tasks.discard)


async def recover_stale_processing_prescriptions(max_age_minutes: int = 15) -> int:
    """Transition prescriptions left in PROCESSING past max_age_minutes to a retryable failed state."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=max(1, max_age_minutes))
    result = await get_collection("prescriptions").update_many(
        {
            "processing_status": PrescriptionStatus.PROCESSING.value,
            "updated_at": {"$lt": cutoff},
        },
        {
            "$set": {
                "processing_status": PrescriptionStatus.FAILED.value,
                "processing_stage": "interrupted",
                "error_message": "OCR processing was interrupted before completion. You can retry processing.",
                "updated_at": now,
            }
        },
    )
    recovered = int(getattr(result, "modified_count", 0))
    if recovered:
        logger.warning("Recovered %d stale PROCESSING prescription(s) to retryable failed state.", recovered)
    return recovered


async def shutdown_background_ocr_tasks(timeout_seconds: float = 5.0) -> None:
    """Cancel and await any running background OCR tasks before closing MongoDB."""
    pending = [task for task in list(_background_ocr_tasks) if not task.done()]
    if not pending:
        return
    for task in pending:
        task.cancel()
    try:
        await asyncio.wait_for(
            asyncio.gather(*pending, return_exceptions=True),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        logger.warning(
            "Timed out waiting for %d background OCR task(s) to finish during shutdown.",
            sum(1 for task in pending if not task.done()),
        )


async def upload_prescription(
    owner_user_id: str,
    upload: UploadFile,
    family_profile_id: str | None = None,
    async_ocr: bool = False,
) -> PrescriptionResponse:
    """Validate, store securely, persist metadata, and run initial OCR."""
    clean_profile_id = (
        family_profile_id.strip() if family_profile_id and family_profile_id.strip() else None
    )
    await _verify_family_profile_ownership(owner_user_id, clean_profile_id)

    original_name, storage_filename, mime_type, size_bytes = (
        await validate_and_save_prescription_upload(upload)
    )
    local_saved = resolve_stored_file(storage_filename)
    storage_backend = "local"
    storage_reference = storage_filename
    remote_uploaded = False
    try:
        if settings.is_supabase_storage_configured or settings.STORAGE_BACKEND.strip().lower() == "supabase":
            from app.services.storage_service import store_private_document

            raw_bytes = local_saved.read_bytes()
            storage_backend, storage_reference = await store_private_document(
                owner_user_id,
                storage_filename,
                raw_bytes,
                mime_type,
                folder="prescriptions",
            )
            if storage_backend == "supabase":
                remote_uploaded = True
                local_saved.unlink(missing_ok=True)
    except Exception:
        if remote_uploaded:
            try:
                from app.services.storage_service import delete_private_document

                await delete_private_document("supabase", storage_reference)
            except Exception as cleanup_exc:
                logger.warning(
                    "Remote upload rollback cleanup failed (%s).",
                    type(cleanup_exc).__name__,
                )
        # Only clean up the freshly created temp file from this upload.
        try:
            delete_stored_file(storage_filename)
        except Exception as cleanup_exc:
            logger.warning(
                "Local upload rollback cleanup failed (%s).",
                type(cleanup_exc).__name__,
            )
        raise

    now = datetime.now(UTC)
    document: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "family_profile_id": clean_profile_id,
        "original_filename": original_name,
        "storage_filename": storage_filename,
        "storage_backend": storage_backend,
        "storage_reference": storage_reference,
        "mime_type": mime_type,
        "file_size_bytes": size_bytes,
        "page_count": 0,
        "uploaded_at": now,
        "ocr_text": "",
        "ocr_pages": [],
        "original_extraction": PrescriptionExtraction().model_dump(mode="json"),
        "reviewed_extraction": None,
        "prescription_date": None,
        "processing_status": PrescriptionStatus.PROCESSING.value if async_ocr else PrescriptionStatus.UPLOADED.value,
        "processing_stage": "preparing_document" if async_ocr else None,
        "verification_status": VerificationStatus.UNVERIFIED.value,
        "error_message": None,
        "created_medicine_ids": [],
        "created_at": now,
        "updated_at": now,
    }

    collection = get_collection("prescriptions")
    try:
        result = await collection.insert_one(document)
    except Exception:
        try:
            if remote_uploaded:
                from app.services.storage_service import delete_private_document

                await delete_private_document("supabase", storage_reference)
            else:
                delete_stored_file(storage_filename)
        except Exception as cleanup_exc:
            logger.warning("Upload rollback cleanup failed (%s).", type(cleanup_exc).__name__)
        raise
    document["_id"] = result.inserted_id

    if async_ocr:
        _spawn_ocr_task(document)
        return _serialize_prescription(document)

    updated = await _run_ocr_and_update(document)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription was deleted during processing.",
        )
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


async def get_prescription_document_bytes(
    owner_user_id: str,
    prescription_id: str,
) -> tuple[bytes, str, str]:
    """Verify ownership and return (bytes, mime_type, original_filename) from durable storage."""
    from app.services.storage_service import read_private_document_bytes

    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"storage_backend": 1, "storage_reference": 1, "storage_filename": 1, "mime_type": 1, "original_filename": 1},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )
    backend = doc.get("storage_backend") or "local"
    ref = doc.get("storage_reference") or doc["storage_filename"]
    content = await read_private_document_bytes(backend, ref)
    return content, doc["mime_type"], doc["original_filename"]


async def get_prescription_signed_url(
    owner_user_id: str,
    prescription_id: str,
) -> dict[str, Any]:
    """Return a short-lived signed URL when backed by Supabase Storage."""
    from app.services.storage_service import create_signed_document_url

    object_id = _parse_object_id(prescription_id)
    doc = await get_collection("prescriptions").find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"storage_backend": 1, "storage_reference": 1, "storage_filename": 1},
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prescription not found.")
    backend = doc.get("storage_backend") or "local"
    ref = doc.get("storage_reference") or doc["storage_filename"]
    signed = await create_signed_document_url(backend, ref)
    return {
        "storage_backend": backend,
        "signed_url": signed,
        "expires_in_seconds": settings.STORAGE_SIGNED_URL_TTL_SECONDS if signed else None,
        "fallback_endpoint": f"/prescriptions/{prescription_id}/document",
    }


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
    async_ocr: bool = False,
) -> PrescriptionResponse:
    """Run or rerun OCR extraction on an owned prescription."""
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
    if async_ocr:
        updated = await collection.find_one_and_update(
            {"_id": object_id, "owner_user_id": owner_user_id},
            {
                "$set": {
                    "processing_status": PrescriptionStatus.PROCESSING.value,
                    "processing_stage": "preparing_document",
                    "error_message": None,
                    "updated_at": datetime.now(UTC),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        assert updated is not None
        _spawn_ocr_task(updated)
        return _serialize_prescription(updated)

    updated = await _run_ocr_and_update(doc)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription was deleted during processing.",
        )
    return _serialize_prescription(updated)


def _normalize_item_key(name: str | None, strength: str | None = None) -> tuple[str, str]:
    return ((name or "").strip().lower(), (strength or "").strip().lower())


def _assign_reviewed_item_ids(
    incoming_items: list[dict[str, Any]],
    previous_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Preserve explicit/legacy stable item_id values and assign new IDs for added entries."""
    seen_explicit: set[str] = set()
    for item in incoming_items:
        raw_id = item.get("item_id")
        if raw_id is not None:
            cleaned = str(raw_id).strip()
            if cleaned:
                if cleaned in seen_explicit:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Duplicate medicine item_id '{cleaned}' in prescription review.",
                    )
                seen_explicit.add(cleaned)
                item["item_id"] = cleaned
            else:
                item["item_id"] = None

    # Build lookup of previous items with IDs that aren't already claimed by explicit IDs
    prev_by_key: dict[tuple[str, str], list[str]] = {}
    for prev in previous_items:
        pid = prev.get("item_id")
        if isinstance(pid, str) and pid.strip() and pid.strip() not in seen_explicit:
            key = _normalize_item_key(prev.get("name"), prev.get("strength"))
            prev_by_key.setdefault(key, []).append(pid.strip())

    used_fallback: set[str] = set()
    for item in incoming_items:
        if item.get("item_id"):
            continue
        key = _normalize_item_key(item.get("name"), item.get("strength"))
        candidates = [cid for cid in prev_by_key.get(key, []) if cid not in used_fallback]
        if len(candidates) == 1:
            item["item_id"] = candidates[0]
            used_fallback.add(candidates[0])
        else:
            item["item_id"] = f"rxm_{uuid4().hex}"

    return incoming_items


async def _sync_confirmed_medicines(
    owner_user_id: str,
    prescription_id: str,
    doc: dict[str, Any],
    reviewed: dict[str, Any],
    now: datetime,
    *,
    override_start_date: date | None = None,
    preserve_reminders_for_removed_medicines: bool = False,
) -> list[str]:
    """Create or safely update linked medicines for a confirmed prescription by stable identity."""
    medicines_col = get_collection("medicines")
    rem_col = get_collection("reminders")
    existing_ids: list[str] = [
        mid for mid in (doc.get("created_medicine_ids") or []) if isinstance(mid, str)
    ]

    # Load all existing linked medicine records
    existing_oids: list[ObjectId] = []
    for mid in existing_ids:
        try:
            existing_oids.append(ObjectId(mid))
        except InvalidId:
            continue

    existing_docs: list[dict[str, Any]] = []
    if existing_oids:
        existing_docs = await medicines_col.find(
            {"_id": {"$in": existing_oids}, "owner_user_id": owner_user_id}
        ).to_list(length=None)

    existing_by_id: dict[str, dict[str, Any]] = {str(d["_id"]): d for d in existing_docs}
    existing_docs_by_item_id: dict[str, list[dict[str, Any]]] = {}
    legacy_docs: list[dict[str, Any]] = []
    for d in existing_docs:
        pid = d.get("prescription_item_id")
        if isinstance(pid, str) and pid.strip():
            existing_docs_by_item_id.setdefault(pid.strip(), []).append(d)
        else:
            legacy_docs.append(d)

    duplicate_item_ids = sorted(
        pid for pid, docs in existing_docs_by_item_id.items() if len(docs) > 1
    )
    if duplicate_item_ids:
        logger.warning(
            "Duplicate prescription_item_id(s) %s found on prescription %s; refusing unsafe overwrite.",
            duplicate_item_ids,
            prescription_id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Duplicate medicine item identifiers exist for this prescription. "
                "Please resolve duplicate records before editing."
            ),
        )

    existing_by_item_id: dict[str, dict[str, Any]] = {
        pid: docs[0] for pid, docs in existing_docs_by_item_id.items()
    }

    reviewed_items = list(reviewed.get("medicines") or [])
    matched_med_ids: list[str | None] = [None] * len(reviewed_items)
    claimed_doc_ids: set[str] = set()

    # Pass 1: exact match by stable prescription_item_id
    for idx, item in enumerate(reviewed_items):
        raw_item_id = item.get("item_id")
        item_id = raw_item_id.strip() if isinstance(raw_item_id, str) and raw_item_id.strip() else None
        if item_id and item_id in existing_by_item_id:
            target_doc = existing_by_item_id[item_id]
            target_id = str(target_doc["_id"])
            matched_med_ids[idx] = target_id
            claimed_doc_ids.add(target_id)

    # Pass 2: legacy fallback (docs without prescription_item_id) by unique normalized (name, strength)
    # Deliberately avoids unsafe name-only matching so distinct strengths/forms are never overwritten.
    if legacy_docs:
        legacy_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for d in legacy_docs:
            did = str(d["_id"])
            if did in claimed_doc_ids:
                continue
            key = _normalize_item_key(d.get("name"), d.get("dosage_strength"))
            legacy_by_key.setdefault(key, []).append(d)

        incoming_key_counts: dict[tuple[str, str], int] = {}
        for idx, item in enumerate(reviewed_items):
            if matched_med_ids[idx] is None:
                key = _normalize_item_key(item.get("name"), item.get("strength"))
                incoming_key_counts[key] = incoming_key_counts.get(key, 0) + 1

        for idx, item in enumerate(reviewed_items):
            if matched_med_ids[idx] is not None:
                continue
            key = _normalize_item_key(item.get("name"), item.get("strength"))
            candidates = [d for d in legacy_by_key.get(key, []) if str(d["_id"]) not in claimed_doc_ids]
            if len(candidates) == 1 and incoming_key_counts.get(key) == 1:
                target_id = str(candidates[0]["_id"])
                matched_med_ids[idx] = target_id
                claimed_doc_ids.add(target_id)

    new_ids: list[str] = []

    rx_date_val: date | None = None
    if isinstance(doc.get("prescription_date"), str):
        try:
            rx_date_val = date.fromisoformat(doc["prescription_date"])
        except ValueError:
            rx_date_val = None

    for idx, item in enumerate(reviewed_items):
        raw_item_id = item.get("item_id")
        item_id = raw_item_id.strip() if isinstance(raw_item_id, str) and raw_item_id.strip() else f"rxm_{uuid4().hex}"
        item["item_id"] = item_id

        item_start: date | None = None
        if item.get("start_date"):
            raw_s = item["start_date"]
            item_start = raw_s if isinstance(raw_s, date) else _from_iso_date(raw_s)
        if item_start is None:
            item_start = override_start_date
        if item_start is None:
            item_start = rx_date_val

        _, _, _, computed_end = parse_frequency_and_duration(
            item.get("frequency"),
            item.get("duration"),
            item_start,
            frequency_pattern=item.get("frequency_pattern"),
        )
        item_end: date | None = None
        if item.get("end_date"):
            raw_e = item["end_date"]
            item_end = raw_e if isinstance(raw_e, date) else _from_iso_date(raw_e)
        if item_end is None:
            item_end = computed_end

        med_fields: dict[str, Any] = {
            "family_profile_id": doc.get("family_profile_id"),
            "name": item["name"],
            "generic_name": item.get("generic_name"),
            "dosage_strength": item.get("strength"),
            "medicine_form": item.get("medicine_form"),
            "dose_per_administration": item.get("dose_per_administration"),
            "dosage_instructions": item.get("dosage_instructions"),
            "food_instructions": item.get("food_instructions"),
            "additional_instructions": item.get("additional_instructions"),
            "frequency_pattern": item.get("frequency_pattern"),
            "frequency": item.get("frequency"),
            "morning_dose": item.get("morning_dose"),
            "afternoon_dose": item.get("afternoon_dose"),
            "evening_dose": item.get("evening_dose"),
            "bedtime_dose": item.get("bedtime_dose"),
            "duration": item.get("duration"),
            "start_date": item_start.isoformat() if item_start else None,
            "end_date": item_end.isoformat() if item_end else None,
            "notes": item.get("notes") or "Added from user-confirmed prescription.",
            "data_source": MedicineDataSource.PRESCRIPTION_EXTRACTED.value,
            "prescription_id": prescription_id,
            "prescription_item_id": item_id,
            "updated_at": now,
        }

        matched_mid = matched_med_ids[idx]
        updated_existing = False
        if matched_mid is not None and matched_mid in existing_by_id:
            target_doc = existing_by_id[matched_mid]
            res = await medicines_col.update_one(
                {"_id": target_doc["_id"], "owner_user_id": owner_user_id},
                {"$set": med_fields},
            )
            if res.matched_count > 0:
                new_ids.append(matched_mid)
                updated_existing = True

        if not updated_existing:
            insert_doc: dict[str, Any] = {
                "owner_user_id": owner_user_id,
                "category": None,
                "stock_quantity": 0,
                "stock_unit": "tablets",
                "low_stock_threshold": 5,
                "expiry_date": None,
                "status": MedicineStatus.ACTIVE.value,
                "created_at": now,
                **med_fields,
            }
            ins = await medicines_col.insert_one(insert_doc)
            new_ids.append(str(ins.inserted_id))

    # Clean up or detach medicine records that were removed from the reviewed list
    stale_med_ids = [mid for mid in existing_ids if mid not in new_ids]
    for stale_mid in stale_med_ids:
        try:
            stale_oid = ObjectId(stale_mid)
        except InvalidId:
            continue

        if preserve_reminders_for_removed_medicines:
            rem_count = await rem_col.count_documents(
                {"owner_user_id": owner_user_id, "medicine_id": stale_mid}
            )
            if rem_count > 0:
                # Preserve user-configured reminders and keep the medicine record valid (no orphans)
                # by detaching it from this prescription rather than deleting it.
                await medicines_col.update_one(
                    {"_id": stale_oid, "owner_user_id": owner_user_id},
                    {
                        "$set": {
                            "prescription_id": None,
                            "prescription_item_id": None,
                            "updated_at": now,
                        }
                    },
                )
                continue

        await medicines_col.delete_one({"_id": stale_oid, "owner_user_id": owner_user_id})
        await rem_col.delete_many({"owner_user_id": owner_user_id, "medicine_id": stale_mid})

    return new_ids


async def review_prescription(
    owner_user_id: str,
    prescription_id: str,
    payload: PrescriptionReviewRequest,
) -> PrescriptionResponse:
    """Save user-reviewed corrections separately from original OCR extraction."""
    object_id = _parse_object_id(prescription_id)
    collection = get_collection("prescriptions")
    existing_doc = await collection.find_one(
        {"_id": object_id, "owner_user_id": owner_user_id},
    )
    if existing_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription not found.",
        )

    now = datetime.now(UTC)
    was_confirmed = (
        VerificationStatus(existing_doc.get("verification_status", VerificationStatus.UNVERIFIED))
        == VerificationStatus.CONFIRMED
    )

    previous_reviewed = existing_doc.get("reviewed_extraction") or {}
    previous_medicines = previous_reviewed.get("medicines") or []
    incoming_medicines = [item.model_dump(mode="json") for item in payload.medicines]
    incoming_medicines = _assign_reviewed_item_ids(incoming_medicines, previous_medicines)

    reviewed_doc: dict[str, Any] = {
        "prescription_date": (
            payload.prescription_date.isoformat()
            if payload.prescription_date is not None
            else None
        ),
        "prescribing_doctor": payload.prescribing_doctor,
        "medicines": incoming_medicines,
        "notes": payload.notes,
        "reviewed_at": now,
    }

    update_fields: dict[str, Any] = {
        "reviewed_extraction": reviewed_doc,
        "verification_status": (
            VerificationStatus.CONFIRMED.value
            if was_confirmed
            else VerificationStatus.REVIEWED.value
        ),
        "processing_status": (
            PrescriptionStatus.CONFIRMED.value
            if was_confirmed
            else PrescriptionStatus.PROCESSED.value
        ),
        "updated_at": now,
    }
    if payload.prescription_date is not None:
        update_fields["prescription_date"] = payload.prescription_date.isoformat()

    updated = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": update_fields},
        return_document=ReturnDocument.AFTER,
    )
    assert updated is not None

    # Always synchronize confirmed medicine records even when automatic reminders are disabled.
    if was_confirmed and updated.get("created_medicine_ids"):
        auto_reminders_enabled = bool(updated.get("auto_reminders_enabled"))
        synced_med_ids = await _sync_confirmed_medicines(
            owner_user_id,
            prescription_id,
            updated,
            reviewed_doc,
            now,
            preserve_reminders_for_removed_medicines=not auto_reminders_enabled,
        )
        updated = await collection.find_one_and_update(
            {"_id": object_id, "owner_user_id": owner_user_id},
            {
                "$set": {
                    "created_medicine_ids": synced_med_ids,
                    "reviewed_extraction": reviewed_doc,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        assert updated is not None

        # Only modify reminders automatically when automatic reminders are explicitly enabled.
        if auto_reminders_enabled:
            rem_ids, skipped_meds = await sync_confirmed_prescription_reminders(
                owner_user_id,
                prescription_id,
            )
            updated = await collection.find_one_and_update(
                {"_id": object_id, "owner_user_id": owner_user_id},
                {
                    "$set": {
                        "created_reminder_ids": rem_ids,
                        "skipped_reminder_medicines": skipped_meds,
                        "updated_at": now,
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
            assert updated is not None

    return _serialize_prescription(updated)


async def confirm_prescription(
    owner_user_id: str,
    prescription_id: str,
    payload: PrescriptionConfirmRequest,
) -> PrescriptionResponse:
    """Confirm a reviewed prescription and optionally add medicines and reminders.

    Never auto-adds OCR output before explicit review and confirmation, and never
    creates duplicate medicines or reminders when reconfirmed or edited.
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
    created_rem_ids: list[str] = list(doc.get("created_reminder_ids", []))
    skipped_rem_meds: list[str] = list(doc.get("skipped_reminder_medicines", []))

    if payload.add_to_medicines:
        created_ids = await _sync_confirmed_medicines(
            owner_user_id,
            prescription_id,
            doc,
            reviewed,
            now,
            override_start_date=payload.start_date,
        )

    update_set: dict[str, Any] = {
        "processing_status": PrescriptionStatus.CONFIRMED.value,
        "verification_status": VerificationStatus.CONFIRMED.value,
        "created_medicine_ids": created_ids,
        "auto_reminders_enabled": bool(payload.auto_create_reminders),
        "updated_at": now,
    }
    if payload.add_to_medicines:
        update_set["reviewed_extraction"] = reviewed

    updated = await collection.find_one_and_update(
        {"_id": object_id, "owner_user_id": owner_user_id},
        {"$set": update_set},
        return_document=ReturnDocument.AFTER,
    )
    assert updated is not None

    if payload.add_to_medicines and payload.auto_create_reminders and created_ids:
        created_rem_ids, skipped_rem_meds = await sync_confirmed_prescription_reminders(
            owner_user_id,
            prescription_id,
            timezone_name=payload.timezone,
            override_start_date=payload.start_date,
        )
        updated = await collection.find_one_and_update(
            {"_id": object_id, "owner_user_id": owner_user_id},
            {
                "$set": {
                    "created_reminder_ids": created_rem_ids,
                    "skipped_reminder_medicines": skipped_rem_meds,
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
    storage_backend = doc.get("storage_backend")
    storage_ref = doc.get("storage_reference") or doc.get("storage_filename")
    if isinstance(storage_ref, str) and storage_ref:
        from app.services.storage_service import delete_private_document

        await delete_private_document(storage_backend, storage_ref)
