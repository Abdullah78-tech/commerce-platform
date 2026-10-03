from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.responses import JSONResponse
from pydantic import SecretStr, ValidationError

from app.api.v1.routes.authentication import _set_session_cookies
from app.core.config import Settings
from app.schemas.authentication import AdminLoginRequest
from app.security.passwords import (
    MAXIMUM_PASSWORD_LENGTH,
    PasswordPolicyError,
    hash_password,
    verify_password,
)
from app.services.authentication import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME

RUNTIME_URL = "postgresql+asyncpg://commerce_runtime:UnitPass9Q7z@localhost/commerce"
AUTH_URL = "postgresql+asyncpg://commerce_auth:UnitPass9Q7z@localhost/commerce"
STOREFRONT_URL = "postgresql+asyncpg://commerce_storefront_app:UnitPass9Q7z@localhost/commerce"
CART_URL = "postgresql+asyncpg://commerce_cart_app:CartPass8M4x@localhost/commerce"
PRODUCTION = {
    "auth_database_url": AUTH_URL,
    "storefront_database_url": STOREFRONT_URL,
    "cart_database_url": CART_URL,
    "trusted_hosts": ["api.example.com"],
    "cors_origins": ["https://admin.example.com"],
    "login_limit_hmac_key": "A7f9K2m4Z8q1R5s3T6u0V4w8X2y9B7c3D5e",
    "media_local_root": Path(Path(__file__).resolve().anchor) / "commerce-media-test",
    "media_allow_local_in_production": True,
}


def test_passwords_use_argon2id_and_verify_without_storing_plaintext() -> None:
    password = "a secure administrator password"
    encoded = hash_password(password)
    assert encoded.startswith("$argon2id$")
    assert password not in encoded
    assert verify_password(password, encoded)
    assert not verify_password("wrong administrator password", encoded)
    assert not verify_password(password, None)


def test_password_policy_rejects_short_passwords() -> None:
    with pytest.raises(PasswordPolicyError, match="at least 12"):
        hash_password("too-short")


def test_login_schema_rejects_oversized_password_without_revealing_it() -> None:
    password = "x" * (MAXIMUM_PASSWORD_LENGTH + 1)

    with pytest.raises(ValidationError) as error:
        AdminLoginRequest(email="admin@example.com", password=SecretStr(password))
    assert password not in str(error.value)


def test_production_session_cookies_are_secure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    settings = Settings(environment="production", database_url=RUNTIME_URL, **PRODUCTION)
    response = JSONResponse({"status": "authenticated"})
    _set_session_cookies(
        response,
        settings=settings,
        token="opaque-session-token",
        csrf_token="opaque-csrf-token",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    cookies = [
        value.decode("latin-1")
        for name, value in response.raw_headers
        if name.lower() == b"set-cookie"
    ]
    session_cookie = next(cookie for cookie in cookies if cookie.startswith(SESSION_COOKIE_NAME))
    csrf_cookie = next(cookie for cookie in cookies if cookie.startswith(CSRF_COOKIE_NAME))
    assert "HttpOnly" in session_cookie
    assert "Secure" in session_cookie
    assert "SameSite=strict" in session_cookie
    assert "Secure" in csrf_cookie
    assert "SameSite=strict" in csrf_cookie
    assert "HttpOnly" not in csrf_cookie
