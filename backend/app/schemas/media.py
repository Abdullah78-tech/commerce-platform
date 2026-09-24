"""Strict administrator media requests and safe response projections."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MediaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class MediaAssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["processing", "ready", "failed", "archived"]
    version: int
    mime_type: str | None
    checksum_sha256: str | None
    byte_size: int | None
    width: int | None
    height: int | None
    failure_code: str | None
    created_at: datetime
    ready_at: datetime | None
    failed_at: datetime | None
    archived_at: datetime | None


class MediaPageResponse(BaseModel):
    items: list[MediaAssetResponse]
    next_cursor: UUID | None


class MediaVersionRequest(MediaRequest):
    expected_version: int = Field(gt=0)


class GalleryItemInput(MediaRequest):
    asset_id: UUID
    alt_text: str = Field(min_length=1, max_length=300)

    @field_validator("alt_text")
    @classmethod
    def normalize_alt_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Alt text cannot be empty")
        return value


class ReplaceProductGalleryRequest(MediaRequest):
    expected_version: int = Field(gt=0)
    primary_asset_id: UUID | None
    items: list[GalleryItemInput] = Field(max_length=50)

    @model_validator(mode="after")
    def validate_gallery(self) -> Self:
        ids = [item.asset_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Media assets must be unique in a gallery")
        if (self.primary_asset_id is None) != (not self.items):
            raise ValueError("A nonempty gallery requires one primary image")
        if self.primary_asset_id is not None and self.primary_asset_id not in ids:
            raise ValueError("Primary image must be in the gallery")
        return self


class ReplaceVariantGalleryRequest(MediaRequest):
    expected_product_version: int = Field(gt=0)
    expected_variant_version: int = Field(gt=0)
    items: list[GalleryItemInput] = Field(max_length=20)

    @model_validator(mode="after")
    def validate_gallery(self) -> Self:
        ids = [item.asset_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Media assets must be unique in a gallery")
        return self


class SetPrimaryImageRequest(MediaRequest):
    expected_version: int = Field(gt=0)
    asset_id: UUID


class ReorderImagesRequest(MediaRequest):
    expected_version: int = Field(gt=0)
    asset_ids: list[UUID] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_assets(self) -> Self:
        if len(self.asset_ids) != len(set(self.asset_ids)):
            raise ValueError("Media assets must be unique in an order")
        return self


class UpdateAltTextRequest(MediaRequest):
    expected_version: int = Field(gt=0)
    alt_text: str = Field(min_length=1, max_length=300)

    @field_validator("alt_text")
    @classmethod
    def normalize_alt_text(cls, value: str) -> str:
        return GalleryItemInput.normalize_alt_text(value)


class GalleryItemResponse(BaseModel):
    assignment_id: UUID
    asset_id: UUID
    sort_position: int
    is_primary: bool
    alt_text: str
    media_status: str
    mime_type: str | None


class ProductGalleryResponse(BaseModel):
    product_id: UUID
    product_version: int
    items: list[GalleryItemResponse]


class VariantGalleryResponse(BaseModel):
    product_id: UUID
    variant_id: UUID
    product_version: int
    variant_version: int
    items: list[GalleryItemResponse]
