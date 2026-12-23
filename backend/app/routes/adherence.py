"""Medication Adherence Report API routes (JWT protected, owner-scoped)."""

from datetime import date

from fastapi import APIRouter, Depends, Query, status

from app.routes.auth import get_current_user
from app.schemas.medication_log import (
    AdherenceSummaryResponse,
    MedicineAdherenceResponse,
    WeeklyAdherenceResponse,
)
from app.schemas.user import UserResponse
from app.services.adherence_service import (
    get_adherence_summary,
    get_medicine_adherence,
    get_weekly_adherence,
)

router = APIRouter(prefix="/adherence", tags=["Adherence Reports"])


@router.get(
    "/summary",
    response_model=AdherenceSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get overall medication adherence summary",
)
async def read_adherence_summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> AdherenceSummaryResponse:
    """Return overall adherence metrics for the authenticated user."""
    return await get_adherence_summary(
        owner_user_id=current_user.id,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/weekly",
    response_model=WeeklyAdherenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get weekly adherence trend",
)
async def read_weekly_adherence(
    weeks: int = Query(default=4, ge=1, le=26),
    current_user: UserResponse = Depends(get_current_user),
) -> WeeklyAdherenceResponse:
    """Return week-by-week adherence metrics for the authenticated user."""
    return await get_weekly_adherence(owner_user_id=current_user.id, weeks=weeks)


@router.get(
    "/medicine/{medicine_id}",
    response_model=MedicineAdherenceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get adherence summary for a specific medicine",
)
async def read_medicine_adherence(
    medicine_id: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineAdherenceResponse:
    """Return adherence metrics for one owned medicine."""
    return await get_medicine_adherence(
        owner_user_id=current_user.id,
        medicine_id=medicine_id,
        start_date=start_date,
        end_date=end_date,
    )
