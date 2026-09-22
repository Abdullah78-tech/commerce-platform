from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIRECTORY / ".env",
        env_file_encoding="utf-8",
        env_prefix="COMMERCE_",
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    app_name: str = "Commerce Platform API"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:3000"]
    admin_session_ttl_minutes: int = Field(default=480, ge=5, le=1440)
    admin_login_window_minutes: int = Field(default=15, ge=1, le=60)
    admin_login_max_failures: int = Field(default=5, ge=3, le=20)
    admin_login_block_minutes: int = Field(default=15, ge=1, le=1440)
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL", repr=False)
    migration_database_url: str | None = Field(
        default=None, validation_alias="MIGRATION_DATABASE_URL", repr=False
    )

    @model_validator(mode="after")
    def validate_database_configuration(self) -> Self:
        for name, value, role in (
            ("DATABASE_URL", self.database_url, "commerce_runtime"),
            ("MIGRATION_DATABASE_URL", self.migration_database_url, "commerce_migration"),
        ):
            if value is not None:
                validate_database_url(name, value, role, self.environment == "production")
        if self.environment == "production" and not self.database_url:
            raise ValueError("DATABASE_URL is required in production")
        return self

    def require_database_url(self) -> str:
        if not self.database_url:
            raise ValueError("DATABASE_URL is required for database access")
        return self.database_url

    def require_migration_database_url(self) -> str:
        if not self.migration_database_url:
            raise ValueError("MIGRATION_DATABASE_URL is required for Alembic")
        return self.migration_database_url

    @property
    def secure_admin_cookies(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def reject_wildcard_cors_origins(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origins are not allowed")
        return self


def validate_database_url(name: str, value: str, role: str, production: bool) -> None:
    try:
        url = make_url(value)
        valid = (
            url.drivername == "postgresql+asyncpg"
            and url.username == role
            and bool(url.password)
            and bool(url.host)
            and bool(url.database)
            and (url.port is None or 1 <= url.port <= 65535)
            and set(url.query) <= {"ssl"}
        )
    except (ArgumentError, ValueError):
        raise ValueError(f"{name} must be a valid PostgreSQL asyncpg URL") from None
    if not valid:
        raise ValueError(f"{name} must use PostgreSQL asyncpg with the {role} role")
    password = (url.password or "").casefold()
    if production and (
        any(marker in password for marker in ("replace", "placeholder", "changeme", "change-me"))
        or password in {"password", "secret", "postgres", "commerce", "example", "test"}
    ):
        raise ValueError(f"{name} must not use placeholder credentials in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
