"""In-app Notification API routes (JWT protected, owner-scoped)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status

from app.routes.auth import get_current_user
from app.schemas.notification import (
    NotificationGenerateResponse,
    NotificationResponse,
    UnreadCountResponse,
)
from app.schemas.user import UserResponse
from app.services.notification_service import (
    generate_due_notifications,
    get_unread_count,
    list_notifications,
    mark_notification_read,
)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "",
    response_model=list[NotificationResponse],
    status_code=status.HTTP_200_OK,
    summary="Retrieve persisted in-app notifications",
)
async def read_notifications(
    unread_only: bool = Query(default=False),
    current_user: UserResponse = Depends(get_current_user),
) -> list[NotificationResponse]:
    """List persisted notifications for the authenticated user."""
    return await list_notifications(current_user.id, unread_only=unread_only)


@router.get(
    "/unread-count",
    response_model=UnreadCountResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the number of unread notifications",
)
async def read_unread_count(
    current_user: UserResponse = Depends(get_current_user),
) -> UnreadCountResponse:
    """Return the authenticated user's unread notification count."""
    return await get_unread_count(current_user.id)


@router.post(
    "/generate-due",
    response_model=NotificationGenerateResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate notifications for due reminder occurrences (idempotent)",
)
async def trigger_due_notifications(
    reference_time: datetime | None = Query(
        default=None,
        description="Optional ISO UTC timestamp for testing without waiting",
    ),
    lookback_hours: int = Query(default=24, ge=1, le=168),
    current_user: UserResponse = Depends(get_current_user),
) -> NotificationGenerateResponse:
    """Generate persisted notifications for due reminders without duplicates."""
    return await generate_due_notifications(
        owner_user_id=current_user.id,
        reference_time_utc=reference_time,
        lookback_hours=lookback_hours,
    )


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark a notification as read",
)
async def set_notification_read(
    notification_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> NotificationResponse:
    """Mark an owned notification as read."""
    return await mark_notification_read(current_user.id, notification_id)
