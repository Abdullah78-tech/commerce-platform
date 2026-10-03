from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.responses import Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.routes.cart import _execute, _set_cart_cookies, router
from app.core.config import Settings
from app.repositories.cart import AuthoritativeCartVariant
from app.schemas.cart import AddCartItemRequest, ApplyCartCouponRequest, CartResponse
from app.security.cart import (
    CART_COOKIE_NAME,
    CART_CSRF_COOKIE_NAME,
    CartRequestSecurityError,
    cart_cookie_tokens,
    cart_csrf_header,
    cart_secret_digest,
    generate_cart_secret,
    secrets_match,
    valid_cart_secret,
    validate_cart_csrf,
    validate_same_origin,
)
from app.services.cart import (
    CartInventoryUnavailableError,
    CartService,
    CartValidationError,
    quantity_to_storage,
)
from app.services.storefront_domain import ResolvedStorefront


def _request(
    *,
    host: str = "shop.example.com",
    origin: str | None = "https://shop.example.com",
    fetch_site: str | None = "same-origin",
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> Request:
    headers = [(b"host", host.encode("ascii"))]
    if origin is not None:
        headers.append((b"origin", origin.encode("ascii")))
    if fetch_site is not None:
        headers.append((b"sec-fetch-site", fetch_site.encode("ascii")))
    headers.extend(extra_headers or [])
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "path": "/api/v1/storefront/cart/items",
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 54321),
            "server": ("shop.example.com", 443),
        }
    )


def _context() -> ResolvedStorefront:
    return ResolvedStorefront(
        store_id=uuid4(),
        name="Shop",
        slug="shop",
        canonical_hostname="shop.example.com",
        request_hostname="shop.example.com",
    )


def test_cart_secrets_are_random_valid_and_only_match_their_digest() -> None:
    first = generate_cart_secret()
    second = generate_cart_secret()
    assert first != second
    assert valid_cart_secret(first)
    assert len(first) == 43
    assert len(cart_secret_digest(first)) == 64
    assert first not in cart_secret_digest(first)
    assert secrets_match(first, cart_secret_digest(first))
    assert not secrets_match(second, cart_secret_digest(first))
    assert not valid_cart_secret(None)
    assert not valid_cart_secret("short")


def test_cart_csrf_requires_matching_well_formed_cookie_header_and_digest() -> None:
    token = generate_cart_secret()
    validate_cart_csrf(token, token, cart_secret_digest(token))
    for cookie, header in ((None, token), (token, None), (token, generate_cart_secret())):
        with pytest.raises(CartRequestSecurityError):
            validate_cart_csrf(cookie, header, cart_secret_digest(token))


def test_cart_cookie_and_csrf_headers_reject_ambiguous_duplicates() -> None:
    cart_token = generate_cart_secret()
    csrf_token = generate_cart_secret()
    valid = _request(
        extra_headers=[
            (
                b"cookie",
                f"{CART_COOKIE_NAME}={cart_token}; {CART_CSRF_COOKIE_NAME}={csrf_token}".encode(),
            ),
            (b"x-cart-csrf-token", csrf_token.encode()),
        ]
    )
    assert cart_cookie_tokens(valid, required=True) == (cart_token, csrf_token)
    assert cart_csrf_header(valid) == csrf_token
    duplicate_cookie = _request(
        extra_headers=[
            (
                b"cookie",
                (
                    f"{CART_COOKIE_NAME}={cart_token}; {CART_COOKIE_NAME}={cart_token}; "
                    f"{CART_CSRF_COOKIE_NAME}={csrf_token}"
                ).encode(),
            )
        ]
    )
    duplicate_header = _request(
        extra_headers=[
            (b"x-cart-csrf-token", csrf_token.encode()),
            (b"x-cart-csrf-token", csrf_token.encode()),
        ]
    )
    with pytest.raises(CartRequestSecurityError):
        cart_cookie_tokens(duplicate_cookie, required=True)
    with pytest.raises(CartRequestSecurityError):
        cart_csrf_header(duplicate_header)


def test_cart_same_origin_accepts_exact_production_origin() -> None:
    settings = Settings(environment="test")
    settings.environment = "production"
    validate_same_origin(_request(), _context(), settings)


@pytest.mark.parametrize(
    "cart_request",
    [
        _request(origin=None),
        _request(origin="https://other.example.com"),
        _request(origin="http://shop.example.com"),
        _request(origin="https://shop.example.com:444"),
        _request(origin="https://user@shop.example.com"),
        _request(origin="https://shop.example.com/path"),
        _request(origin="https://shop.example.com\\@evil.example"),
        _request(fetch_site="cross-site"),
        _request(host="other.example.com"),
        _request(extra_headers=[(b"origin", b"https://shop.example.com")]),
    ],
)
def test_cart_same_origin_fails_closed(cart_request: Request) -> None:
    settings = Settings(environment="test")
    settings.environment = "production"
    with pytest.raises(CartRequestSecurityError):
        validate_same_origin(cart_request, _context(), settings)


def test_cart_request_schemas_reject_authoritative_or_unbounded_fields() -> None:
    with pytest.raises(ValidationError):
        AddCartItemRequest.model_validate(
            {
                "version": 1,
                "variant_id": str(uuid4()),
                "quantity": "1",
                "price_minor": 1,
            }
        )
    with pytest.raises(ValidationError):
        AddCartItemRequest(version=1, variant_id=uuid4(), quantity=Decimal("0.0000001"))
    with pytest.raises(ValidationError):
        ApplyCartCouponRequest(version=1, coupon_code="bad code")
    assert ApplyCartCouponRequest(version=1, coupon_code=" save_10 ").coupon_code == "SAVE_10"


def test_quantity_storage_and_variant_step_rules_are_exact() -> None:
    authority = cast(
        AuthoritativeCartVariant,
        SimpleNamespace(
            variant=SimpleNamespace(
                minimum_quantity=Decimal("0.25"),
                quantity_step=Decimal("0.25"),
                quantity_scale=2,
            )
        ),
    )
    assert quantity_to_storage(Decimal("1.25")) == 1_250_000
    CartService._validate_quantity(authority, 1_250_000)
    with pytest.raises(CartValidationError, match="selling unit"):
        CartService._validate_quantity(authority, 1_200_000)


def test_cart_cookie_boundary_is_host_only_and_separates_http_only_csrf() -> None:
    response = Response()
    settings = Settings(environment="test", cart_secure_cookies=True)
    _set_cart_cookies(
        response,
        settings,
        cart_token="a" * 43,
        csrf_token="b" * 43,
        expires_at=datetime.now(UTC),
    )
    cookies = response.headers.getlist("set-cookie")
    cart_cookie = next(value for value in cookies if value.startswith(f"{CART_COOKIE_NAME}="))
    csrf_cookie = next(value for value in cookies if value.startswith(f"{CART_CSRF_COOKIE_NAME}="))
    assert "Domain=" not in cart_cookie + csrf_cookie
    assert "Path=/api/v1/storefront/cart" in cart_cookie
    assert "HttpOnly" in cart_cookie and "HttpOnly" not in csrf_cookie
    assert "SameSite=strict" in cart_cookie and "Secure" in cart_cookie


@pytest.mark.asyncio
async def test_handled_cart_failure_rolls_back_before_returning_generic_error() -> None:
    rolled_back = False

    class Session:
        async def rollback(self) -> None:
            nonlocal rolled_back
            rolled_back = True

    async def fail() -> CartResponse:
        raise CartInventoryUnavailableError

    response = await _execute(cast(AsyncSession, Session()), fail)
    assert response.status_code == 409
    assert rolled_back
    assert b"inventory" in response.body
    assert b"traceback" not in bytes(response.body).lower()


def test_cart_routes_are_storeless_and_mutations_are_explicit() -> None:
    routes: defaultdict[str, set[str]] = defaultdict(set)
    for route in router.routes:
        if not isinstance(route, APIRoute):
            continue
        routes[route.path].update(route.methods or set())
    assert all("store_id" not in path for path in routes)
    assert dict(routes) == {
        "/storefront/cart": {"GET"},
        "/storefront/cart/items": {"POST"},
        "/storefront/cart/items/{item_id}": {"PATCH", "DELETE"},
        "/storefront/cart/clear": {"POST"},
        "/storefront/cart/coupon": {"PUT", "DELETE"},
        "/storefront/cart/refresh": {"POST"},
        "/storefront/cart/abandon": {"POST"},
    }


def test_cart_reservation_configuration_is_bounded() -> None:
    with pytest.raises(ValidationError, match="refresh TTL"):
        Settings(cart_reservation_ttl_minutes=60, cart_reservation_max_lifetime_minutes=15)
