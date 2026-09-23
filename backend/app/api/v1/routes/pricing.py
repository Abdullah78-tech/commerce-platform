from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.routes.catalog import _call, require_product_manage, require_product_read
from app.api.v1.routes.variants import _variant_response
from app.database.session import get_database_session
from app.repositories.pricing import VariantPriceView
from app.schemas.catalog import ProductResponse
from app.schemas.pricing import (
    ProductActivationRequest,
    ProductActivationResponse,
    ReadinessResponse,
    VariantActivationRequest,
    VariantActivationResponse,
    VariantPriceBulkRequest,
    VariantPriceBulkResponse,
    VariantPriceCreateRequest,
    VariantPricePageResponse,
    VariantPriceResponse,
    VariantPriceUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.services.pricing import PricingService
from app.services.readiness import (
    ReadinessBlockedError,
    ReadinessConflictError,
    ReadinessService,
)
from app.services.variants import VariantService

router = APIRouter(prefix="/admin/stores/{store_id}", tags=["admin-pricing"])
ReadContext = Annotated[StoreAccessContext, Depends(require_product_read)]
ManageContext = Annotated[StoreAccessContext, Depends(require_product_manage)]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


async def _pricing_call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await _call(operation)
    except ReadinessConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=error.readiness.model_dump(mode="json"),
        ) from None
    except ReadinessBlockedError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=error.readiness.model_dump(mode="json"),
        ) from None


def _price_response(view: VariantPriceView) -> VariantPriceResponse:
    row = view.price
    return VariantPriceResponse(
        id=row.id,
        product_id=row.product_id,
        product_variant_id=row.product_variant_id,
        price_list_id=row.price_list_id,
        currency_code=view.currency_code,
        currency_minor_unit=view.currency_minor_unit,
        amount_minor=row.amount_minor,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get(
    "/products/{product_id}/variants/{variant_id}/prices",
    response_model=VariantPricePageResponse,
)
async def list_variant_prices(
    product_id: UUID,
    variant_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> VariantPricePageResponse:
    rows = await _pricing_call(
        lambda: PricingService(session).list_variant_prices(
            context=context, product_id=product_id, variant_id=variant_id
        )
    )
    return VariantPricePageResponse(items=[_price_response(row) for row in rows])


@router.get(
    "/products/{product_id}/variants/{variant_id}/prices/{price_id}",
    response_model=VariantPriceResponse,
)
async def get_variant_price(
    product_id: UUID,
    variant_id: UUID,
    price_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> VariantPriceResponse:
    view = await _pricing_call(
        lambda: PricingService(session).get_price(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
        )
    )
    return _price_response(view)


@router.post(
    "/products/{product_id}/variants/{variant_id}/prices",
    response_model=VariantPriceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_variant_price(
    product_id: UUID,
    variant_id: UUID,
    payload: VariantPriceCreateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantPriceResponse:
    view = await _pricing_call(
        lambda: PricingService(session).create_price(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            payload=payload,
        )
    )
    return _price_response(view)


@router.patch(
    "/products/{product_id}/variants/{variant_id}/prices/{price_id}",
    response_model=VariantPriceResponse,
)
async def update_variant_price(
    product_id: UUID,
    variant_id: UUID,
    price_id: UUID,
    payload: VariantPriceUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantPriceResponse:
    view = await _pricing_call(
        lambda: PricingService(session).update_price(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
            payload=payload,
        )
    )
    return _price_response(view)


@router.get(
    "/products/{product_id}/variant-prices",
    response_model=VariantPricePageResponse,
)
async def search_product_prices(
    product_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
    variant_id: UUID | None = None,
    price_list_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> VariantPricePageResponse:
    rows = await _pricing_call(
        lambda: PricingService(session).search_product_prices(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_list_id=price_list_id,
            limit=limit,
        )
    )
    return VariantPricePageResponse(items=[_price_response(row) for row in rows])


@router.post(
    "/products/{product_id}/variant-prices/bulk",
    response_model=VariantPriceBulkResponse,
)
async def bulk_upsert_variant_prices(
    product_id: UUID,
    payload: VariantPriceBulkRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantPriceBulkResponse:
    rows, changed_count = await _pricing_call(
        lambda: PricingService(session).bulk_upsert(
            context=context, product_id=product_id, entries=payload.entries
        )
    )
    return VariantPriceBulkResponse(
        items=[_price_response(row) for row in rows], changed_count=changed_count
    )


@router.get(
    "/products/{product_id}/variants/{variant_id}/readiness",
    response_model=ReadinessResponse,
)
async def evaluate_variant_readiness(
    product_id: UUID,
    variant_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> ReadinessResponse:
    return await _pricing_call(
        lambda: ReadinessService(session).variant_readiness(
            context=context, product_id=product_id, variant_id=variant_id
        )
    )


@router.post(
    "/products/{product_id}/variants/{variant_id}/activate",
    response_model=VariantActivationResponse,
)
async def activate_variant(
    product_id: UUID,
    variant_id: UUID,
    payload: VariantActivationRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantActivationResponse:
    service = ReadinessService(session)
    variant, product_version = await _pricing_call(
        lambda: service.activate_variant(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            expected_product_version=payload.expected_product_version,
            expected_variant_version=payload.expected_variant_version,
        )
    )
    selections = await VariantService(session).selections(context=context, variant_ids={variant.id})
    return VariantActivationResponse(
        variant=_variant_response(variant, selections.get(variant.id, [])),
        product_version=product_version,
    )


@router.get("/products/{product_id}/readiness", response_model=ReadinessResponse)
async def evaluate_product_readiness(
    product_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> ReadinessResponse:
    return await _pricing_call(
        lambda: ReadinessService(session).product_readiness(context=context, product_id=product_id)
    )


@router.post(
    "/products/{product_id}/activate",
    response_model=ProductActivationResponse,
)
async def activate_product(
    product_id: UUID,
    payload: ProductActivationRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductActivationResponse:
    product = await _pricing_call(
        lambda: ReadinessService(session).activate_product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_version,
        )
    )
    return ProductActivationResponse(product=ProductResponse.model_validate(product))
