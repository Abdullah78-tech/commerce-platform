"""Authenticated store-scoped administrator media API."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.api.v1.routes.catalog import _call
from app.core.config import get_settings
from app.database.session import get_database_session
from app.schemas.media import (
    MediaAssetResponse,
    MediaPageResponse,
    MediaVersionRequest,
    ProductGalleryResponse,
    ReorderImagesRequest,
    ReplaceProductGalleryRequest,
    ReplaceVariantGalleryRequest,
    SetPrimaryImageRequest,
    UpdateAltTextRequest,
    VariantGalleryResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.media import MediaService
from app.services.media_image import MediaValidationError
from app.services.media_storage import MediaStorageError

router = APIRouter(prefix="/admin/stores/{store_id}", tags=["admin-media"])
ReadContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PRODUCT_READ))
]
ManageContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PRODUCT_MANAGE))
]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


async def _media_call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await _call(operation)
    except MediaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": error.code, "message": "Media upload was rejected"},
        ) from None
    except MediaStorageError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Media storage is unavailable",
        ) from None


@router.post("/media", response_model=MediaAssetResponse, status_code=status.HTTP_201_CREATED)
async def upload_media(
    request: Request,
    context: ManageContext,
    session: DatabaseSession,
    filename: Annotated[str, Header(alias="X-Media-Filename", min_length=1, max_length=255)],
) -> MediaAssetResponse:
    maximum = get_settings().media_upload_max_bytes
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > maximum:
            raise HTTPException(status_code=413, detail="Media upload is too large")
    row = await _media_call(
        lambda: MediaService(session).upload(
            context,
            filename=filename,
            content_type=request.headers.get("content-type", ""),
            content=bytes(content),
        )
    )
    return MediaAssetResponse.model_validate(row)


@router.get("/media", response_model=MediaPageResponse)
async def list_media(
    context: ReadContext,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
    media_status: Literal["processing", "ready", "failed", "archived"] | None = None,
) -> MediaPageResponse:
    rows = await _media_call(
        lambda: MediaService(session).list_assets(
            context, cursor=cursor, limit=limit, status=media_status
        )
    )
    page = rows[:limit]
    return MediaPageResponse(
        items=[MediaAssetResponse.model_validate(row) for row in page],
        next_cursor=page[-1].id if len(rows) > limit else None,
    )


@router.get("/media/{asset_id}", response_model=MediaAssetResponse)
async def get_media(
    asset_id: UUID, context: ReadContext, session: DatabaseSession
) -> MediaAssetResponse:
    row = await _media_call(lambda: MediaService(session).asset(context, asset_id))
    return MediaAssetResponse.model_validate(row)


@router.get("/media/{asset_id}/content")
async def get_media_content(
    asset_id: UUID, context: ReadContext, session: DatabaseSession
) -> Response:
    content, mime_type = await _media_call(lambda: MediaService(session).content(context, asset_id))
    return Response(
        content=content,
        media_type=mime_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.post("/media/{asset_id}/archive", response_model=MediaAssetResponse)
async def archive_media(
    asset_id: UUID,
    payload: MediaVersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> MediaAssetResponse:
    row = await _media_call(
        lambda: MediaService(session).archive(context, asset_id, payload.expected_version)
    )
    return MediaAssetResponse.model_validate(row)


@router.get("/products/{product_id}/media", response_model=ProductGalleryResponse)
async def get_product_gallery(
    product_id: UUID, context: ReadContext, session: DatabaseSession
) -> ProductGalleryResponse:
    return await _media_call(lambda: MediaService(session).product_gallery(context, product_id))


@router.put("/products/{product_id}/media", response_model=ProductGalleryResponse)
async def replace_product_gallery(
    product_id: UUID,
    payload: ReplaceProductGalleryRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).replace_product_gallery(context, product_id, payload)
    )


@router.post("/products/{product_id}/media/primary", response_model=ProductGalleryResponse)
async def set_primary_image(
    product_id: UUID,
    payload: SetPrimaryImageRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).set_primary(
            context, product_id, payload.expected_version, payload.asset_id
        )
    )


@router.post("/products/{product_id}/media/order", response_model=ProductGalleryResponse)
async def reorder_images(
    product_id: UUID,
    payload: ReorderImagesRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).reorder(
            context, product_id, payload.expected_version, payload.asset_ids
        )
    )


@router.patch(
    "/products/{product_id}/media/assignments/{assignment_id}/alt-text",
    response_model=ProductGalleryResponse,
)
async def update_alt_text(
    product_id: UUID,
    assignment_id: UUID,
    payload: UpdateAltTextRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).update_alt_text(
            context, product_id, assignment_id, payload.expected_version, payload.alt_text
        )
    )


@router.post(
    "/products/{product_id}/media/assignments/{assignment_id}/remove",
    response_model=ProductGalleryResponse,
)
async def remove_image(
    product_id: UUID,
    assignment_id: UUID,
    payload: MediaVersionRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> ProductGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).remove_assignment(
            context, product_id, assignment_id, payload.expected_version
        )
    )


@router.get(
    "/products/{product_id}/variants/{variant_id}/media",
    response_model=VariantGalleryResponse,
)
async def get_variant_gallery(
    product_id: UUID, variant_id: UUID, context: ReadContext, session: DatabaseSession
) -> VariantGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).variant_gallery(context, product_id, variant_id)
    )


@router.put(
    "/products/{product_id}/variants/{variant_id}/media",
    response_model=VariantGalleryResponse,
)
async def replace_variant_gallery(
    product_id: UUID,
    variant_id: UUID,
    payload: ReplaceVariantGalleryRequest,
    context: ManageContext,
    session: DatabaseSession,
) -> VariantGalleryResponse:
    return await _media_call(
        lambda: MediaService(session).replace_variant_gallery(
            context, product_id, variant_id, payload
        )
    )
