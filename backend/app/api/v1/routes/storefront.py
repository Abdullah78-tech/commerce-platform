"""Domain-resolved, read-only public storefront endpoints."""

import hashlib
import json
from collections.abc import Awaitable
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_storefront_database_session
from app.schemas.storefront import (
    PublicCategoryDetail,
    PublicCategoryPage,
    PublicCollectionDetail,
    PublicCollectionPage,
    PublicProductDetail,
    PublicProductPage,
    PublicVariant,
    StorefrontConfiguration,
)
from app.security.storefront_headers import STOREFRONT_CONTENT_SECURITY_POLICY
from app.services.storefront import (
    StorefrontInputError,
    StorefrontNotFoundError,
    StorefrontService,
)
from app.services.storefront_domain import ResolvedStorefront, resolve_storefront

router = APIRouter(prefix="/storefront", tags=["storefront"])

StorefrontContext = Annotated[ResolvedStorefront, Depends(resolve_storefront)]
StorefrontSession = Annotated[AsyncSession, Depends(get_storefront_database_session)]

_CACHE_CONTROL = "public, max-age=60, s-maxage=300"
_VARY = "Host, Forwarded, X-Forwarded-Host"
_SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


def _headers(etag: str) -> dict[str, str]:
    return {
        "Cache-Control": _CACHE_CONTROL,
        "Content-Security-Policy": STOREFRONT_CONTENT_SECURITY_POLICY,
        "ETag": etag,
        "Vary": _VARY,
        "X-Content-Type-Options": "nosniff",
    }


def _etag_matches(request: Request, etag: str) -> bool:
    values = request.headers.get("if-none-match", "")
    return any(
        (candidate := value.strip()) == "*" or candidate.removeprefix("W/") == etag
        for value in values.split(",")
    )


def _json_response(request: Request, context: ResolvedStorefront, payload: object) -> Response:
    body = json.dumps(
        jsonable_encoder(payload),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    digest = hashlib.sha256(context.cache_identity.encode("ascii") + b"\0" + body).hexdigest()
    etag = f'"{digest}"'
    headers = _headers(etag)
    if _etag_matches(request, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


def _error_response(status_code: int, code: str) -> Response:
    body = json.dumps({"detail": {"code": code}}, separators=(",", ":")).encode()
    return Response(
        content=body,
        status_code=status_code,
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Vary": _VARY},
    )


async def _execute(
    request: Request,
    context: ResolvedStorefront,
    operation: Awaitable[Any],
) -> Response:
    try:
        payload = await operation
    except StorefrontInputError:
        return _error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_storefront_request")
    except StorefrontNotFoundError:
        return _error_response(status.HTTP_404_NOT_FOUND, "storefront_resource_not_found")
    return _json_response(request, context, payload)


@router.get("", response_model=StorefrontConfiguration)
async def storefront_configuration(
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    return await _execute(request, context, StorefrontService(session).configuration(context))


@router.get("/categories", response_model=PublicCategoryPage)
async def list_categories(
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Response:
    return await _execute(
        request,
        context,
        StorefrontService(session).categories(context, cursor=cursor, limit=limit),
    )


@router.get("/categories/{slug}", response_model=PublicCategoryDetail)
async def category_detail(
    slug: Annotated[str, Path(min_length=1, max_length=160, pattern=_SLUG_PATTERN)],
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    return await _execute(request, context, StorefrontService(session).category(context, slug))


@router.get("/collections", response_model=PublicCollectionPage)
async def list_collections(
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Response:
    return await _execute(
        request,
        context,
        StorefrontService(session).collections(context, cursor=cursor, limit=limit),
    )


@router.get("/collections/{slug}", response_model=PublicCollectionDetail)
async def collection_detail(
    slug: Annotated[str, Path(min_length=1, max_length=160, pattern=_SLUG_PATTERN)],
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    return await _execute(request, context, StorefrontService(session).collection(context, slug))


@router.get("/products", response_model=PublicProductPage)
async def list_products(
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    sort: Literal["newest", "name", "price_asc", "price_desc"] = "newest",
    search: Annotated[str | None, Query(max_length=100)] = None,
    category: Annotated[str | None, Query(max_length=160, pattern=_SLUG_PATTERN)] = None,
    collection: Annotated[str | None, Query(max_length=160, pattern=_SLUG_PATTERN)] = None,
    minimum_price: Annotated[int | None, Query(ge=0, le=9_000_000_000_000_000_000)] = None,
    maximum_price: Annotated[int | None, Query(ge=0, le=9_000_000_000_000_000_000)] = None,
    available_only: bool = False,
    attribute: Annotated[list[str] | None, Query(max_length=200)] = None,
) -> Response:
    attribute_filters = attribute or []
    if len(attribute_filters) > 10:
        return _error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_storefront_request")
    return await _execute(
        request,
        context,
        StorefrontService(session).products(
            context,
            limit=limit,
            cursor=cursor,
            sort=sort,
            search=search,
            category=category,
            collection=collection,
            minimum_price=minimum_price,
            maximum_price=maximum_price,
            available_only=available_only,
            attribute_filters=attribute_filters,
        ),
    )


@router.get("/products/{product_slug}", response_model=PublicProductDetail)
async def product_detail(
    product_slug: Annotated[str, Path(min_length=1, max_length=160, pattern=_SLUG_PATTERN)],
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    return await _execute(
        request, context, StorefrontService(session).product(context, product_slug)
    )


@router.get(
    "/products/{product_slug}/variants/{variant_id}",
    response_model=PublicVariant,
)
async def variant_detail(
    product_slug: Annotated[str, Path(min_length=1, max_length=160, pattern=_SLUG_PATTERN)],
    variant_id: UUID,
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    return await _execute(
        request,
        context,
        StorefrontService(session).variant(context, product_slug, variant_id),
    )


@router.get("/media/{asset_id}", response_model=None)
async def media_content(
    asset_id: UUID,
    request: Request,
    context: StorefrontContext,
    session: StorefrontSession,
) -> Response:
    try:
        content, media_type, checksum = await StorefrontService(session).media_content(
            context, asset_id
        )
    except StorefrontNotFoundError:
        return _error_response(status.HTTP_404_NOT_FOUND, "storefront_resource_not_found")
    digest = hashlib.sha256(
        context.cache_identity.encode("ascii") + b"\0" + checksum.encode("ascii")
    ).hexdigest()
    etag = f'"{digest}"'
    headers = _headers(etag)
    if _etag_matches(request, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(content=content, media_type=media_type, headers=headers)
