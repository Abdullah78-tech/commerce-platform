from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, SecretStr


class AdminLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: SecretStr


class AdminLoginResponse(BaseModel):
    status: Literal["authenticated"]
    expires_at: datetime


class AdminLogoutResponse(BaseModel):
    status: Literal["logged_out"]
