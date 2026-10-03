import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr, ValidationError
from starlette.requests import Request
from starlette.responses import Response

from app.api.v1.routes.storefront import _json_response, router
from app.core.config import Settings
from app.database.session import dispose_session_factories
from app.main import create_application
from app.schemas.storefront import PublicCurrency, PublicModel, StorefrontConfiguration
from app.security.storefront_headers import StorefrontHeadersMiddleware
from app.services.storefront import StorefrontInputError, StorefrontService
from app.services.storefront_domain import (
    ResolvedStorefront,
    StorefrontDomainError,
    normalize_hostname,
    request_hostname,
)


def _request(
    host: str,
    *,
    peer: str = "203.0.113.10",
    forwarded: str | None = None,
    x_forwarded_host: str | None = None,
    if_none_match: str | None = None,
) -> Request:
    headers = [(b"host", host.encode("latin-1"))]
    if forwarded is not None:
        headers.append((b"forwarded", forwarded.encode("latin-1")))
    if x_forwarded_host is not None:
        headers.append((b"x-forwarded-host", x_forwarded_host.encode("latin-1")))
    if if_none_match is not None:
        headers.append((b"if-none-match", if_none_match.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "path": "/api/v1/storefront",
            "headers": headers,
            "client": (peer, 443),
            "server": (host, 443),
        }
    )


@pytest.mark.parametrize(
    ("authority", "expected"),
    [
        ("SHOP.Example.COM", "shop.example.com"),
        ("shop.example.com.", "shop.example.com"),
        ("shop.example.com:8443", "shop.example.com"),
        ("münchen.example", "xn--mnchen-3ya.example"),
    ],
)
def test_hostname_normalization(authority: str, expected: str) -> None:
    assert normalize_hostname(authority) == expected


@pytest.mark.parametrize(
    "authority",
    [
        "",
        "localhost",
        "user@shop.example.com",
        "shop.example.com/path",
        "shop.example.com?query",
        "shop.example.com:0",
        "shop.example.com:abc",
        "shop..example.com",
        " shop.example.com",
        "shop.example.com\r\nexample.test",
        "[::1]",
    ],
)
def test_hostname_normalization_rejects_ambiguous_or_malformed_authorities(
    authority: str,
) -> None:
    with pytest.raises(StorefrontDomainError):
        normalize_hostname(authority)


def test_forwarded_host_is_ignored_from_untrusted_peer() -> None:
    settings = Settings(environment="test", trusted_proxy_addresses=["192.0.2.10"])
    request = _request(
        "electronics.example.com",
        forwarded="for=192.0.2.4;host=beauty.example.com",
        x_forwarded_host="furniture.example.com",
    )
    assert request_hostname(request, settings) == "electronics.example.com"


def test_forwarded_host_is_honored_only_for_trusted_peer_and_must_agree() -> None:
    settings = Settings(environment="test", trusted_proxy_addresses=["192.0.2.10"])
    request = _request(
        "internal.example.com",
        peer="192.0.2.10",
        forwarded='for=192.0.2.4;proto=https;host="SHOP.Example.com:443"',
        x_forwarded_host="shop.example.com",
    )
    assert request_hostname(request, settings) == "shop.example.com"
    poisoned = _request(
        "internal.example.com",
        peer="192.0.2.10",
        forwarded="for=192.0.2.4;host=shop.example.com",
        x_forwarded_host="other.example.com",
    )
    with pytest.raises(StorefrontDomainError):
        request_hostname(poisoned, settings)


def test_duplicate_host_headers_are_rejected() -> None:
    request = _request("electronics.example.com")
    request.scope["headers"].append((b"host", b"other.example.com"))
    with pytest.raises(StorefrontDomainError):
        request_hostname(request, Settings(environment="test"))


def test_local_aliases_require_an_explicit_nonproduction_mapping() -> None:
    settings = Settings(
        environment="test",
        storefront_local_domain_map={"electronics.test": "electronics.example.com"},
    )
    assert request_hostname(_request("ELECTRONICS.TEST:3000"), settings) == "electronics.test"
    with pytest.raises(StorefrontDomainError):
        request_hostname(_request("unknown.test:3000"), settings)


def test_production_rejects_local_storefront_mapping() -> None:
    with pytest.raises(ValidationError, match="forbidden in production"):
        Settings(
            environment="production",
            database_url=(
                "postgresql+asyncpg://commerce_runtime:StrongPass9Q7z@db.example.com/commerce"
            ),
            auth_database_url=(
                "postgresql+asyncpg://commerce_auth:StrongPass9Q7z@db.example.com/commerce"
            ),
            storefront_database_url=(
                "postgresql+asyncpg://commerce_storefront_app:StrongPass9Q7z@db.example.com/commerce"
            ),
            cart_database_url=(
                "postgresql+asyncpg://commerce_cart_app:CartPass8M4x@db.example.com/commerce"
            ),
            trusted_hosts=["electronics.example.com"],
            cors_origins=["https://admin.example.com"],
            login_limit_hmac_key=SecretStr("A7f9K2m4Z8q1R5s3T6u0V4w8X2y9B7c3D5e"),
            media_local_root=Path("C:/commerce-storefront-media"),
            media_allow_local_in_production=True,
            storefront_local_domain_map={"electronics.test": "electronics.example.com"},
        )


def test_storefront_routes_are_get_only_and_never_accept_store_id() -> None:
    routes = [route for route in router.routes if isinstance(route, APIRoute)]
    assert routes
    assert all(route.methods == {"GET"} for route in routes)
    assert all("store_id" not in route.path for route in routes)
    assert {route.path for route in routes} == {
        "/storefront",
        "/storefront/categories",
        "/storefront/categories/{slug}",
        "/storefront/collections",
        "/storefront/collections/{slug}",
        "/storefront/products",
        "/storefront/products/{product_slug}",
        "/storefront/products/{product_slug}/variants/{variant_id}",
        "/storefront/media/{asset_id}",
    }


def test_storefront_endpoint_fails_closed_without_dedicated_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        environment="test",
        database_url=("postgresql+asyncpg://commerce_runtime:StrongPass9Q7z@localhost/commerce"),
        auth_database_url=("postgresql+asyncpg://commerce_auth:StrongPass9Q7z@localhost/commerce"),
        migration_database_url=(
            "postgresql+asyncpg://commerce_migration:StrongPass9Q7z@localhost/commerce"
        ),
        trusted_hosts=["store.example.com"],
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    monkeypatch.setattr("app.database.session.get_settings", lambda: settings)
    with TestClient(create_application(), raise_server_exceptions=False) as client:
        response = client.get("/api/v1/storefront", headers={"Host": "store.example.com"})
    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert "commerce_runtime" not in response.text
    assert "database" not in response.text.lower()
    assert response.json() == {"detail": {"code": "storefront_unavailable"}}
    # The lifespan also disposes all factories; this explicit call protects the
    # test even if application startup behavior changes.
    asyncio.run(dispose_session_factories())


def test_cursor_contract_is_bounded_typed_and_deterministic() -> None:
    identifier = uuid4()
    cursor = StorefrontService._encode_cursor("product:name", "example", identifier)
    assert StorefrontService._decode_cursor(cursor, "product:name") == ("example", identifier)
    assert StorefrontService._encode_cursor("product:name", "example", identifier) == cursor
    with pytest.raises(StorefrontInputError):
        StorefrontService._decode_cursor(cursor, "product:newest")
    with pytest.raises(StorefrontInputError):
        StorefrontService._decode_cursor("x" * 513, "product:name")


def test_etag_and_conditional_cache_are_isolated_by_canonical_domain() -> None:
    payload = StorefrontConfiguration(
        name="Store",
        slug="store",
        canonical_hostname="one.example.com",
        currency=PublicCurrency(code="USD", minor_unit_count=2),
    )
    first_context = ResolvedStorefront(
        UUID(int=1), "Store", "store", "one.example.com", "one.example.com"
    )
    second_context = ResolvedStorefront(
        UUID(int=2), "Store", "store", "two.example.com", "two.example.com"
    )
    first = _json_response(_request("one.example.com"), first_context, payload)
    second = _json_response(_request("two.example.com"), second_context, payload)
    assert first.headers["etag"] != second.headers["etag"]
    assert first.headers["vary"] == "Host, Forwarded, X-Forwarded-Host"
    conditional = _json_response(
        _request("one.example.com", if_none_match=first.headers["etag"]),
        first_context,
        payload,
    )
    assert conditional.status_code == 304
    assert conditional.body == b""
    weak = _json_response(
        _request("one.example.com", if_none_match=f"W/{first.headers['etag']}"),
        first_context,
        payload,
    )
    wildcard = _json_response(
        _request("one.example.com", if_none_match="*"), first_context, payload
    )
    assert weak.status_code == wildcard.status_code == 304


def test_storefront_middleware_applies_headers_to_every_failure_path() -> None:
    application = FastAPI()
    application.add_middleware(StorefrontHeadersMiddleware, api_prefix="/api/v1")

    @application.get("/api/v1/storefront/success")
    async def success() -> Response:
        return Response(
            "ok",
            media_type="text/plain",
            headers={"Cache-Control": "public, max-age=60", "Vary": "Accept-Encoding"},
        )

    @application.get("/api/v1/storefront/items/{identifier}")
    async def typed(identifier: UUID) -> dict[str, str]:
        return {"identifier": str(identifier)}

    @application.get("/api/v1/storefront/explode")
    async def explode() -> None:
        raise RuntimeError("sensitive database detail")

    @application.get("/api/v1/admin/explode")
    async def admin_explode() -> None:
        raise RuntimeError("admin failure")

    client = TestClient(application, raise_server_exceptions=False)
    success_response = client.get("/api/v1/storefront/success")
    assert success_response.headers["cache-control"] == "public, max-age=60"
    assert success_response.headers["vary"] == (
        "Accept-Encoding, Host, Forwarded, X-Forwarded-Host"
    )
    assert success_response.headers["x-content-type-options"] == "nosniff"
    assert success_response.headers["content-security-policy"] == (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )

    responses = [
        client.get("/api/v1/storefront/missing"),
        client.post("/api/v1/storefront/success"),
        client.get("/api/v1/storefront/items/not-a-uuid"),
        client.get("/api/v1/storefront/explode"),
    ]
    assert [response.status_code for response in responses] == [404, 405, 422, 500]
    for response in responses:
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["vary"] == "Host, Forwarded, X-Forwarded-Host"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        assert "sensitive database detail" not in response.text

    admin_response = client.get("/api/v1/admin/explode")
    assert admin_response.status_code == 500
    assert "x-content-type-options" not in admin_response.headers


def test_public_contract_names_exclude_sensitive_internal_fields() -> None:
    prohibited = {
        "store_id",
        "storage_key",
        "created_by_user_id",
        "location_id",
        "on_hand_quantity",
        "reserved_quantity",
        "cost_price",
        "version",
        "audit",
    }
    field_names: set[str] = set()
    models: list[type[BaseModel]] = [PublicModel]
    seen: set[type[BaseModel]] = set()
    while models:
        model = models.pop()
        if model in seen:
            continue
        seen.add(model)
        field_names.update(model.model_fields)
        models.extend(model.__subclasses__())
    assert prohibited.isdisjoint(field_names)
