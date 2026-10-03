import asyncio
import builtins
import importlib
import runpy
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from alembic import context
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import MigrationSettings, Settings, get_settings
from app.database.session import (
    get_async_engine,
    get_async_session_factory,
    get_auth_async_engine,
    get_auth_async_session_factory,
    get_cart_async_engine,
    get_cart_async_session_factory,
    get_storefront_async_engine,
    get_storefront_async_session_factory,
)

BACKEND = Path(__file__).resolve().parents[1]
RUNTIME_URL = "postgresql+asyncpg://commerce_runtime:UnitPass9Q7z@localhost/commerce"
MIGRATION_URL = "postgresql+asyncpg://commerce_migration:UnitPass9Q7z@localhost/commerce"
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


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DATABASE_URL",
        "AUTH_DATABASE_URL",
        "STOREFRONT_DATABASE_URL",
        "CART_DATABASE_URL",
        "MIGRATION_DATABASE_URL",
        "COMMERCE_ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


def test_database_urls_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", RUNTIME_URL)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
    monkeypatch.setenv("AUTH_DATABASE_URL", AUTH_URL)
    monkeypatch.setenv("STOREFRONT_DATABASE_URL", STOREFRONT_URL)
    monkeypatch.setenv("CART_DATABASE_URL", CART_URL)
    settings = Settings()
    assert settings.require_database_url() == RUNTIME_URL
    assert settings.require_migration_database_url() == MIGRATION_URL
    assert settings.require_auth_database_url() == AUTH_URL
    assert settings.require_storefront_database_url() == STOREFRONT_URL
    assert settings.require_cart_database_url() == CART_URL
    assert "UnitPass9Q7z" not in repr(settings)


def test_development_has_no_implicit_database() -> None:
    settings = Settings()
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        settings.require_database_url()
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        settings.require_migration_database_url()
    with pytest.raises(ValueError, match="AUTH_DATABASE_URL is required"):
        settings.require_auth_database_url()
    with pytest.raises(ValueError, match="STOREFRONT_DATABASE_URL is required"):
        settings.require_storefront_database_url()
    with pytest.raises(ValueError, match="CART_DATABASE_URL is required"):
        settings.require_cart_database_url()


def test_application_database_urls_never_fall_back_to_each_other() -> None:
    without_runtime = Settings(
        auth_database_url=AUTH_URL,
        storefront_database_url=STOREFRONT_URL,
        cart_database_url=CART_URL,
        migration_database_url=MIGRATION_URL,
    )
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        without_runtime.require_database_url()

    without_auth = Settings(
        database_url=RUNTIME_URL,
        storefront_database_url=STOREFRONT_URL,
        cart_database_url=CART_URL,
        migration_database_url=MIGRATION_URL,
    )
    with pytest.raises(ValueError, match="AUTH_DATABASE_URL is required"):
        without_auth.require_auth_database_url()

    without_storefront = Settings(
        database_url=RUNTIME_URL,
        auth_database_url=AUTH_URL,
        cart_database_url=CART_URL,
        migration_database_url=MIGRATION_URL,
    )
    with pytest.raises(ValueError, match="STOREFRONT_DATABASE_URL is required"):
        without_storefront.require_storefront_database_url()

    without_cart = Settings(
        database_url=RUNTIME_URL,
        auth_database_url=AUTH_URL,
        storefront_database_url=STOREFRONT_URL,
        migration_database_url=MIGRATION_URL,
    )
    with pytest.raises(ValueError, match="CART_DATABASE_URL is required"):
        without_cart.require_cart_database_url()


def test_application_engines_use_separate_role_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings.model_validate(
        {
            "environment": "test",
            "database_url": RUNTIME_URL,
            "auth_database_url": AUTH_URL,
            "storefront_database_url": STOREFRONT_URL,
            "cart_database_url": CART_URL,
        }
    )
    monkeypatch.setattr("app.database.session.get_settings", lambda: settings)
    get_async_session_factory.cache_clear()
    get_auth_async_session_factory.cache_clear()
    get_storefront_async_session_factory.cache_clear()
    get_cart_async_session_factory.cache_clear()
    get_async_engine.cache_clear()
    get_auth_async_engine.cache_clear()
    get_storefront_async_engine.cache_clear()
    get_cart_async_engine.cache_clear()
    runtime_engine = get_async_engine()
    auth_engine = get_auth_async_engine()
    storefront_engine = get_storefront_async_engine()
    cart_engine = get_cart_async_engine()
    try:
        assert runtime_engine is not auth_engine
        assert storefront_engine is not runtime_engine
        assert storefront_engine is not auth_engine
        assert cart_engine not in {runtime_engine, auth_engine, storefront_engine}
        assert runtime_engine.url.username == "commerce_runtime"
        assert auth_engine.url.username == "commerce_auth"
        assert storefront_engine.url.username == "commerce_storefront_app"
        assert cart_engine.url.username == "commerce_cart_app"
        assert get_async_session_factory().kw["bind"] is runtime_engine
        assert get_auth_async_session_factory().kw["bind"] is auth_engine
        assert get_storefront_async_session_factory().kw["bind"] is storefront_engine
        assert get_cart_async_session_factory().kw["bind"] is cart_engine
    finally:
        asyncio.run(runtime_engine.dispose())
        asyncio.run(auth_engine.dispose())
        asyncio.run(storefront_engine.dispose())
        asyncio.run(cart_engine.dispose())
        get_async_session_factory.cache_clear()
        get_auth_async_session_factory.cache_clear()
        get_storefront_async_session_factory.cache_clear()
        get_cart_async_session_factory.cache_clear()
        get_async_engine.cache_clear()
        get_auth_async_engine.cache_clear()
        get_storefront_async_engine.cache_clear()
        get_cart_async_engine.cache_clear()


def test_production_requires_runtime_url() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL is required in production"):
        Settings(environment="production")


@pytest.mark.parametrize(
    "field",
    [
        "database_url",
        "auth_database_url",
        "storefront_database_url",
        "cart_database_url",
        "migration_database_url",
    ],
)
@pytest.mark.parametrize(
    "password", ["replace-with-a-password", "changeme", "password", "PLACEHOLDER"]
)
def test_production_rejects_placeholder_credentials(field: str, password: str) -> None:
    urls = {
        "database_url": RUNTIME_URL,
        "auth_database_url": AUTH_URL,
        "storefront_database_url": STOREFRONT_URL,
        "cart_database_url": CART_URL,
        "migration_database_url": MIGRATION_URL,
    }
    current_password = make_url(urls[field]).password
    assert current_password is not None
    urls[field] = urls[field].replace(current_password, quote(password, safe=""))
    with pytest.raises(ValidationError, match="placeholder credentials") as error:
        Settings(
            environment="production",
            database_url=urls["database_url"],
            auth_database_url=urls["auth_database_url"],
            storefront_database_url=urls["storefront_database_url"],
            cart_database_url=urls["cart_database_url"],
            migration_database_url=urls["migration_database_url"],
            trusted_hosts=PRODUCTION["trusted_hosts"],
            cors_origins=PRODUCTION["cors_origins"],
            login_limit_hmac_key=PRODUCTION["login_limit_hmac_key"],
        )
    assert urls[field] not in str(error.value)


def test_runtime_production_does_not_need_owner_credentials() -> None:
    settings = Settings(environment="production", database_url=RUNTIME_URL, **PRODUCTION)
    assert settings.migration_database_url is None
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        settings.require_migration_database_url()


def test_production_rejects_reused_cart_password() -> None:
    reused = CART_URL.replace("CartPass8M4x", "UnitPass9Q7z")
    with pytest.raises(ValidationError, match="credentials must be distinct"):
        Settings.model_validate(
            PRODUCTION
            | {
                "environment": "production",
                "database_url": RUNTIME_URL,
                "cart_database_url": reused,
            }
        )


@pytest.mark.parametrize(
    "url",
    [
        MIGRATION_URL,
        RUNTIME_URL.replace("commerce_runtime", "commerce_bootstrap"),
        RUNTIME_URL.replace("postgresql+asyncpg", "sqlite"),
        RUNTIME_URL.replace("UnitPass9Q7z", ""),
        RUNTIME_URL.replace("localhost", "localhost:invalid"),
        RUNTIME_URL + "?user=commerce_bootstrap",
        "not-a-url",
    ],
)
def test_runtime_rejects_invalid_or_privileged_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(database_url=url)


def test_migration_rejects_runtime_role() -> None:
    with pytest.raises(ValidationError, match="commerce_migration"):
        Settings(migration_database_url=RUNTIME_URL)


@pytest.mark.parametrize("url", [RUNTIME_URL, AUTH_URL, CART_URL, MIGRATION_URL])
def test_storefront_rejects_every_other_database_role(url: str) -> None:
    with pytest.raises(ValidationError, match="commerce_storefront_app"):
        Settings(storefront_database_url=url)


def test_storefront_engine_never_falls_back_to_another_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        environment="test",
        database_url=RUNTIME_URL,
        auth_database_url=AUTH_URL,
        migration_database_url=MIGRATION_URL,
    )
    monkeypatch.setattr("app.database.session.get_settings", lambda: settings)
    get_storefront_async_session_factory.cache_clear()
    get_storefront_async_engine.cache_clear()
    try:
        with pytest.raises(ValueError, match="STOREFRONT_DATABASE_URL is required"):
            get_storefront_async_engine()
    finally:
        get_storefront_async_session_factory.cache_clear()
        get_storefront_async_engine.cache_clear()


@pytest.mark.parametrize("url", [RUNTIME_URL, AUTH_URL, STOREFRONT_URL, MIGRATION_URL])
def test_cart_rejects_every_other_database_role(url: str) -> None:
    with pytest.raises(ValidationError, match="commerce_cart_app"):
        Settings(cart_database_url=url)


def test_cart_engine_never_falls_back_to_another_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        environment="test",
        database_url=RUNTIME_URL,
        auth_database_url=AUTH_URL,
        storefront_database_url=STOREFRONT_URL,
        migration_database_url=MIGRATION_URL,
    )
    monkeypatch.setattr("app.database.session.get_settings", lambda: settings)
    get_cart_async_session_factory.cache_clear()
    get_cart_async_engine.cache_clear()
    try:
        with pytest.raises(ValueError, match="CART_DATABASE_URL is required"):
            get_cart_async_engine()
    finally:
        get_cart_async_session_factory.cache_clear()
        get_cart_async_engine.cache_clear()


def test_production_accepts_percent_encoded_password_and_tls() -> None:
    url = RUNTIME_URL.replace("UnitPass9Q7z", "encoded%40%25%27credential") + "?ssl=require"
    assert Settings(environment="production", database_url=url, **PRODUCTION).database_url == url


class ConfigurationCaptured(Exception):
    """Stop Alembic before it can connect or run any migration."""


@pytest.mark.parametrize("offline", [True, False])
def test_alembic_selects_owner_url_and_imports_models(
    monkeypatch: pytest.MonkeyPatch, offline: bool
) -> None:
    owner_url = MIGRATION_URL.replace("UnitPass9Q7z", "encoded%40%25credential")
    settings = MigrationSettings(migration_database_url=owner_url)
    monkeypatch.setattr("app.core.config.get_migration_settings", lambda: settings)
    config = Config(str(BACKEND / "alembic.ini"))
    assert config.get_main_option("sqlalchemy.url") is None
    config.set_main_option("sqlalchemy.url", RUNTIME_URL)
    monkeypatch.setattr(context, "config", config, raising=False)
    monkeypatch.setattr(context, "is_offline_mode", lambda: offline)
    original_import = builtins.__import__
    imported_models = False

    def track_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> Any:
        nonlocal imported_models
        result = original_import(name, globals, locals, fromlist, level)
        if name == "app" and "models" in fromlist:
            imported_models = True
        return result

    monkeypatch.setattr(builtins, "__import__", track_import)

    def capture_offline(**kwargs: object) -> None:
        assert imported_models
        assert kwargs["url"] == owner_url
        assert (
            kwargs["target_metadata"] is importlib.import_module("app.database.base").Base.metadata
        )
        raise ConfigurationCaptured

    def capture_online(section: dict[str, str], **kwargs: object) -> None:
        assert imported_models
        assert section["sqlalchemy.url"] == owner_url
        raise ConfigurationCaptured

    monkeypatch.setattr(context, "configure", capture_offline)
    monkeypatch.setattr("sqlalchemy.ext.asyncio.async_engine_from_config", capture_online)
    with pytest.raises(ConfigurationCaptured):
        runpy.run_path(str(BACKEND / "alembic/env.py"))


def test_alembic_never_falls_back_to_runtime_url(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = MigrationSettings()
    monkeypatch.setattr("app.core.config.get_migration_settings", lambda: settings)
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", RUNTIME_URL)
    monkeypatch.setattr(context, "config", config, raising=False)
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        runpy.run_path(str(BACKEND / "alembic/env.py"))
