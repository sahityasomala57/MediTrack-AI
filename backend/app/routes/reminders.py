"""Medication Reminder API routes (JWT protected, owner-scoped)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response, status

from app.routes.auth import get_current_user
from app.schemas.reminder import (
    ReminderCreateRequest,
    ReminderResponse,
    ReminderStatusUpdateRequest,
    ReminderUpdateRequest,
    ScheduledOccurrenceResponse,
)
from app.schemas.user import UserResponse
from app.services.reminder_service import (
    create_reminder,
    delete_reminder,
    get_reminder,
    get_today_reminders,
    get_upcoming_reminders,
    list_reminders,
    update_reminder,
    update_reminder_status,
)

router = APIRouter(prefix="/reminders", tags=["Reminders"])


@router.post(
    "",
    response_model=ReminderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a medication reminder",
)
async def add_reminder(
    payload: ReminderCreateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> ReminderResponse:
    """Create a timezone-aware reminder for an owned medicine."""
    return await create_reminder(current_user.id, payload)


@router.get(
    "",
    response_model=list[ReminderResponse],
    status_code=status.HTTP_200_OK,
    summary="List reminders belonging to the authenticated user",
)
async def get_reminders(
    medicine_id: str | None = Query(default=None),
    family_profile_id: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
) -> list[ReminderResponse]:
    """List reminders with optional filtering by medicine, profile, and status."""
    return await list_reminders(
        owner_user_id=current_user.id,
        medicine_id=medicine_id,
        family_profile_id=family_profile_id,
        is_active=is_active,
    )


# Static schedule routes must precede /{reminder_id}
@router.get(
    "/today",
    response_model=list[ScheduledOccurrenceResponse],
    status_code=status.HTTP_200_OK,
    summary="Get today's scheduled reminders in the user's timezone",
)
async def read_today_reminders(
    timezone: str | None = Query(default="UTC", description="IANA timezone name"),
    reference_time: datetime | None = Query(
        default=None,
        description="Optional ISO UTC timestamp for testing without waiting",
    ),
    current_user: UserResponse = Depends(get_current_user),
) -> list[ScheduledOccurrenceResponse]:
    """Return today's scheduled active reminders."""
    return await get_today_reminders(
        owner_user_id=current_user.id,
        tz_name=timezone,
        reference_time_utc=reference_time,
    )


@router.get(
    "/upcoming",
    response_model=list[ScheduledOccurrenceResponse],
    status_code=status.HTTP_200_OK,
    summary="Get upcoming scheduled reminders",
)
async def read_upcoming_reminders(
    days: int = Query(default=7, ge=1, le=90),
    timezone: str | None = Query(default="UTC", description="IANA timezone name"),
    reference_time: datetime | None = Query(
        default=None,
        description="Optional ISO UTC timestamp for testing without waiting",
    ),
    current_user: UserResponse = Depends(get_current_user),
) -> list[ScheduledOccurrenceResponse]:
    """Return upcoming scheduled active reminders within the specified day window."""
    return await get_upcoming_reminders(
        owner_user_id=current_user.id,
        days=days,
        tz_name=timezone,
        reference_time_utc=reference_time,
    )


@router.get(
    "/{reminder_id}",
    response_model=ReminderResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a specific reminder",
)
async def read_reminder(
    reminder_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> ReminderResponse:
    """Return one reminder after verifying ownership."""
    return await get_reminder(current_user.id, reminder_id)


@router.put(
    "/{reminder_id}",
    response_model=ReminderResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a reminder",
)
async def modify_reminder(
    reminder_id: str,
    payload: ReminderUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> ReminderResponse:
    """Update reminder details after verifying ownership."""
    return await update_reminder(current_user.id, reminder_id, payload)


@router.patch(
    "/{reminder_id}/status",
    response_model=ReminderResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate or deactivate a reminder",
)
async def modify_reminder_status(
    reminder_id: str,
    payload: ReminderStatusUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> ReminderResponse:
    """Toggle a reminder's active status."""
    return await update_reminder_status(
        current_user.id,
        reminder_id,
        payload.is_active,
    )


@router.delete(
    "/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a reminder",
)
async def remove_reminder(
    reminder_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> Response:
    """Delete an owned reminder."""
    await delete_reminder(current_user.id, reminder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
