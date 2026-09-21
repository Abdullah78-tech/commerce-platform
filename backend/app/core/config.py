from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIRECTORY / ".env",
        env_file_encoding="utf-8",
        env_prefix="COMMERCE_",
        extra="ignore",
    )

    app_name: str = "Commerce Platform API"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:3000"]
    database_url: str = (
        "postgresql+asyncpg://commerce:replace-with-a-local-password@localhost:5432/commerce"
    )

    @model_validator(mode="after")
    def reject_wildcard_cors_origins(self) -> Self:
        if "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origins are not allowed")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
