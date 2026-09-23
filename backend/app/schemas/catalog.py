from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Slug = Annotated[
    str,
    StringConstraints(
        strip_whitespace=False,
        min_length=1,
        max_length=160,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
DraftOrActiveStatus = Literal["draft", "active"]


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VersionRequest(StrictRequest):
    expected_version: int = Field(ge=1)


class CategoryCreateRequest(StrictRequest):
    name: Name
    slug: Slug
    parent_id: UUID | None = None
    sort_position: int = Field(default=0, ge=0)


class CategoryUpdateRequest(VersionRequest):
    name: Name | None = None
    slug: Slug | None = None
    status: DraftOrActiveStatus | None = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not (self.model_fields_set - {"expected_version"}):
            raise ValueError("At least one category field must be supplied")
        for field in self.model_fields_set & {"name", "slug", "status"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class CategoryMoveRequest(VersionRequest):
    parent_id: UUID | None = None
    sort_position: int = Field(default=0, ge=0)


class ReorderRequest(VersionRequest):
    sort_position: int = Field(ge=0)


class ArchiveRequest(VersionRequest):
    pass


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    parent_id: UUID | None
    name: str
    slug: str
    status: Literal["draft", "active", "archived"]
    sort_position: int
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class CategoryPageResponse(BaseModel):
    items: list[CategoryResponse]
    next_cursor: str | None


class CollectionCreateRequest(StrictRequest):
    name: Name
    slug: Slug
    description: str | None = Field(default=None, max_length=10_000)
    sort_position: int = Field(default=0, ge=0)


class CollectionUpdateRequest(VersionRequest):
    name: Name | None = None
    slug: Slug | None = None
    description: str | None = Field(default=None, max_length=10_000)
    status: DraftOrActiveStatus | None = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not (self.model_fields_set - {"expected_version"}):
            raise ValueError("At least one collection field must be supplied")
        for field in self.model_fields_set & {"name", "slug", "status"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class CollectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    name: str
    slug: str
    description: str | None
    status: Literal["draft", "active", "archived"]
    sort_position: int
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class CollectionPageResponse(BaseModel):
    items: list[CollectionResponse]
    next_cursor: str | None


class ProductCreateRequest(StrictRequest):
    name: Name
    slug: Slug
    short_description: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=50_000)


class ProductUpdateRequest(VersionRequest):
    name: Name | None = None
    slug: Slug | None = None
    short_description: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=50_000)
    status: DraftOrActiveStatus | None = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not (self.model_fields_set - {"expected_version"}):
            raise ValueError("At least one product field must be supplied")
        for field in self.model_fields_set & {"name", "slug", "status"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    name: str
    slug: str
    short_description: str | None
    description: str | None
    status: Literal["draft", "active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None
    archived_at: datetime | None


class ProductPageResponse(BaseModel):
    items: list[ProductResponse]
    next_cursor: str | None


class AssignmentInput(StrictRequest):
    target_id: UUID
    sort_position: int = Field(default=0, ge=0)


class ReplaceAssignmentsRequest(VersionRequest):
    assignments: list[AssignmentInput] = Field(max_length=500)

    @model_validator(mode="after")
    def reject_duplicate_targets(self) -> Self:
        target_ids = [item.target_id for item in self.assignments]
        if len(target_ids) != len(set(target_ids)):
            raise ValueError("Assignment target IDs must be unique")
        return self


class AssignmentResponse(BaseModel):
    id: UUID
    target_id: UUID
    sort_position: int
    assigned_at: datetime


class ProductAssignmentsResponse(BaseModel):
    product_id: UUID
    product_version: int
    assignments: list[AssignmentResponse]
