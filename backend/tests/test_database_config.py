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

from app.core.config import Settings, get_settings

BACKEND = Path(__file__).resolve().parents[1]
RUNTIME_URL = "postgresql+asyncpg://commerce_runtime:test-only@localhost/commerce"
MIGRATION_URL = "postgresql+asyncpg://commerce_migration:test-only@localhost/commerce"


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "MIGRATION_DATABASE_URL", "COMMERCE_ENVIRONMENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


def test_database_urls_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", RUNTIME_URL)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
    settings = Settings()
    assert settings.require_database_url() == RUNTIME_URL
    assert settings.require_migration_database_url() == MIGRATION_URL
    assert "test-only" not in repr(settings)


def test_development_has_no_implicit_database() -> None:
    settings = Settings()
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        settings.require_database_url()
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        settings.require_migration_database_url()


def test_production_requires_runtime_url() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL is required in production"):
        Settings(environment="production")


@pytest.mark.parametrize("field", ["database_url", "migration_database_url"])
@pytest.mark.parametrize(
    "password", ["replace-with-a-password", "changeme", "password", "PLACEHOLDER"]
)
def test_production_rejects_placeholder_credentials(field: str, password: str) -> None:
    urls = {"database_url": RUNTIME_URL, "migration_database_url": MIGRATION_URL}
    urls[field] = urls[field].replace("test-only", quote(password, safe=""))
    with pytest.raises(ValidationError, match="placeholder credentials") as error:
        Settings(
            environment="production",
            database_url=urls["database_url"],
            migration_database_url=urls["migration_database_url"],
        )
    assert urls[field] not in str(error.value)


def test_runtime_production_does_not_need_owner_credentials() -> None:
    settings = Settings(environment="production", database_url=RUNTIME_URL)
    assert settings.migration_database_url is None
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        settings.require_migration_database_url()


@pytest.mark.parametrize(
    "url",
    [
        MIGRATION_URL,
        RUNTIME_URL.replace("commerce_runtime", "commerce_bootstrap"),
        RUNTIME_URL.replace("postgresql+asyncpg", "sqlite"),
        RUNTIME_URL.replace("test-only", ""),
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


def test_production_accepts_percent_encoded_password_and_tls() -> None:
    url = RUNTIME_URL.replace("test-only", "encoded%40%25%27credential") + "?ssl=require"
    assert Settings(environment="production", database_url=url).database_url == url


class ConfigurationCaptured(Exception):
    """Stop Alembic before it can connect or run any migration."""


@pytest.mark.parametrize("offline", [True, False])
def test_alembic_selects_owner_url_and_imports_models(
    monkeypatch: pytest.MonkeyPatch, offline: bool
) -> None:
    owner_url = MIGRATION_URL.replace("test-only", "encoded%40%25credential")
    settings = Settings(database_url=RUNTIME_URL, migration_database_url=owner_url)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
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
    settings = Settings(database_url=RUNTIME_URL)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", RUNTIME_URL)
    monkeypatch.setattr(context, "config", config, raising=False)
    with pytest.raises(ValueError, match="MIGRATION_DATABASE_URL is required"):
        runpy.run_path(str(BACKEND / "alembic/env.py"))
