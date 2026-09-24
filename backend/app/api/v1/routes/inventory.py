"""Authenticated store-scoped administrator inventory API."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.database.session import get_database_session
from app.schemas.inventory import (
    AdjustmentRequest,
    AdjustmentResponse,
    LevelCreateRequest,
    LevelPageResponse,
    LevelResponse,
    LevelUpdateRequest,
    LocationCreateRequest,
    LocationPageResponse,
    LocationResponse,
    LocationUpdateRequest,
    MovementPageResponse,
    MovementResponse,
    TransferRequest,
    TransferResponse,
    VariantAvailabilityResponse,
    VersionRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.inventory import (
    InventoryConflictError,
    InventoryNotFoundError,
    InventoryService,
    InventoryValidationError,
)

router = APIRouter(prefix="/admin/stores/{store_id}/inventory", tags=["admin-inventory"])
ReadContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.INVENTORY_READ))
]
ManageContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.INVENTORY_MANAGE))
]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


async def _call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await operation()
    except InventoryNotFoundError:
        raise HTTPException(status_code=404, detail={"code": "inventory_not_found"}) from None
    except InventoryConflictError as error:
        raise HTTPException(status_code=409, detail={"code": error.code}) from None
    except InventoryValidationError as error:
        raise HTTPException(
            status_code=422, detail={"code": "inventory_invalid", "message": str(error)}
        ) from None


@router.get("/locations", response_model=LocationPageResponse)
async def list_locations(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    search: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    location_status: Literal["active", "archived"] | None = None,
) -> LocationPageResponse:
    rows = await _call(
        lambda: InventoryService(session).list_locations(
            context, cursor=cursor, limit=limit, search=search, status=location_status
        )
    )
    page = rows[:limit]
    return LocationPageResponse(
        items=[LocationResponse.model_validate(row) for row in page],
        next_cursor=page[-1].id if len(rows) > limit else None,
    )


@router.post("/locations", response_model=LocationResponse, status_code=status.HTTP_201_CREATED)
async def create_location(
    payload: LocationCreateRequest, context: ManageContext, session: DatabaseSession
) -> LocationResponse:
    row = await _call(lambda: InventoryService(session).create_location(context, payload))
    return LocationResponse.model_validate(row)


@router.get("/locations/{location_id}", response_model=LocationResponse)
async def get_location(
    location_id: UUID, context: ReadContext, session: DatabaseSession
) -> LocationResponse:
    row = await _call(lambda: InventoryService(session).location(context, location_id))
    return LocationResponse.model_validate(row)


@router.patch("/locations/{location_id}", response_model=LocationResponse)
async def update_location(
    location_id: UUID,
    payload: LocationUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> LocationResponse:
    row = await _call(
        lambda: InventoryService(session).update_location(context, location_id, payload)
    )
    return LocationResponse.model_validate(row)


@router.post("/locations/{location_id}/archive", response_model=LocationResponse)
async def archive_location(
    location_id: UUID,
    payload: VersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> LocationResponse:
    row = await _call(
        lambda: InventoryService(session).archive_location(
            context, location_id, payload.expected_version
        )
    )
    return LocationResponse.model_validate(row)


@router.get("/levels", response_model=LevelPageResponse)
async def list_levels(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    product_id: UUID | None = None,
    variant_id: UUID | None = None,
    location_id: UUID | None = None,
    availability_state: Literal["in_stock", "low_stock", "out_of_stock", "backorder"] | None = None,
    low_stock: bool | None = None,
) -> LevelPageResponse:
    rows = await _call(
        lambda: InventoryService(session).list_levels(
            context,
            cursor=cursor,
            limit=limit,
            product_id=product_id,
            variant_id=variant_id,
            location_id=location_id,
            availability_state=availability_state,
            low_stock=low_stock,
        )
    )
    page = rows[:limit]
    return LevelPageResponse(items=page, next_cursor=page[-1].id if len(rows) > limit else None)


@router.post("/levels", response_model=LevelResponse, status_code=status.HTTP_201_CREATED)
async def initialize_level(
    payload: LevelCreateRequest, context: ManageContext, session: DatabaseSession
) -> LevelResponse:
    return await _call(lambda: InventoryService(session).initialize_level(context, payload))


@router.get("/levels/{level_id}", response_model=LevelResponse)
async def get_level(
    level_id: UUID, context: ReadContext, session: DatabaseSession
) -> LevelResponse:
    return await _call(lambda: InventoryService(session).level(context, level_id))


@router.patch("/levels/{level_id}", response_model=LevelResponse)
async def update_level(
    level_id: UUID,
    payload: LevelUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> LevelResponse:
    return await _call(lambda: InventoryService(session).update_level(context, level_id, payload))


@router.post("/levels/{level_id}/adjustments", response_model=AdjustmentResponse)
async def adjust_level(
    level_id: UUID,
    payload: AdjustmentRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> AdjustmentResponse:
    return await _call(lambda: InventoryService(session).adjust(context, level_id, payload))


@router.post("/transfers", response_model=TransferResponse)
async def transfer(
    payload: TransferRequest, context: ManageContext, session: DatabaseSession
) -> TransferResponse:
    return await _call(lambda: InventoryService(session).transfer(context, payload))


@router.get(
    "/products/{product_id}/variants/{variant_id}/availability",
    response_model=VariantAvailabilityResponse,
)
async def variant_availability(
    product_id: UUID,
    variant_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> VariantAvailabilityResponse:
    return await _call(
        lambda: InventoryService(session).variant_availability(context, product_id, variant_id)
    )


@router.get("/movements", response_model=MovementPageResponse)
async def list_movements(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    level_id: UUID | None = None,
    product_id: UUID | None = None,
    variant_id: UUID | None = None,
    location_id: UUID | None = None,
) -> MovementPageResponse:
    rows = await _call(
        lambda: InventoryService(session).movements(
            context,
            cursor=cursor,
            limit=limit,
            level_id=level_id,
            product_id=product_id,
            variant_id=variant_id,
            location_id=location_id,
        )
    )
    page = rows[:limit]
    return MovementPageResponse(
        items=[MovementResponse.model_validate(row) for row in page],
        next_cursor=page[-1].id if len(rows) > limit else None,
    )
