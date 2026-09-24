from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.api.v1.routes.catalog import _call, _decode_sort_cursor
from app.database.session import get_database_session
from app.schemas.attributes import (
    AttributeCreateRequest,
    AttributePageResponse,
    AttributeResponse,
    AttributeUpdateRequest,
    CategoryTemplateResponse,
    ChoiceCreateRequest,
    ChoicePageResponse,
    ChoiceResponse,
    ChoiceUpdateRequest,
    DescriptionResponse,
    DescriptionUpdateRequest,
    ProductAttributesResponse,
    ProductAttributeValueResponse,
    ReplaceProductAttributesRequest,
    ReplaceTemplateRequest,
    ResolvedAttributeResponse,
    TemplateAssignmentResponse,
    VersionRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.attributes import AttributeService
from app.services.catalog_pagination import encode_sort_cursor

router = APIRouter(prefix="/admin/stores/{store_id}", tags=["admin-attributes"])
ReadContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PRODUCT_READ))
]
ManageContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PRODUCT_MANAGE))
]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


@router.get("/attributes", response_model=AttributePageResponse)
async def list_attributes(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    search: Annotated[str | None, Query(max_length=160)] = None,
) -> AttributePageResponse:
    rows = await _call(
        lambda: AttributeService(session).list_definitions(
            context, limit=limit, cursor=cursor, search=search
        )
    )
    page = rows[:limit]
    return AttributePageResponse(
        items=[AttributeResponse.model_validate(row) for row in page],
        next_cursor=page[-1].id if len(rows) > limit else None,
    )


@router.post("/attributes", response_model=AttributeResponse, status_code=status.HTTP_201_CREATED)
async def create_attribute(
    payload: AttributeCreateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> AttributeResponse:
    row = await _call(lambda: AttributeService(session).create_definition(context, payload))
    return AttributeResponse.model_validate(row)


@router.get("/attributes/{attribute_id}", response_model=AttributeResponse)
async def get_attribute(
    attribute_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> AttributeResponse:
    row = await _call(lambda: AttributeService(session).get_definition(context, attribute_id))
    return AttributeResponse.model_validate(row)


@router.patch("/attributes/{attribute_id}", response_model=AttributeResponse)
async def update_attribute(
    attribute_id: UUID,
    payload: AttributeUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> AttributeResponse:
    row = await _call(
        lambda: AttributeService(session).update_definition(context, attribute_id, payload)
    )
    return AttributeResponse.model_validate(row)


@router.post("/attributes/{attribute_id}/archive", response_model=AttributeResponse)
async def archive_attribute(
    attribute_id: UUID,
    payload: VersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> AttributeResponse:
    row = await _call(
        lambda: AttributeService(session).archive_definition(
            context, attribute_id, payload.expected_version
        )
    )
    return AttributeResponse.model_validate(row)


@router.get("/attributes/{attribute_id}/choices", response_model=ChoicePageResponse)
async def list_choices(
    attribute_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> ChoicePageResponse:
    rows = await _call(
        lambda: AttributeService(session).list_choices(
            context, attribute_id, limit=limit, cursor=_decode_sort_cursor(cursor)
        )
    )
    page = rows[:limit]
    return ChoicePageResponse(
        items=[ChoiceResponse.model_validate(row) for row in page],
        next_cursor=(
            encode_sort_cursor(page[-1].sort_position, page[-1].id) if len(rows) > limit else None
        ),
    )


@router.post(
    "/attributes/{attribute_id}/choices",
    response_model=ChoiceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_choice(
    attribute_id: UUID,
    payload: ChoiceCreateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ChoiceResponse:
    row = await _call(
        lambda: AttributeService(session).create_choice(context, attribute_id, payload)
    )
    return ChoiceResponse.model_validate(row)


@router.patch("/attributes/{attribute_id}/choices/{choice_id}", response_model=ChoiceResponse)
async def update_choice(
    attribute_id: UUID,
    choice_id: UUID,
    payload: ChoiceUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ChoiceResponse:
    row = await _call(
        lambda: AttributeService(session).change_choice(context, attribute_id, choice_id, payload)
    )
    return ChoiceResponse.model_validate(row)


@router.post(
    "/attributes/{attribute_id}/choices/{choice_id}/archive", response_model=ChoiceResponse
)
async def archive_choice(
    attribute_id: UUID,
    choice_id: UUID,
    payload: VersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ChoiceResponse:
    row = await _call(
        lambda: AttributeService(session).change_choice(
            context, attribute_id, choice_id, None, payload.expected_version
        )
    )
    return ChoiceResponse.model_validate(row)


@router.get("/categories/{category_id}/attributes", response_model=CategoryTemplateResponse)
async def get_category_template(
    category_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> CategoryTemplateResponse:
    version, rows = await _call(
        lambda: AttributeService(session).category_template(context, category_id)
    )
    return CategoryTemplateResponse(
        category_id=category_id,
        category_version=version,
        assignments=[TemplateAssignmentResponse.model_validate(row) for row in rows],
    )


@router.put("/categories/{category_id}/attributes", response_model=CategoryTemplateResponse)
async def replace_category_template(
    category_id: UUID,
    payload: ReplaceTemplateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> CategoryTemplateResponse:
    version, rows = await _call(
        lambda: AttributeService(session).replace_template(context, category_id, payload)
    )
    return CategoryTemplateResponse(
        category_id=category_id,
        category_version=version,
        assignments=[TemplateAssignmentResponse.model_validate(row) for row in rows],
    )


@router.get(
    "/products/{product_id}/attributes/resolved", response_model=list[ResolvedAttributeResponse]
)
async def resolved_attributes(
    product_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> list[ResolvedAttributeResponse]:
    return await _call(lambda: AttributeService(session).resolved_attributes(context, product_id))


@router.get("/products/{product_id}/attributes", response_model=ProductAttributesResponse)
async def get_product_attributes(
    product_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> ProductAttributesResponse:
    version, rows = await _call(
        lambda: AttributeService(session).product_values(context, product_id)
    )
    return ProductAttributesResponse(
        product_id=product_id,
        product_version=version,
        values=[ProductAttributeValueResponse.model_validate(row) for row in rows],
    )


@router.put("/products/{product_id}/attributes", response_model=ProductAttributesResponse)
async def replace_product_attributes(
    product_id: UUID,
    payload: ReplaceProductAttributesRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductAttributesResponse:
    version, rows = await _call(
        lambda: AttributeService(session).replace_product_values(context, product_id, payload)
    )
    return ProductAttributesResponse(
        product_id=product_id,
        product_version=version,
        values=[ProductAttributeValueResponse.model_validate(row) for row in rows],
    )


@router.get("/products/{product_id}/description", response_model=DescriptionResponse)
async def get_description(
    product_id: UUID,
    context: ReadContext,
    session: DatabaseSession,
) -> DescriptionResponse:
    return await _call(lambda: AttributeService(session).description(context, product_id))


@router.put("/products/{product_id}/description", response_model=DescriptionResponse)
async def update_description(
    product_id: UUID,
    payload: DescriptionUpdateRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> DescriptionResponse:
    return await _call(
        lambda: AttributeService(session).update_description(
            context, product_id, payload.expected_version, payload.document
        )
    )
