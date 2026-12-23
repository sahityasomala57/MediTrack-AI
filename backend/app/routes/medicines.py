"""Medicine Management API routes (JWT protected, owner-scoped)."""

from fastapi import APIRouter, Depends, Query, Response, status

from app.routes.auth import get_current_user
from app.schemas.medicine import (
    MedicineCreateRequest,
    MedicineResponse,
    MedicineStatus,
    MedicineStatusUpdateRequest,
    MedicineStockUpdateRequest,
    MedicineUpdateRequest,
)
from app.schemas.user import UserResponse
from app.services.medicine_service import (
    create_medicine,
    delete_medicine,
    get_medicine,
    list_expiring_medicines,
    list_low_stock_medicines,
    list_medicines,
    update_medicine,
    update_medicine_status,
    update_medicine_stock,
)

router = APIRouter(prefix="/medicines", tags=["Medicines"])


@router.post(
    "",
    response_model=MedicineResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a new medicine record",
)
async def add_medicine(
    payload: MedicineCreateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineResponse:
    """Create a medicine record associated with the authenticated user."""
    return await create_medicine(current_user.id, payload)


@router.get(
    "",
    response_model=list[MedicineResponse],
    status_code=status.HTTP_200_OK,
    summary="List medicines for the authenticated user",
)
async def get_medicines(
    name: str | None = Query(default=None, description="Filter by medicine name"),
    family_profile_id: str | None = Query(
        default=None,
        description="Filter by owned family profile ID",
    ),
    medicine_status: MedicineStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by status (Active, Completed, Discontinued)",
    ),
    current_user: UserResponse = Depends(get_current_user),
) -> list[MedicineResponse]:
    """Retrieve all medicines belonging to the authenticated user."""
    return await list_medicines(
        owner_user_id=current_user.id,
        name=name,
        family_profile_id=family_profile_id,
        medicine_status=medicine_status,
    )


# NOTE: Static routes (/stock/low, /expiring) must be declared before /{medicine_id}
@router.get(
    "/stock/low",
    response_model=list[MedicineResponse],
    status_code=status.HTTP_200_OK,
    summary="List medicines at or below their low-stock threshold",
)
async def get_low_stock_medicines(
    current_user: UserResponse = Depends(get_current_user),
) -> list[MedicineResponse]:
    """Return medicines whose available stock is at or below threshold."""
    return await list_low_stock_medicines(current_user.id)


@router.get(
    "/expiring",
    response_model=list[MedicineResponse],
    status_code=status.HTTP_200_OK,
    summary="List medicines approaching their expiry date",
)
async def get_expiring_medicines(
    days: int = Query(
        default=30,
        ge=1,
        le=365,
        description="Number of days ahead to check for upcoming expiry",
    ),
    current_user: UserResponse = Depends(get_current_user),
) -> list[MedicineResponse]:
    """Return medicines expiring within the configured window (excludes expired)."""
    return await list_expiring_medicines(current_user.id, days=days)


@router.get(
    "/{medicine_id}",
    response_model=MedicineResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a specific medicine record",
)
async def read_medicine(
    medicine_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineResponse:
    """Return a single medicine record after verifying ownership."""
    return await get_medicine(current_user.id, medicine_id)


@router.put(
    "/{medicine_id}",
    response_model=MedicineResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a medicine record",
)
async def modify_medicine(
    medicine_id: str,
    payload: MedicineUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineResponse:
    """Update medicine details after verifying ownership."""
    return await update_medicine(current_user.id, medicine_id, payload)


@router.patch(
    "/{medicine_id}/stock",
    response_model=MedicineResponse,
    status_code=status.HTTP_200_OK,
    summary="Adjust or set medicine stock quantity",
)
async def modify_medicine_stock(
    medicine_id: str,
    payload: MedicineStockUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineResponse:
    """Add, remove, or set available stock quantity without allowing negative stock."""
    return await update_medicine_stock(current_user.id, medicine_id, payload)


@router.patch(
    "/{medicine_id}/status",
    response_model=MedicineResponse,
    status_code=status.HTTP_200_OK,
    summary="Update medicine status (Active, Completed, Discontinued)",
)
async def modify_medicine_status(
    medicine_id: str,
    payload: MedicineStatusUpdateRequest,
    current_user: UserResponse = Depends(get_current_user),
) -> MedicineResponse:
    """Explicitly update medicine status upon user action."""
    return await update_medicine_status(current_user.id, medicine_id, payload.status)


@router.delete(
    "/{medicine_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a medicine record",
)
async def remove_medicine(
    medicine_id: str,
    current_user: UserResponse = Depends(get_current_user),
) -> Response:
    """Delete a medicine record after verifying ownership."""
    await delete_medicine(current_user.id, medicine_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
