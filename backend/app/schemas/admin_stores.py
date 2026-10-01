"""Safe administrator store-selection projections."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.security.permissions import StoreRole


class StrictAdminStoreModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AuthorizedStoreSummary(StrictAdminStoreModel):
    id: UUID
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=100)
    authorization_scope: Literal["platform", "store"]
    role: StoreRole | None


class AuthorizedStorePage(StrictAdminStoreModel):
    items: list[AuthorizedStoreSummary] = Field(max_length=50)
    next_cursor: str | None = Field(default=None, max_length=512)
