from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.database.session import get_database_session
from app.models.category import Category
from app.models.collection import Collection
from app.models.product import Product
from app.schemas.catalog import (
    ArchiveRequest,
    AssignmentResponse,
    CategoryCreateRequest,
    CategoryMoveRequest,
    CategoryPageResponse,
    CategoryResponse,
    CategoryUpdateRequest,
    CollectionCreateRequest,
    CollectionPageResponse,
    CollectionResponse,
    CollectionUpdateRequest,
    ProductAssignmentsResponse,
    ProductCreateRequest,
    ProductPageResponse,
    ProductResponse,
    ProductUpdateRequest,
    ReorderRequest,
    ReplaceAssignmentsRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
    ProductActivationUnavailableError,
)
from app.services.catalog_pagination import (
    decode_id_cursor,
    decode_sort_cursor,
    encode_id_cursor,
    encode_sort_cursor,
)

router = APIRouter(prefix="/admin/stores/{store_id}", tags=["admin-catalog"])
require_product_read = require_store_permission(Permission.PRODUCT_READ)
require_product_manage = require_store_permission(Permission.PRODUCT_MANAGE)


async def _call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await operation()
    except CatalogNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Catalog record not found"
        ) from None
    except CatalogConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Catalog record conflicts with current state",
        ) from None
    except ProductActivationUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from None
    except CatalogValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from None


def _decode_sort_cursor(cursor: str | None) -> tuple[int, UUID] | None:
    try:
        return decode_sort_cursor(cursor) if cursor else None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor"
        ) from None


def _decode_id_cursor(cursor: str | None) -> UUID | None:
    try:
        return decode_id_cursor(cursor) if cursor else None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor"
        ) from None


@router.get("/categories", response_model=CategoryPageResponse)
async def list_categories(
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> CategoryPageResponse:
    decoded = _decode_sort_cursor(cursor)
    rows = await _call(
        lambda: CatalogService(session).list_categories(
            context=context, limit=limit, cursor=decoded
        )
    )
    page = rows[:limit]
    next_cursor = (
        encode_sort_cursor(page[-1].sort_position, page[-1].id) if len(rows) > limit else None
    )
    return CategoryPageResponse(
        items=[CategoryResponse.model_validate(item) for item in page],
        next_cursor=next_cursor,
    )


@router.post("/categories", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: CategoryCreateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).create_category(context=context, payload=payload)
    )


@router.get("/categories/{category_id}", response_model=CategoryResponse)
async def get_category(
    category_id: UUID,
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).get_category(context=context, category_id=category_id)
    )


@router.patch("/categories/{category_id}", response_model=CategoryResponse)
async def update_category(
    category_id: UUID,
    payload: CategoryUpdateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).update_category(
            context=context, category_id=category_id, payload=payload
        )
    )


@router.post("/categories/{category_id}/move", response_model=CategoryResponse)
async def move_category(
    category_id: UUID,
    payload: CategoryMoveRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).move_category(
            context=context, category_id=category_id, payload=payload
        )
    )


@router.post("/categories/{category_id}/reorder", response_model=CategoryResponse)
async def reorder_category(
    category_id: UUID,
    payload: ReorderRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).reorder_category(
            context=context,
            category_id=category_id,
            expected_version=payload.expected_version,
            sort_position=payload.sort_position,
        )
    )


@router.post("/categories/{category_id}/archive", response_model=CategoryResponse)
async def archive_category(
    category_id: UUID,
    payload: ArchiveRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Category:
    return await _call(
        lambda: CatalogService(session).archive_category(
            context=context,
            category_id=category_id,
            expected_version=payload.expected_version,
        )
    )


@router.get("/collections", response_model=CollectionPageResponse)
async def list_collections(
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> CollectionPageResponse:
    decoded = _decode_sort_cursor(cursor)
    rows = await _call(
        lambda: CatalogService(session).list_collections(
            context=context, limit=limit, cursor=decoded
        )
    )
    page = rows[:limit]
    next_cursor = (
        encode_sort_cursor(page[-1].sort_position, page[-1].id) if len(rows) > limit else None
    )
    return CollectionPageResponse(
        items=[CollectionResponse.model_validate(item) for item in page],
        next_cursor=next_cursor,
    )


@router.post("/collections", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
async def create_collection(
    payload: CollectionCreateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Collection:
    return await _call(
        lambda: CatalogService(session).create_collection(context=context, payload=payload)
    )


@router.get("/collections/{collection_id}", response_model=CollectionResponse)
async def get_collection(
    collection_id: UUID,
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Collection:
    return await _call(
        lambda: CatalogService(session).get_collection(context=context, collection_id=collection_id)
    )


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
async def update_collection(
    collection_id: UUID,
    payload: CollectionUpdateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Collection:
    return await _call(
        lambda: CatalogService(session).update_collection(
            context=context, collection_id=collection_id, payload=payload
        )
    )


@router.post("/collections/{collection_id}/reorder", response_model=CollectionResponse)
async def reorder_collection(
    collection_id: UUID,
    payload: ReorderRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Collection:
    return await _call(
        lambda: CatalogService(session).reorder_collection(
            context=context,
            collection_id=collection_id,
            expected_version=payload.expected_version,
            sort_position=payload.sort_position,
        )
    )


@router.post("/collections/{collection_id}/archive", response_model=CollectionResponse)
async def archive_collection(
    collection_id: UUID,
    payload: ArchiveRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Collection:
    return await _call(
        lambda: CatalogService(session).archive_collection(
            context=context,
            collection_id=collection_id,
            expected_version=payload.expected_version,
        )
    )


@router.get("/products", response_model=ProductPageResponse)
async def list_products(
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> ProductPageResponse:
    decoded = _decode_id_cursor(cursor)
    rows = await _call(
        lambda: CatalogService(session).list_products(context=context, limit=limit, cursor=decoded)
    )
    page = rows[:limit]
    next_cursor = encode_id_cursor(page[-1].id) if len(rows) > limit else None
    return ProductPageResponse(
        items=[ProductResponse.model_validate(item) for item in page],
        next_cursor=next_cursor,
    )


@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Product:
    return await _call(
        lambda: CatalogService(session).create_product(context=context, payload=payload)
    )


@router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: UUID,
    context: Annotated[StoreAccessContext, Depends(require_product_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Product:
    return await _call(
        lambda: CatalogService(session).get_product(context=context, product_id=product_id)
    )


@router.patch("/products/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Product:
    return await _call(
        lambda: CatalogService(session).update_product(
            context=context, product_id=product_id, payload=payload
        )
    )


@router.post("/products/{product_id}/archive", response_model=ProductResponse)
async def archive_product(
    product_id: UUID,
    payload: ArchiveRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> Product:
    return await _call(
        lambda: CatalogService(session).archive_product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_version,
        )
    )


@router.put("/products/{product_id}/categories", response_model=ProductAssignmentsResponse)
async def replace_product_categories(
    product_id: UUID,
    payload: ReplaceAssignmentsRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> ProductAssignmentsResponse:
    product, rows = await _call(
        lambda: CatalogService(session).replace_category_assignments(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_version,
            assignments=payload.assignments,
        )
    )
    return ProductAssignmentsResponse(
        product_id=product.id,
        product_version=product.version,
        assignments=[
            AssignmentResponse(
                id=row.id,
                target_id=row.category_id,
                sort_position=row.sort_position,
                assigned_at=row.assigned_at,
            )
            for row in rows
        ],
    )


@router.put("/products/{product_id}/collections", response_model=ProductAssignmentsResponse)
async def replace_product_collections(
    product_id: UUID,
    payload: ReplaceAssignmentsRequest,
    context: Annotated[StoreAccessContext, Depends(require_product_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> ProductAssignmentsResponse:
    product, rows = await _call(
        lambda: CatalogService(session).replace_collection_assignments(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_version,
            assignments=payload.assignments,
        )
    )
    return ProductAssignmentsResponse(
        product_id=product.id,
        product_version=product.version,
        assignments=[
            AssignmentResponse(
                id=row.id,
                target_id=row.collection_id,
                sort_position=row.sort_position,
                assigned_at=row.assigned_at,
            )
            for row in rows
        ],
    )
