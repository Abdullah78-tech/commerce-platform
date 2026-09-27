"""Authenticated store-scoped promotion administration and preview API."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.database.session import get_database_session
from app.schemas.promotions import (
    CouponConfigurationRequest,
    PromotionCreateRequest,
    PromotionDetailResponse,
    PromotionPageResponse,
    PromotionPreviewRequest,
    PromotionPreviewResponse,
    PromotionResponse,
    PromotionUpdateRequest,
    PromotionVersionRequest,
    ScopeReplacementRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.promotions import (
    PromotionConflictError,
    PromotionNotFoundError,
    PromotionService,
    PromotionValidationError,
)

router = APIRouter(prefix="/admin/stores/{store_id}/promotions", tags=["admin-promotions"])
ReadContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PROMOTIONS_READ))
]
ManageContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PROMOTIONS_MANAGE))
]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


async def _call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await operation()
    except PromotionNotFoundError:
        raise HTTPException(status_code=404, detail={"code": "promotion_not_found"}) from None
    except PromotionConflictError as error:
        raise HTTPException(status_code=409, detail={"code": error.code}) from None
    except PromotionValidationError as error:
        raise HTTPException(
            status_code=422, detail={"code": "promotion_invalid", "message": str(error)}
        ) from None


@router.get("", response_model=PromotionPageResponse)
async def list_promotions(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    search: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    promotion_status: Literal["draft", "active", "suspended", "archived"] | None = None,
    promotion_type: Literal["percentage", "fixed_amount", "buy_x_get_y"] | None = None,
) -> PromotionPageResponse:
    rows = await _call(
        lambda: PromotionService(session).list(
            context,
            cursor=cursor,
            limit=limit,
            search=search,
            status=promotion_status,
            promotion_type=promotion_type,
        )
    )
    page = rows[:limit]
    return PromotionPageResponse(
        items=[PromotionResponse.model_validate(row) for row in page],
        next_cursor=page[-1].id if len(rows) > limit else None,
    )


@router.post("", response_model=PromotionResponse, status_code=status.HTTP_201_CREATED)
async def create_promotion(
    payload: PromotionCreateRequest, context: ManageContext, session: DatabaseSession
) -> PromotionResponse:
    promotion = await _call(lambda: PromotionService(session).create(context, payload))
    return PromotionResponse.model_validate(promotion)


@router.post("/preview", response_model=PromotionPreviewResponse)
async def preview_promotions(
    payload: PromotionPreviewRequest, context: ReadContext, session: DatabaseSession
) -> PromotionPreviewResponse:
    return await _call(lambda: PromotionService(session).preview(context, payload))


@router.get("/{promotion_id}", response_model=PromotionDetailResponse)
async def get_promotion(
    promotion_id: UUID, context: ReadContext, session: DatabaseSession
) -> PromotionDetailResponse:
    return await _call(lambda: PromotionService(session).detail(context, promotion_id))


@router.patch("/{promotion_id}", response_model=PromotionResponse)
async def update_promotion(
    promotion_id: UUID,
    payload: PromotionUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionResponse:
    promotion = await _call(
        lambda: PromotionService(session).update(context, promotion_id, payload)
    )
    return PromotionResponse.model_validate(promotion)


@router.post("/{promotion_id}/activate", response_model=PromotionResponse)
async def activate_promotion(
    promotion_id: UUID,
    payload: PromotionVersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionResponse:
    promotion = await _call(
        lambda: PromotionService(session).activate(context, promotion_id, payload.expected_version)
    )
    return PromotionResponse.model_validate(promotion)


@router.post("/{promotion_id}/suspend", response_model=PromotionResponse)
async def suspend_promotion(
    promotion_id: UUID,
    payload: PromotionVersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionResponse:
    promotion = await _call(
        lambda: PromotionService(session).suspend(context, promotion_id, payload.expected_version)
    )
    return PromotionResponse.model_validate(promotion)


@router.post("/{promotion_id}/archive", response_model=PromotionResponse)
async def archive_promotion(
    promotion_id: UUID,
    payload: PromotionVersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionResponse:
    promotion = await _call(
        lambda: PromotionService(session).archive(context, promotion_id, payload.expected_version)
    )
    return PromotionResponse.model_validate(promotion)


@router.put("/{promotion_id}/scopes", response_model=PromotionDetailResponse)
async def replace_promotion_scopes(
    promotion_id: UUID,
    payload: ScopeReplacementRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionDetailResponse:
    return await _call(
        lambda: PromotionService(session).replace_scopes(context, promotion_id, payload)
    )


@router.put("/{promotion_id}/coupon", response_model=PromotionResponse)
async def configure_promotion_coupon(
    promotion_id: UUID,
    payload: CouponConfigurationRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> PromotionResponse:
    promotion = await _call(
        lambda: PromotionService(session).configure_coupon(context, promotion_id, payload)
    )
    return PromotionResponse.model_validate(promotion)
