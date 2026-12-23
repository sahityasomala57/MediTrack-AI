"""Medication log & missed-dose tracking API routes (JWT protected)."""

from datetime import date, datetime

from fastapi import APIRouter, Depends, Query, status

from app.routes.auth import get_current_user
from app.schemas.medication_log import (
    MedicationLogCreateRequest,
    MedicationLogResponse,
    MedicationLogStatus,
    MedicationLogUpdateRequest,
)
from app.schemas.user import UserResponse
from app.services.adherence_service import (
    create_medication_log,
    get_medication_log,
    identify_and_record_missed_doses,
    list_medication_logs,
    update_medication_log,
)

router = APIRouter(prefix="/medication-logs", tags=["Medication Logs"])


@router.post(
    "",
    response_model=MedicationLogResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a Taken, Missed, or Skipped medication activity",
)
async def add_medication_log(
    payload: MedicationLogCreateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicationLogResponse:
    """Record medication activity explicitly entered by the user."""
    return await create_medication_log(current_user.id, payload)


@router.get(
    "",
    response_model=list[MedicationLogResponse],
    status_code=status.HTTP_200_OK,
    summary="List medication logs with optional filters",
)
async def read_medication_logs(
    medicine_id: str | None = Query(default=None),
    family_profile_id: str | None = Query(default=None),
    log_status: MedicationLogStatus | None = Query(default=None, alias="status"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> list[MedicationLogResponse]:
    """List medication logs scoped to the authenticated user."""
    return await list_medication_logs(
        owner_user_id=current_user.id,
        medicine_id=medicine_id,
        family_profile_id=family_profile_id,
        log_status=log_status,
        start_date=start_date,
        end_date=end_date,
    )


# Static /missed route must precede /{log_id}
@router.get(
    "/missed",
    response_model=list[MedicationLogResponse],
    status_code=status.HTTP_200_OK,
    summary="Identify and retrieve missed doses after grace period",
)
async def read_missed_doses(
    reference_time: datetime | None = Query(
        default=None,
        description="Optional ISO UTC timestamp for testing without waiting",
    ),
    lookback_days: int = Query(default=7, ge=1, le=90),
    grace_minutes: int | None = Query(default=None, ge=0, le=1440),
    current_user: UserResponse = Depends(get_current_user),
) -> list[MedicationLogResponse]:
    """Identify past due occurrences without Taken/Skipped logs and return missed logs."""
    return await identify_and_record_missed_doses(
        owner_user_id=current_user.id,
        reference_time_utc=reference_time,
        lookback_days=lookback_days,
        grace_minutes=grace_minutes,
    )


@router.get(
    "/{log_id}",
    response_model=MedicationLogResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a single medication log",
)
async def read_medication_log(
    log_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicationLogResponse:
    """Return a single medication log after verifying ownership."""
    return await get_medication_log(current_user.id, log_id)


@router.put(
    "/{log_id}",
    response_model=MedicationLogResponse,
    status_code=status.HTTP_200_OK,
    summary="Explicitly correct an existing medication log entry",
)
async def correct_medication_log(
    log_id: str,
    payload: MedicationLogUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicationLogResponse:
    """Allow the user to correct an existing log (e.g., missed -> taken)."""
    return await update_medication_log(current_user.id, log_id, payload)
