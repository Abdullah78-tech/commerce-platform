from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.routes.catalog import _call, require_product_manage, require_product_read
from app.database.session import get_database_session
from app.models.product_variant import ProductVariant
from app.models.product_variant_value import ProductVariantValue
from app.schemas.variants import (
    ChildArchiveRequest,
    ChildReorderRequest,
    CombinationPageResponse,
    CombinationRequest,
    GenerateVariantsRequest,
    OptionCreateRequest,
    OptionResponse,
    OptionUpdateRequest,
    OptionValueArchiveRequest,
    OptionValueChangeRequest,
    OptionValueCreateRequest,
    OptionValueReorderRequest,
    OptionValueResponse,
    SellingUnitResponse,
    VariantArchiveRequest,
    VariantCreateRequest,
    VariantPageResponse,
    VariantResponse,
    VariantSelectionInput,
    VariantUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.services.variant_rules import decode_variant_cursor, encode_variant_cursor
from app.services.variants import VariantService

router = APIRouter(prefix="/admin/stores/{store_id}", tags=["admin-variants"])
ReadContext = Annotated[StoreAccessContext, Depends(require_product_read)]
ManageContext = Annotated[StoreAccessContext, Depends(require_product_manage)]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


def _variant_response(
    row: ProductVariant, selections: list[ProductVariantValue]
) -> VariantResponse:
    return VariantResponse(
        id=row.id,
        product_id=row.product_id,
        sku=row.sku,
        barcode=row.barcode,
        barcode_type=row.barcode_type,
        status=row.status,
        version=row.version,
        selling_unit_code=row.selling_unit_code,
        minimum_quantity=row.minimum_quantity,
        quantity_step=row.quantity_step,
        quantity_scale=row.quantity_scale,
        selections=[
            VariantSelectionInput(option_id=item.option_id, value_id=item.value_id)
            for item in selections
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
    )


async def _one_variant(
    service: VariantService, context: StoreAccessContext, row: ProductVariant
) -> VariantResponse:
    selections = await service.selections(context=context, variant_ids={row.id})
    return _variant_response(row, selections.get(row.id, []))


@router.get("/selling-units", response_model=list[SellingUnitResponse])
async def list_selling_units(
    context: ReadContext, session: DatabaseSession
) -> list[SellingUnitResponse]:
    rows = await _call(lambda: VariantService(session).list_selling_units(context=context))
    return [SellingUnitResponse.model_validate(row) for row in rows]


@router.get("/products/{product_id}/options", response_model=list[OptionResponse])
async def list_options(
    product_id: UUID, context: ReadContext, session: DatabaseSession
) -> list[OptionResponse]:
    rows = await _call(
        lambda: VariantService(session).list_options(context=context, product_id=product_id)
    )
    return [OptionResponse.model_validate(row) for row in rows]


@router.post(
    "/products/{product_id}/options",
    response_model=OptionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_option(
    product_id: UUID, payload: OptionCreateRequest, context: ManageContext, session: DatabaseSession
) -> OptionResponse:
    row = await _call(
        lambda: VariantService(session).create_option(
            context=context, product_id=product_id, payload=payload
        )
    )
    return OptionResponse.model_validate(row)


@router.patch("/products/{product_id}/options/{option_id}", response_model=OptionResponse)
async def update_option(
    product_id: UUID,
    option_id: UUID,
    payload: OptionUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionResponse:
    row = await _call(
        lambda: VariantService(session).update_option(
            context=context, product_id=product_id, option_id=option_id, payload=payload
        )
    )
    return OptionResponse.model_validate(row)


@router.post("/products/{product_id}/options/{option_id}/reorder", response_model=OptionResponse)
async def reorder_option(
    product_id: UUID,
    option_id: UUID,
    payload: ChildReorderRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionResponse:
    row = await _call(
        lambda: VariantService(session).reorder_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_product_version=payload.expected_product_version,
            expected_version=payload.expected_version,
            sort_position=payload.sort_position,
        )
    )
    return OptionResponse.model_validate(row)


@router.post("/products/{product_id}/options/{option_id}/archive", response_model=OptionResponse)
async def archive_option(
    product_id: UUID,
    option_id: UUID,
    payload: ChildArchiveRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionResponse:
    row = await _call(
        lambda: VariantService(session).archive_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_product_version=payload.expected_product_version,
            expected_version=payload.expected_version,
        )
    )
    return OptionResponse.model_validate(row)


@router.get(
    "/products/{product_id}/options/{option_id}/values", response_model=list[OptionValueResponse]
)
async def list_values(
    product_id: UUID, option_id: UUID, context: ReadContext, session: DatabaseSession
) -> list[OptionValueResponse]:
    rows = await _call(
        lambda: VariantService(session).list_values(
            context=context, product_id=product_id, option_id=option_id
        )
    )
    return [OptionValueResponse.model_validate(row) for row in rows]


@router.post(
    "/products/{product_id}/options/{option_id}/values",
    response_model=OptionValueResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_value(
    product_id: UUID,
    option_id: UUID,
    payload: OptionValueCreateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionValueResponse:
    row = await _call(
        lambda: VariantService(session).create_value(
            context=context, product_id=product_id, option_id=option_id, payload=payload
        )
    )
    return OptionValueResponse.model_validate(row)


@router.patch(
    "/products/{product_id}/options/{option_id}/values/{value_id}",
    response_model=OptionValueResponse,
)
async def update_value(
    product_id: UUID,
    option_id: UUID,
    value_id: UUID,
    payload: OptionValueChangeRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionValueResponse:
    row = await _call(
        lambda: VariantService(session).update_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            payload=payload,
        )
    )
    return OptionValueResponse.model_validate(row)


@router.post(
    "/products/{product_id}/options/{option_id}/values/{value_id}/reorder",
    response_model=OptionValueResponse,
)
async def reorder_value(
    product_id: UUID,
    option_id: UUID,
    value_id: UUID,
    payload: OptionValueReorderRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionValueResponse:
    row = await _call(
        lambda: VariantService(session).reorder_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            expected_product_version=payload.expected_product_version,
            expected_option_version=payload.expected_option_version,
            expected_version=payload.expected_version,
            sort_position=payload.sort_position,
        )
    )
    return OptionValueResponse.model_validate(row)


@router.post(
    "/products/{product_id}/options/{option_id}/values/{value_id}/archive",
    response_model=OptionValueResponse,
)
async def archive_value(
    product_id: UUID,
    option_id: UUID,
    value_id: UUID,
    payload: OptionValueArchiveRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> OptionValueResponse:
    row = await _call(
        lambda: VariantService(session).archive_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            expected_product_version=payload.expected_product_version,
            expected_option_version=payload.expected_option_version,
            expected_version=payload.expected_version,
        )
    )
    return OptionValueResponse.model_validate(row)


@router.post("/products/{product_id}/variants/preview", response_model=CombinationPageResponse)
async def preview_combinations(
    product_id: UUID, payload: CombinationRequest, context: ReadContext, session: DatabaseSession
) -> CombinationPageResponse:
    return await _call(
        lambda: VariantService(session).preview_combinations(
            context=context, product_id=product_id, payload=payload
        )
    )


@router.post("/products/{product_id}/variants/generate", response_model=CombinationPageResponse)
async def generate_variants(
    product_id: UUID,
    payload: GenerateVariantsRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> CombinationPageResponse:
    return await _call(
        lambda: VariantService(session).generate_variants(
            context=context, product_id=product_id, payload=payload
        )
    )


@router.post(
    "/products/{product_id}/variants",
    response_model=VariantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_variant(
    product_id: UUID,
    payload: VariantCreateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantResponse:
    service = VariantService(session)
    row = await _call(
        lambda: service.create_variant(context=context, product_id=product_id, payload=payload)
    )
    return await _one_variant(service, context, row)


@router.get("/variants", response_model=VariantPageResponse)
async def search_variants(
    context: ReadContext,
    session: DatabaseSession,
    product_id: UUID | None = None,
    variant_status: Annotated[
        Literal["draft", "active", "archived"] | None, Query(alias="status")
    ] = None,
    sku: Annotated[str | None, Query(max_length=64)] = None,
    barcode: Annotated[str | None, Query(max_length=64)] = None,
    option_value_id: UUID | None = None,
    selling_unit_code: Annotated[str | None, Query(max_length=32)] = None,
    missing_sku: bool = False,
    missing_barcode: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> VariantPageResponse:
    normalized_sku = sku.strip().upper() if sku is not None else None
    normalized_barcode = barcode.strip().upper() if barcode is not None else None
    filters: dict[str, str | bool | None] = {
        "store_id": str(context.store_id),
        "product_id": str(product_id) if product_id else None,
        "status": variant_status,
        "sku": normalized_sku,
        "barcode": normalized_barcode,
        "option_value_id": str(option_value_id) if option_value_id else None,
        "selling_unit_code": selling_unit_code,
        "missing_sku": missing_sku,
        "missing_barcode": missing_barcode,
    }
    try:
        after_id = decode_variant_cursor(cursor, filters) if cursor else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid cursor") from None
    service = VariantService(session)
    rows = await _call(
        lambda: service.search_variants(
            context=context,
            product_id=product_id,
            status=variant_status,
            sku=normalized_sku,
            barcode=normalized_barcode,
            option_value_id=option_value_id,
            selling_unit_code=selling_unit_code,
            missing_sku=missing_sku,
            missing_barcode=missing_barcode,
            after_id=after_id,
            limit=limit,
        )
    )
    page = rows[:limit]
    selections = await service.selections(context=context, variant_ids={row.id for row in page})
    next_cursor = encode_variant_cursor(page[-1].id, filters) if len(rows) > limit else None
    return VariantPageResponse(
        items=[_variant_response(row, selections.get(row.id, [])) for row in page],
        next_cursor=next_cursor,
    )


@router.get("/variants/{variant_id}", response_model=VariantResponse)
async def get_variant(
    variant_id: UUID, context: ReadContext, session: DatabaseSession
) -> VariantResponse:
    service = VariantService(session)
    row = await _call(lambda: service.get_variant(context=context, variant_id=variant_id))
    return await _one_variant(service, context, row)


@router.patch("/products/{product_id}/variants/{variant_id}", response_model=VariantResponse)
async def update_variant(
    product_id: UUID,
    variant_id: UUID,
    payload: VariantUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantResponse:
    service = VariantService(session)
    row = await _call(
        lambda: service.update_variant(
            context=context, product_id=product_id, variant_id=variant_id, payload=payload
        )
    )
    return await _one_variant(service, context, row)


@router.post("/products/{product_id}/variants/{variant_id}/archive", response_model=VariantResponse)
async def archive_variant(
    product_id: UUID,
    variant_id: UUID,
    payload: VariantArchiveRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantResponse:
    service = VariantService(session)
    row = await _call(
        lambda: service.archive_variant(
            context=context, product_id=product_id, variant_id=variant_id, payload=payload
        )
    )
    return await _one_variant(service, context, row)
