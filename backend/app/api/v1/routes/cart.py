"""Domain-resolved public cart routes over the dedicated cart database role."""

import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.database.session import get_cart_database_session
from app.schemas.cart import (
    AddCartItemRequest,
    ApplyCartCouponRequest,
    CartResponse,
    CartVersionRequest,
    ChangeCartItemRequest,
)
from app.security.cart import (
    CART_COOKIE_NAME,
    CART_CSRF_COOKIE_NAME,
    IDEMPOTENCY_HEADER_NAME,
    CartRequestSecurityError,
    cart_cookie_tokens,
    cart_csrf_header,
    validate_cart_csrf_pair,
    validate_same_origin,
)
from app.services.cart import (
    CartConflictError,
    CartIdempotencyConflictError,
    CartInventoryUnavailableError,
    CartNotFoundError,
    CartService,
    CartValidationError,
)
from app.services.storefront_domain import ResolvedStorefront, resolve_storefront

router = APIRouter(prefix="/storefront/cart", tags=["storefront-cart"])
CartContext = Annotated[ResolvedStorefront, Depends(resolve_storefront)]
CartSession = Annotated[AsyncSession, Depends(get_cart_database_session)]
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")
_COOKIE_PATH = "/api/v1/storefront/cart"


def _headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "Vary": "Host, Forwarded, X-Forwarded-Host",
        "X-Content-Type-Options": "nosniff",
    }


def _json(response: CartResponse) -> JSONResponse:
    return JSONResponse(content=jsonable_encoder(response), headers=_headers())


def _error(status_code: int, code: str, **details: object) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": {"code": code, **details}},
        headers=_headers(),
    )


def _set_cart_cookies(
    response: Response,
    settings: Settings,
    *,
    cart_token: str | None,
    csrf_token: str | None,
    expires_at: datetime,
) -> None:
    max_age = settings.cart_token_ttl_days * 86_400
    if cart_token is not None:
        response.set_cookie(
            CART_COOKIE_NAME,
            cart_token,
            max_age=max_age,
            expires=expires_at,
            path=_COOKIE_PATH,
            secure=settings.secure_cart_cookies,
            httponly=True,
            samesite="strict",
        )
    if csrf_token is not None:
        response.set_cookie(
            CART_CSRF_COOKIE_NAME,
            csrf_token,
            max_age=max_age,
            expires=expires_at,
            path=_COOKIE_PATH,
            secure=settings.secure_cart_cookies,
            httponly=False,
            samesite="strict",
        )


def _clear_cart_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        CART_COOKIE_NAME,
        path=_COOKIE_PATH,
        secure=settings.secure_cart_cookies,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        CART_CSRF_COOKIE_NAME,
        path=_COOKIE_PATH,
        secure=settings.secure_cart_cookies,
        httponly=False,
        samesite="strict",
    )


def _mutation_security(request: Request, context: ResolvedStorefront) -> tuple[str, str]:
    validate_same_origin(request, context, get_settings())
    token, csrf_cookie = cart_cookie_tokens(request, required=True)
    csrf = validate_cart_csrf_pair(
        csrf_cookie,
        cart_csrf_header(request),
    )
    if token is None:
        raise CartRequestSecurityError
    return token, csrf


def _idempotency(request: Request, value: str | None) -> str:
    raw_values = [
        raw.decode("latin-1")
        for name, raw in request.scope.get("headers", [])
        if name.lower() == IDEMPOTENCY_HEADER_NAME.lower().encode("ascii")
    ]
    if (
        len(raw_values) != 1
        or value is None
        or raw_values[0] != value
        or _KEY.fullmatch(value) is None
    ):
        raise CartRequestSecurityError
    return value


async def _execute(
    session: AsyncSession, operation: Callable[[], Awaitable[CartResponse]]
) -> JSONResponse:
    try:
        return _json(await operation())
    except CartNotFoundError:
        await session.rollback()
        return _error(404, "cart_not_found")
    except CartConflictError as error:
        await session.rollback()
        return _error(409, "cart_version_conflict", current_version=error.current_version)
    except CartIdempotencyConflictError:
        await session.rollback()
        return _error(409, "idempotency_conflict")
    except CartInventoryUnavailableError:
        await session.rollback()
        return _error(409, "inventory_unavailable")
    except CartValidationError:
        await session.rollback()
        return _error(422, "cart_invalid")
    except (SQLAlchemyError, OSError, TimeoutError, ValueError):
        await session.rollback()
        response = _error(503, "cart_unavailable")
        response.headers["Retry-After"] = "5"
        return response


def _security_or_response(
    request: Request, context: ResolvedStorefront, key: str | None
) -> tuple[str, str, str] | JSONResponse:
    try:
        token, csrf = _mutation_security(request, context)
        return token, csrf, _idempotency(request, key)
    except CartRequestSecurityError:
        return _error(403, "cart_request_denied")


@router.get("", response_model=CartResponse)
async def get_cart(request: Request, context: CartContext, session: CartSession) -> JSONResponse:
    settings = get_settings()
    try:
        cart_token, csrf_cookie = cart_cookie_tokens(request, required=False)
        access = await CartService(session, settings).get_or_create(
            context.store_id,
            cart_token,
            csrf_cookie,
        )
    except CartRequestSecurityError:
        await session.rollback()
        return _error(403, "cart_request_denied")
    except (CartValidationError, SQLAlchemyError, OSError, TimeoutError, ValueError):
        await session.rollback()
        response = _error(503, "cart_unavailable")
        response.headers["Retry-After"] = "5"
        return response
    response = _json(access.response)
    _set_cart_cookies(
        response,
        settings,
        cart_token=access.cart_token,
        csrf_token=access.csrf_token,
        expires_at=access.response.expires_at,
    )
    return response


@router.post("/items", response_model=CartResponse)
async def add_item(
    request: Request,
    payload: AddCartItemRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.add_item(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            variant_id=payload.variant_id,
            quantity=payload.quantity,
            idempotency_key=key,
        ),
    )


@router.patch("/items/{item_id}", response_model=CartResponse)
async def change_item(
    request: Request,
    payload: ChangeCartItemRequest,
    context: CartContext,
    session: CartSession,
    item_id: Annotated[UUID, Path()],
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.change_item(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            item_id=item_id,
            quantity=payload.quantity,
            idempotency_key=key,
        ),
    )


@router.delete("/items/{item_id}", response_model=CartResponse)
async def remove_item(
    request: Request,
    payload: CartVersionRequest,
    context: CartContext,
    session: CartSession,
    item_id: Annotated[UUID, Path()],
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.remove_item(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            item_id=item_id,
            idempotency_key=key,
        ),
    )


@router.post("/clear", response_model=CartResponse)
async def clear_cart(
    request: Request,
    payload: CartVersionRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.clear(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            idempotency_key=key,
        ),
    )


@router.put("/coupon", response_model=CartResponse)
async def apply_coupon(
    request: Request,
    payload: ApplyCartCouponRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.apply_coupon(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            coupon_code=payload.coupon_code,
            idempotency_key=key,
        ),
    )


@router.delete("/coupon", response_model=CartResponse)
async def remove_coupon(
    request: Request,
    payload: CartVersionRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.remove_coupon(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            idempotency_key=key,
        ),
    )


@router.post("/refresh", response_model=CartResponse)
async def refresh_cart(
    request: Request,
    payload: CartVersionRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> JSONResponse:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    service = CartService(session, get_settings())
    return await _execute(
        session,
        lambda: service.refresh(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            idempotency_key=key,
        ),
    )


@router.post("/abandon", status_code=status.HTTP_204_NO_CONTENT)
async def abandon_cart(
    request: Request,
    payload: CartVersionRequest,
    context: CartContext,
    session: CartSession,
    idempotency_key: Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER_NAME)] = None,
) -> Response:
    security = _security_or_response(request, context, idempotency_key)
    if isinstance(security, JSONResponse):
        return security
    token, csrf, key = security
    try:
        await CartService(session, get_settings()).abandon(
            store_id=context.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=payload.version,
            idempotency_key=key,
        )
    except CartNotFoundError:
        await session.rollback()
        return _error(404, "cart_not_found")
    except CartConflictError as error:
        await session.rollback()
        return _error(409, "cart_version_conflict", current_version=error.current_version)
    except (CartIdempotencyConflictError, CartInventoryUnavailableError):
        await session.rollback()
        return _error(409, "cart_conflict")
    except (CartValidationError, SQLAlchemyError, OSError, TimeoutError, ValueError):
        await session.rollback()
        return _error(503, "cart_unavailable")
    response = Response(status_code=204, headers=_headers())
    _clear_cart_cookies(response, get_settings())
    return response
