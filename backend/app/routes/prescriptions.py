"""Prescription Intelligence API routes (JWT protected, owner-scoped)."""

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from app.routes.auth import get_current_user
from app.schemas.prescription import (
    PrescriptionConfirmRequest,
    PrescriptionResponse,
    PrescriptionReviewRequest,
)
from app.schemas.user import UserResponse
from app.services.prescription_service import (
    confirm_prescription,
    delete_prescription,
    get_prescription,
    get_prescription_document_info,
    list_prescriptions,
    process_prescription,
    review_prescription,
    upload_prescription,
)

router = APIRouter(prefix="/prescriptions", tags=["Prescriptions"])


@router.post(
    "/upload",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a prescription document and start OCR processing",
)
async def upload(
    file: UploadFile = File(...),
    family_profile_id: str | None = Form(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> PrescriptionResponse:
    """Upload a PDF/JPG/JPEG/PNG prescription and run initial OCR extraction."""
    return await upload_prescription(
        owner_user_id=current_user.id,
        upload=file,
        family_profile_id=family_profile_id,
    )


@router.get(
    "",
    response_model=list[PrescriptionResponse],
    status_code=status.HTTP_200_OK,
    summary="List prescriptions belonging to the authenticated user",
)
async def list_all(
    current_user: UserResponse = Depends(get_current_user),
) -> list[PrescriptionResponse]:
    """Return all prescriptions owned by the authenticated user."""
    return await list_prescriptions(current_user.id)


@router.get(
    "/{prescription_id}",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve prescription details and extraction results",
)
async def get_one(
    prescription_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> PrescriptionResponse:
    """Return a single prescription after verifying ownership."""
    return await get_prescription(current_user.id, prescription_id)


@router.get(
    "/{prescription_id}/document",
    status_code=status.HTTP_200_OK,
    summary="Securely download the uploaded prescription document",
)
async def download_document(
    prescription_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> FileResponse:
    """Return the stored prescription file only to its authenticated owner."""
    file_path, mime_type, original_name = await get_prescription_document_info(
        current_user.id,
        prescription_id,
    )
    return FileResponse(
        path=file_path,
        media_type=mime_type,
        filename=original_name,
    )


@router.post(
    "/{prescription_id}/process",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Run or rerun OCR processing on an uploaded prescription",
)
async def rerun_ocr(
    prescription_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> PrescriptionResponse:
    """Re-execute OCR extraction on an owned prescription document."""
    return await process_prescription(current_user.id, prescription_id)


@router.put(
    "/{prescription_id}/review",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Save user corrections for extracted prescription details",
)
async def review(
    prescription_id: str,
    payload: PrescriptionReviewRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> PrescriptionResponse:
    """Save user-reviewed values while preserving original OCR extraction."""
    return await review_prescription(current_user.id, prescription_id, payload)


@router.post(
    "/{prescription_id}/confirm",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Confirm a reviewed prescription (and optionally add medicines)",
)
async def confirm(
    prescription_id: str,
    payload: PrescriptionConfirmRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> PrescriptionResponse:
    """Mark a reviewed prescription as confirmed by the user."""
    return await confirm_prescription(current_user.id, prescription_id, payload)


@router.delete(
    "/{prescription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a prescription and its stored document",
)
async def remove(
    prescription_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> Response:
    """Delete an owned prescription record and its private file on disk."""
    await delete_prescription(current_user.id, prescription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
