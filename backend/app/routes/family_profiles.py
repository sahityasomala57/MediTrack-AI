"""Family profile management API routes (JWT protected, owner-scoped)."""

from fastapi import APIRouter, Depends, Response, status

from app.routes.auth import get_current_user
from app.schemas.profile import (
    FamilyProfileCreateRequest,
    FamilyProfileResponse,
    FamilyProfileUpdateRequest,
)
from app.schemas.user import UserResponse
from app.services.profile_service import (
    create_family_profile,
    delete_family_profile,
    get_family_profile,
    list_family_profiles,
    update_family_profile,
)

router = APIRouter(prefix="/family-profiles", tags=["Family Profiles"])


@router.post(
    "",
    response_model=FamilyProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a family member profile",
)
async def create_profile(
    payload: FamilyProfileCreateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> FamilyProfileResponse:
    """Create a family member profile owned by the authenticated user."""
    return await create_family_profile(current_user.id, payload)


@router.get(
    "",
    response_model=list[FamilyProfileResponse],
    status_code=status.HTTP_200_OK,
    summary="List family profiles owned by the authenticated user",
)
async def list_profiles(
    current_user: UserResponse = Depends(get_current_user),
) -> list[FamilyProfileResponse]:
    """Return all family profiles belonging to the authenticated user."""
    return await list_family_profiles(current_user.id)


@router.get(
    "/{profile_id}",
    response_model=FamilyProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a specific family profile",
)
async def read_profile(
    profile_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> FamilyProfileResponse:
    """Return a single family profile after verifying ownership."""
    return await get_family_profile(current_user.id, profile_id)


@router.put(
    "/{profile_id}",
    response_model=FamilyProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a specific family profile",
)
async def modify_profile(
    profile_id: str,
    payload: FamilyProfileUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> FamilyProfileResponse:
    """Update an existing family profile after verifying ownership."""
    return await update_family_profile(current_user.id, profile_id, payload)


@router.delete(
    "/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a specific family profile",
)
async def remove_profile(
    profile_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> Response:
    """Delete a family profile only when owned by the authenticated user."""
    await delete_family_profile(current_user.id, profile_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
