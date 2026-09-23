from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class AdminLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: SecretStr

    @field_validator("password")
    @classmethod
    def password_length(cls, value: SecretStr) -> SecretStr:
        if not 1 <= len(value.get_secret_value()) <= 1024:
            raise ValueError("Password must contain 1 to 1024 characters")
        return value


class AdminLoginResponse(BaseModel):
    status: Literal["authenticated"]
    expires_at: datetime


class AdminLogoutResponse(BaseModel):
    status: Literal["logged_out"]
