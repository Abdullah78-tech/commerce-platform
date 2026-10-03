import ipaddress
from functools import lru_cache
from pathlib import Path
from tempfile import gettempdir
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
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
    trusted_hosts: list[str] = []
    trusted_proxy_addresses: list[str] = []
    storefront_local_domain_map: dict[str, str] = Field(default_factory=dict)
    admin_secure_cookies: bool | None = None
    request_body_max_bytes: int = Field(default=1_048_576, ge=8192, le=10_485_760)
    auth_body_max_bytes: int = Field(default=8192, ge=1024, le=1_048_576)
    media_upload_max_bytes: int = Field(default=5_242_880, ge=1024, le=5_242_880)
    media_processing_timeout_seconds: int = Field(default=10, ge=1, le=30)
    media_local_root: Path | None = None
    media_allow_local_in_production: bool = False
    login_client_five_minute_max: int = Field(default=20, ge=1)
    login_client_hour_max: int = Field(default=100, ge=1)
    login_global_minute_max: int = Field(default=600, ge=1)
    login_limit_hmac_key: SecretStr | None = Field(default=None, repr=False)
    admin_session_ttl_minutes: int = Field(default=480, ge=5, le=1440)
    admin_login_window_minutes: int = Field(default=15, ge=1, le=60)
    admin_login_max_failures: int = Field(default=5, ge=3, le=20)
    admin_login_block_minutes: int = Field(default=15, ge=1, le=1440)
    cart_body_max_bytes: int = Field(default=16_384, ge=1024, le=131_072)
    cart_max_active_lines: int = Field(default=50, ge=1, le=100)
    cart_token_ttl_days: int = Field(default=30, ge=1, le=90)
    cart_reservation_ttl_minutes: int = Field(default=15, ge=5, le=60)
    cart_reservation_max_lifetime_minutes: int = Field(default=120, ge=15, le=1440)
    cart_secure_cookies: bool | None = None
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL", repr=False)
    auth_database_url: str | None = Field(
        default=None, validation_alias="AUTH_DATABASE_URL", repr=False
    )
    storefront_database_url: str | None = Field(
        default=None, validation_alias="STOREFRONT_DATABASE_URL", repr=False
    )
    cart_database_url: str | None = Field(
        default=None, validation_alias="CART_DATABASE_URL", repr=False
    )
    migration_database_url: str | None = Field(
        default=None, validation_alias="MIGRATION_DATABASE_URL", repr=False
    )

    @model_validator(mode="after")
    def validate_database_configuration(self) -> Self:
        for name, value, role in (
            ("DATABASE_URL", self.database_url, "commerce_runtime"),
            ("AUTH_DATABASE_URL", self.auth_database_url, "commerce_auth"),
            (
                "STOREFRONT_DATABASE_URL",
                self.storefront_database_url,
                "commerce_storefront_app",
            ),
            ("CART_DATABASE_URL", self.cart_database_url, "commerce_cart_app"),
            ("MIGRATION_DATABASE_URL", self.migration_database_url, "commerce_migration"),
        ):
            if value is not None:
                validate_database_url(name, value, role, self.environment == "production")
        if self.auth_body_max_bytes > self.request_body_max_bytes:
            raise ValueError("Authentication body maximum exceeds application maximum")
        if self.cart_reservation_ttl_minutes > self.cart_reservation_max_lifetime_minutes:
            raise ValueError("Cart reservation lifetime must not be shorter than its refresh TTL")
        if self.cart_reservation_max_lifetime_minutes > self.cart_token_ttl_days * 1440:
            raise ValueError("Cart reservations must not outlive the cart token")
        if self.environment == "production":
            if self.debug:
                raise ValueError("Production debug mode is forbidden")
            if not self.database_url:
                raise ValueError("DATABASE_URL is required in production")
            if not self.auth_database_url:
                raise ValueError("AUTH_DATABASE_URL is required in production")
            if not self.storefront_database_url:
                raise ValueError("STOREFRONT_DATABASE_URL is required in production")
            if not self.cart_database_url:
                raise ValueError("CART_DATABASE_URL is required in production")
            cart_password = make_url(self.cart_database_url).password
            other_passwords = {
                make_url(value).password
                for value in (
                    self.database_url,
                    self.auth_database_url,
                    self.storefront_database_url,
                    self.migration_database_url,
                )
                if value is not None
            }
            if cart_password in other_passwords:
                raise ValueError("CART_DATABASE_URL credentials must be distinct")
            if self.admin_secure_cookies is False:
                raise ValueError("Production administrator cookies must be secure")
            if self.cart_secure_cookies is False:
                raise ValueError("Production cart cookies must be secure")
            if not self.trusted_hosts or any(
                "*" in host or host in {"localhost", "127.0.0.1", "testserver"}
                for host in self.trusted_hosts
            ):
                raise ValueError("Explicit real trusted hosts are required in production")
            key = self.login_limit_hmac_key.get_secret_value() if self.login_limit_hmac_key else ""
            if len(key) < 32 or is_placeholder(key):
                raise ValueError("A non-placeholder LOGIN_LIMIT_HMAC_KEY is required in production")
            for origin in self.cors_origins:
                parsed = urlsplit(origin)
                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or parsed.path
                    or parsed.query
                    or parsed.fragment
                    or parsed.username
                    or "*" in origin
                    or parsed.hostname in {"localhost", "127.0.0.1"}
                ):
                    raise ValueError("Production CORS origins must be explicit HTTPS origins")
            if not self.media_allow_local_in_production or self.media_local_root is None:
                raise ValueError(
                    "Production media storage requires explicit protected local storage"
                )
            root = self.media_local_root
            if (
                not root.is_absolute()
                or root.is_relative_to(BACKEND_DIRECTORY.parent)
                or root.is_relative_to(Path(gettempdir()))
                or root != root.resolve()
            ):
                raise ValueError("Production media storage root is unsafe")
            if self.storefront_local_domain_map:
                raise ValueError("Local storefront domain mappings are forbidden in production")
        for host in self.trusted_hosts:
            if not host or "/" in host or ":" in host or "*" in host:
                raise ValueError("Trusted hosts must be explicit hostnames")
        for address in self.trusted_proxy_addresses:
            try:
                ipaddress.ip_address(address)
            except ValueError:
                raise ValueError("Trusted proxy addresses must be IP literals") from None
        for alias, canonical in self.storefront_local_domain_map.items():
            normalized_alias = alias.casefold().rstrip(".")
            if normalized_alias != alias or not (
                alias == "localhost" or alias.endswith(".localhost") or alias.endswith(".test")
            ):
                raise ValueError("Storefront development aliases must use localhost or .test")
            if canonical.casefold().rstrip(".") != canonical or "." not in canonical:
                raise ValueError("Storefront development mappings require canonical domains")
        return self

    def require_database_url(self) -> str:
        if not self.database_url:
            raise ValueError("DATABASE_URL is required for database access")
        return self.database_url

    def require_migration_database_url(self) -> str:
        if not self.migration_database_url:
            raise ValueError("MIGRATION_DATABASE_URL is required for Alembic")
        return self.migration_database_url

    def require_auth_database_url(self) -> str:
        if not self.auth_database_url:
            raise ValueError("AUTH_DATABASE_URL is required for authentication")
        return self.auth_database_url

    def require_storefront_database_url(self) -> str:
        if not self.storefront_database_url:
            raise ValueError("STOREFRONT_DATABASE_URL is required for public storefront access")
        return self.storefront_database_url

    def require_cart_database_url(self) -> str:
        if not self.cart_database_url:
            raise ValueError("CART_DATABASE_URL is required for cart access")
        return self.cart_database_url

    def require_login_limit_hmac_key(self) -> str:
        if self.login_limit_hmac_key is None:
            raise ValueError("LOGIN_LIMIT_HMAC_KEY is required for authentication")
        return self.login_limit_hmac_key.get_secret_value()

    @property
    def secure_admin_cookies(self) -> bool:
        return (
            self.admin_secure_cookies
            if self.admin_secure_cookies is not None
            else self.environment == "production"
        )

    @property
    def secure_cart_cookies(self) -> bool:
        return (
            self.cart_secure_cookies
            if self.cart_secure_cookies is not None
            else self.environment == "production"
        )

    @model_validator(mode="after")
    def reject_wildcard_cors_origins(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origins are not allowed")
        return self


class MigrationSettings(BaseSettings):
    model_config = Settings.model_config

    environment: Literal["development", "test", "production"] = "development"
    migration_database_url: str | None = Field(
        default=None, validation_alias="MIGRATION_DATABASE_URL", repr=False
    )

    @model_validator(mode="after")
    def validate_owner_url(self) -> Self:
        if self.migration_database_url is not None:
            validate_database_url(
                "MIGRATION_DATABASE_URL",
                self.migration_database_url,
                "commerce_migration",
                self.environment == "production",
            )
        return self

    def require_migration_database_url(self) -> str:
        if not self.migration_database_url:
            raise ValueError("MIGRATION_DATABASE_URL is required for Alembic and operator scripts")
        return self.migration_database_url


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
    if production and is_placeholder(password):
        raise ValueError(f"{name} must not use placeholder credentials in production")


def is_placeholder(value: str) -> bool:
    lowered = value.casefold()
    return any(
        marker in lowered
        for marker in ("replace", "placeholder", "changeme", "change-me", "test-only")
    ) or lowered in {"password", "secret", "postgres", "commerce", "example", "test"}


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_migration_settings() -> MigrationSettings:
    return MigrationSettings()
