from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.main import create_application
from app.schemas.authentication import AdminLoginRequest
from app.security.body_limit import BodyLimitMiddleware
from app.security.client_address import client_address
from app.services.login_limit import client_hash

RUNTIME_URL = "postgresql+asyncpg://commerce_runtime:UnitPass9Q7z@localhost/commerce"
AUTH_URL = "postgresql+asyncpg://commerce_auth:UnitPass9Q7z@localhost/commerce"
STOREFRONT_URL = "postgresql+asyncpg://commerce_storefront_app:UnitPass9Q7z@localhost/commerce"
CART_URL = "postgresql+asyncpg://commerce_cart_app:CartPass8M4x@localhost/commerce"
PRODUCTION = {
    "environment": "production",
    "database_url": RUNTIME_URL,
    "auth_database_url": AUTH_URL,
    "storefront_database_url": STOREFRONT_URL,
    "cart_database_url": CART_URL,
    "trusted_hosts": ["api.example.com"],
    "cors_origins": ["https://admin.example.com"],
    "login_limit_hmac_key": "A7f9K2m4Z8q1R5s3T6u0V4w8X2y9B7c3D5e",
    "media_local_root": Path(Path(__file__).resolve().anchor) / "commerce-media-test",
    "media_allow_local_in_production": True,
}


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"debug": True}, "debug"),
        ({"trusted_hosts": []}, "trusted hosts"),
        ({"trusted_hosts": ["*.example.com"]}, "trusted hosts"),
        ({"cors_origins": ["http://admin.example.com"]}, "CORS"),
        ({"admin_secure_cookies": False}, "cookies"),
        ({"login_limit_hmac_key": "replace-with-secret"}, "HMAC"),
    ],
)
def test_production_rejects_unsafe_settings(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings.model_validate(PRODUCTION | change)


def test_auth_url_role_and_secret_redaction() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"auth_database_url": RUNTIME_URL})
    settings = Settings.model_validate(
        {"auth_database_url": AUTH_URL, "login_limit_hmac_key": "secret-not-for-logging"}
    )
    assert settings.require_auth_database_url() == AUTH_URL
    assert "UnitPass9Q7z" not in repr(settings)
    assert "secret-not-for-logging" not in repr(settings)


def test_login_schema_bounds_and_extra_fields() -> None:
    accepted = AdminLoginRequest.model_validate({"email": "a@example.com", "password": "x" * 1024})
    assert len(accepted.password.get_secret_value()) == 1024
    for password in ("", "x" * 1025):
        with pytest.raises(ValidationError):
            AdminLoginRequest.model_validate({"email": "a@example.com", "password": password})
    with pytest.raises(ValidationError):
        AdminLoginRequest.model_validate(
            {"email": "a@example.com", "password": "password", "extra": "no"}
        )


def _request(peer: str, headers: list[tuple[bytes, bytes]]) -> Request:
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_proxy_trust_and_hmac_privacy() -> None:
    direct = Settings.model_validate({"trusted_proxy_addresses": []})
    forwarded = [(b"x-forwarded-for", b"198.51.100.2")]
    assert client_address(_request("192.0.2.1", forwarded), direct) == "192.0.2.1"
    trusted = Settings.model_validate({"trusted_proxy_addresses": ["192.0.2.1"]})
    assert client_address(_request("192.0.2.1", forwarded), trusted) == "198.51.100.2"
    for bad in (
        [(b"x-forwarded-for", b"198.51.100.2, 203.0.113.1")],
        forwarded + [(b"forwarded", b"for=198.51.100.2")],
        forwarded + forwarded,
    ):
        with pytest.raises(HTTPException):
            client_address(_request("192.0.2.1", bad), trusted)
    digest = client_hash("198.51.100.2", "test-key")
    assert "198.51.100.2" not in digest
    assert len(digest) == 64


@pytest.mark.asyncio
async def test_streaming_body_boundaries() -> None:
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @app.post("/api/v1/admin/auth/echo")
    async def auth_echo(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @app.post("/api/v1/storefront/cart/echo")
    async def cart_echo(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    app.add_middleware(
        BodyLimitMiddleware,
        maximum=10,
        auth_maximum=5,
        cart_maximum=6,
        api_prefix="/api/v1",
    )

    async def chunks() -> AsyncIterator[bytes]:
        yield b"12345"
        yield b"678901"

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        assert (await client.post("/echo", content=b"0123456789")).json() == {"size": 10}
        assert (await client.post("/echo", content=b"01234567890")).status_code == 413
        assert (await client.post("/echo", content=chunks())).status_code == 413
        assert (
            await client.post("/echo", content=b"12345678901", headers={"content-length": "2"})
        ).status_code == 413
        assert (await client.post("/api/v1/admin/auth/echo", content=b"12345")).status_code == 200
        assert (await client.post("/api/v1/admin/auth/echo", content=b"123456")).status_code == 413
        assert (
            await client.post("/api/v1/storefront/cart/echo", content=b"123456")
        ).status_code == 200
        assert (
            await client.post("/api/v1/storefront/cart/echo", content=b"1234567")
        ).status_code == 413


@pytest.mark.asyncio
async def test_production_hosts_and_error_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.model_validate(PRODUCTION)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    app = create_application()

    @app.get("/test-error")
    async def fail() -> None:
        raise RuntimeError("database URL and private file path E:/secret")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="https://api.example.com") as client:
        assert (await client.get("/api/v1/health")).status_code == 200
        failed = await client.get("/test-error")
        assert failed.status_code == 500
        assert "Traceback" not in failed.text
        assert "private file path" not in failed.text
        assert "database URL" not in failed.text
    async with AsyncClient(transport=transport, base_url="https://evil.example.com") as client:
        assert (await client.get("/api/v1/health")).status_code == 400
    async with AsyncClient(
        transport=transport,
        base_url="https://evil.example.com",
        headers={"X-Forwarded-Host": "api.example.com"},
    ) as client:
        assert (await client.get("/api/v1/health")).status_code == 400


@pytest.mark.asyncio
async def test_login_limit_response_and_storage_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.model_validate(
        {
            "environment": "test",
            "auth_database_url": AUTH_URL,
            "login_limit_hmac_key": "test-only-key-for-unit-routing",
        }
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    monkeypatch.setattr("app.database.session.get_settings", lambda: settings)
    monkeypatch.setattr("app.api.v1.routes.authentication.get_settings", lambda: settings)

    async def limited(*_: object) -> int:
        return 17

    async def unavailable(*_: object) -> int:
        raise SQLAlchemyError("internal secret must not escape")

    app = create_application()
    from app.services.login_limit import LoginLimiter

    monkeypatch.setattr(LoginLimiter, "check", limited)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": "admin@example.com", "password": "valid-password"},
        )
        assert response.status_code == 429
        assert response.headers["retry-after"] == "17"
        assert response.headers["cache-control"] == "no-store"
    monkeypatch.setattr(LoginLimiter, "check", unavailable)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": "admin@example.com", "password": "valid-password"},
        )
        assert response.status_code == 503
        assert response.headers["retry-after"] == "5"
        assert "internal secret" not in response.text
