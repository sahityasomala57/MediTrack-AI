"""Personal user profile API routes (JWT protected)."""

from fastapi import APIRouter, Depends, status

from app.routes.auth import get_current_user
from app.schemas.profile import UserProfileResponse, UserProfileUpdateRequest
from app.schemas.user import UserResponse
from app.services.profile_service import get_user_profile, update_user_profile

router = APIRouter(prefix="/users", tags=["User Profile"])


@router.get(
    "/profile",
    response_model=UserProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve the authenticated user's profile",
)
async def read_user_profile(
    current_user: UserResponse = Depends(get_current_user),
) -> UserProfileResponse:
    """Return the authenticated user's profile details."""
    return await get_user_profile(current_user.id)


@router.put(
    "/profile",
    response_model=UserProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update the authenticated user's profile",
)
async def modify_user_profile(
    payload: UserProfileUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> UserProfileResponse:
    """Update full name and/or phone number for the authenticated user."""
    return await update_user_profile(current_user.id, payload)
