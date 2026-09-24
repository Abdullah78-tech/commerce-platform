"""Store-scoped media lifecycle and historical gallery writes."""

import asyncio
import hashlib
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.repositories.catalog import CatalogRepository
from app.repositories.media import MediaRepository
from app.repositories.variants import VariantRepository
from app.schemas.media import (
    GalleryItemInput,
    GalleryItemResponse,
    ProductGalleryResponse,
    ReplaceProductGalleryRequest,
    ReplaceVariantGalleryRequest,
    VariantGalleryResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.media_image import MediaValidationError, sanitize_with_timeout
from app.services.media_storage import LocalMediaStorage, MediaStorage, MediaStorageError


def _now() -> datetime:
    return datetime.now(UTC)


class MediaService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        storage: MediaStorage | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.storage = storage
        self.catalog = CatalogRepository(session)
        self.variants = VariantRepository(session)
        self.repo = MediaRepository(session)
        self.audit = AuditService(session)

    def _storage(self) -> MediaStorage:
        if self.storage is None:
            self.storage = LocalMediaStorage(self.settings)
        return self.storage

    async def _flush(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    async def _ready_assets(self, assets: dict[UUID, MediaAsset], expected_count: int) -> bool:
        if len(assets) != expected_count:
            return False
        storage = await asyncio.to_thread(self._storage)
        for asset in assets.values():
            if (
                asset.status != "ready"
                or asset.storage_provider != storage.provider_name
                or asset.byte_size is None
                or asset.checksum_sha256 is None
            ):
                return False
            if not await asyncio.to_thread(
                storage.available, asset.storage_key, asset.byte_size, asset.checksum_sha256
            ):
                return False
        return True

    async def _store(self, context: StoreAccessContext) -> None:
        if not await self.catalog.lock_active_store(context=context):
            raise CatalogNotFoundError

    async def _product(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        *,
        lock: bool = False,
        expected_version: int | None = None,
    ) -> Product:
        product = await self.catalog.get_product(
            context=context, product_id=product_id, for_update=lock
        )
        if product is None:
            raise CatalogNotFoundError
        if expected_version is not None and product.version != expected_version:
            raise CatalogConflictError
        if lock and product.status == "archived":
            raise CatalogValidationError("Archived products cannot receive media")
        return product

    async def _variant(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        *,
        lock: bool = False,
        expected_version: int | None = None,
    ) -> ProductVariant:
        variant = await self.variants.get_variant(
            context=context, product_id=product_id, variant_id=variant_id, for_update=lock
        )
        if variant is None:
            raise CatalogNotFoundError
        if expected_version is not None and variant.version != expected_version:
            raise CatalogConflictError
        if lock and variant.status == "archived":
            raise CatalogValidationError("Archived variants cannot receive media")
        return variant

    async def upload(
        self,
        context: StoreAccessContext,
        *,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> MediaAsset:
        context.require(Permission.PRODUCT_MANAGE)
        if len(content) > self.settings.media_upload_max_bytes:
            raise MediaValidationError("too_large")
        image = await asyncio.to_thread(
            sanitize_with_timeout,
            content,
            filename,
            content_type,
            self.settings.media_processing_timeout_seconds,
            self.settings.media_upload_max_bytes,
        )
        await self._store(context)
        storage = await asyncio.to_thread(self._storage)
        key = storage.generate_key(image.extension)
        asset = MediaAsset(
            store_id=context.store_id,
            created_by_user_id=context.principal_user_id,
            storage_provider=storage.provider_name,
            storage_key=key,
            status="processing",
        )
        self.session.add(asset)
        await self._flush()
        try:
            await asyncio.to_thread(storage.write, key, image.content)
        except MediaStorageError:
            failed_at = _now()
            asset.status = "failed"
            asset.failure_code = "storage_failure"
            asset.failed_at = failed_at
            asset.updated_at = failed_at
            asset.version += 1
            await self._flush()
            self.audit.record_store_event(
                context=context,
                action="media.failed",
                subject_type="media_asset",
                subject_id=asset.id,
            )
            return asset
        now = _now()
        asset.status = "ready"
        asset.checksum_sha256 = hashlib.sha256(image.content).hexdigest()
        asset.mime_type = image.mime_type
        asset.byte_size = len(image.content)
        asset.width = image.width
        asset.height = image.height
        asset.ready_at = now
        asset.updated_at = now
        asset.version += 1
        try:
            await self._flush()
        except CatalogConflictError:
            await asyncio.to_thread(storage.delete, key)
            raise
        self.audit.record_store_event(
            context=context,
            action="media.uploaded",
            subject_type="media_asset",
            subject_id=asset.id,
        )
        return asset

    async def asset(self, context: StoreAccessContext, asset_id: UUID) -> MediaAsset:
        context.require(Permission.PRODUCT_READ)
        asset = await self.repo.asset(context.store_id, asset_id)
        if asset is None:
            raise CatalogNotFoundError
        return asset

    async def list_assets(
        self,
        context: StoreAccessContext,
        *,
        cursor: UUID | None,
        limit: int,
        status: str | None,
    ) -> list[MediaAsset]:
        context.require(Permission.PRODUCT_READ)
        return await self.repo.list_assets(
            context.store_id, cursor=cursor, limit=limit, status=status
        )

    async def content(self, context: StoreAccessContext, asset_id: UUID) -> tuple[bytes, str]:
        asset = await self.asset(context, asset_id)
        if asset.status != "ready" or asset.mime_type is None:
            raise CatalogNotFoundError
        storage = await asyncio.to_thread(self._storage)
        if asset.storage_provider != storage.provider_name:
            raise CatalogNotFoundError
        try:
            content = await asyncio.to_thread(storage.read, asset.storage_key)
        except MediaStorageError:
            raise CatalogNotFoundError from None
        if hashlib.sha256(content).hexdigest() != asset.checksum_sha256:
            raise CatalogNotFoundError
        return content, asset.mime_type

    async def archive(
        self, context: StoreAccessContext, asset_id: UUID, expected_version: int
    ) -> MediaAsset:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        for product_id in await self.repo.product_ids_using_asset(context.store_id, asset_id):
            await self.catalog.get_product(context=context, product_id=product_id, for_update=True)
        asset = await self.repo.asset(context.store_id, asset_id, lock=True)
        if asset is None:
            raise CatalogNotFoundError
        if asset.version != expected_version:
            raise CatalogConflictError
        if asset.status == "archived":
            return asset
        if await self.repo.active_product_uses_asset(context.store_id, asset_id):
            raise CatalogValidationError("Media assigned to an active product cannot be archived")
        now = _now()
        asset.status = "archived"
        asset.archived_at = now
        asset.updated_at = now
        asset.version += 1
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="media.archived",
            subject_type="media_asset",
            subject_id=asset.id,
        )
        return asset

    async def _gallery_items(
        self,
        store_id: UUID,
        rows: list[ProductMediaAssignment] | list[VariantMediaAssignment],
    ) -> list[GalleryItemResponse]:
        assets = await self.repo.assets_by_ids(store_id, {row.asset_id for row in rows})
        return [
            GalleryItemResponse(
                assignment_id=row.id,
                asset_id=row.asset_id,
                sort_position=row.sort_position,
                is_primary=(row.is_primary if isinstance(row, ProductMediaAssignment) else False),
                alt_text=row.alt_text,
                media_status=assets[row.asset_id].status
                if row.asset_id in assets
                else "unavailable",
                mime_type=assets[row.asset_id].mime_type if row.asset_id in assets else None,
            )
            for row in rows
        ]

    async def product_gallery(
        self, context: StoreAccessContext, product_id: UUID
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_READ)
        product = await self._product(context, product_id)
        rows = await self.repo.product_gallery(context.store_id, product_id)
        return ProductGalleryResponse(
            product_id=product_id,
            product_version=product.version,
            items=await self._gallery_items(context.store_id, rows),
        )

    async def replace_product_gallery(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        payload: ReplaceProductGalleryRequest,
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        product = await self._product(
            context, product_id, lock=True, expected_version=payload.expected_version
        )
        if product.status == "active" and not payload.items:
            raise CatalogValidationError("Active products require a ready primary image")
        assets = await self.repo.assets_by_ids(
            context.store_id, {item.asset_id for item in payload.items}
        )
        if not await self._ready_assets(assets, len(payload.items)):
            raise CatalogValidationError("Only ready store media can be assigned")
        current = await self.repo.product_gallery(context.store_id, product_id)
        old = [(row.asset_id, row.alt_text, row.is_primary) for row in current]
        new = [
            (item.asset_id, item.alt_text, item.asset_id == payload.primary_asset_id)
            for item in payload.items
        ]
        if old == new:
            return ProductGalleryResponse(
                product_id=product_id,
                product_version=product.version,
                items=await self._gallery_items(context.store_id, current),
            )
        now = _now()
        for row in current:
            row.removed_at = max(now, row.assigned_at)
        await self._flush()
        for position, item in enumerate(payload.items):
            self.session.add(
                ProductMediaAssignment(
                    store_id=context.store_id,
                    product_id=product_id,
                    asset_id=item.asset_id,
                    sort_position=position,
                    is_primary=item.asset_id == payload.primary_asset_id,
                    alt_text=item.alt_text,
                    assigned_at=now,
                )
            )
        product.version += 1
        product.updated_at = now
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="product.media_replaced",
            subject_type="product",
            subject_id=product_id,
        )
        return await self.product_gallery(context, product_id)

    async def variant_gallery(
        self, context: StoreAccessContext, product_id: UUID, variant_id: UUID
    ) -> VariantGalleryResponse:
        context.require(Permission.PRODUCT_READ)
        product = await self._product(context, product_id)
        variant = await self._variant(context, product_id, variant_id)
        rows = await self.repo.variant_gallery(context.store_id, product_id, variant_id)
        return VariantGalleryResponse(
            product_id=product_id,
            variant_id=variant_id,
            product_version=product.version,
            variant_version=variant.version,
            items=await self._gallery_items(context.store_id, rows),
        )

    async def replace_variant_gallery(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        payload: ReplaceVariantGalleryRequest,
    ) -> VariantGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        product = await self._product(
            context, product_id, lock=True, expected_version=payload.expected_product_version
        )
        variant = await self._variant(
            context,
            product_id,
            variant_id,
            lock=True,
            expected_version=payload.expected_variant_version,
        )
        assets = await self.repo.assets_by_ids(
            context.store_id, {item.asset_id for item in payload.items}
        )
        if not await self._ready_assets(assets, len(payload.items)):
            raise CatalogValidationError("Only ready store media can be assigned")
        current = await self.repo.variant_gallery(context.store_id, product_id, variant_id)
        if [(row.asset_id, row.alt_text) for row in current] == [
            (item.asset_id, item.alt_text) for item in payload.items
        ]:
            return VariantGalleryResponse(
                product_id=product_id,
                variant_id=variant_id,
                product_version=product.version,
                variant_version=variant.version,
                items=await self._gallery_items(context.store_id, current),
            )
        now = _now()
        for row in current:
            row.removed_at = max(now, row.assigned_at)
        await self._flush()
        for position, item in enumerate(payload.items):
            self.session.add(
                VariantMediaAssignment(
                    store_id=context.store_id,
                    product_id=product_id,
                    variant_id=variant_id,
                    asset_id=item.asset_id,
                    sort_position=position,
                    alt_text=item.alt_text,
                    assigned_at=now,
                )
            )
        product.version += 1
        product.updated_at = now
        variant.version += 1
        variant.updated_at = now
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="product_variant.media_replaced",
            subject_type="product_variant",
            subject_id=variant_id,
        )
        return await self.variant_gallery(context, product_id, variant_id)

    async def set_primary(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
        asset_id: UUID,
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        gallery = await self.product_gallery(context, product_id)
        if asset_id not in {item.asset_id for item in gallery.items}:
            raise CatalogValidationError("Primary image must be in the gallery")
        return await self.replace_product_gallery(
            context,
            product_id,
            ReplaceProductGalleryRequest(
                expected_version=expected_version,
                primary_asset_id=asset_id,
                items=[
                    GalleryItemInput(asset_id=item.asset_id, alt_text=item.alt_text)
                    for item in gallery.items
                ],
            ),
        )

    async def reorder(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
        asset_ids: list[UUID],
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        gallery = await self.product_gallery(context, product_id)
        by_id = {item.asset_id: item for item in gallery.items}
        if len(asset_ids) != len(gallery.items) or set(asset_ids) != set(by_id):
            raise CatalogValidationError("Order must contain every current image once")
        primary = next(item.asset_id for item in gallery.items if item.is_primary)
        return await self.replace_product_gallery(
            context,
            product_id,
            ReplaceProductGalleryRequest(
                expected_version=expected_version,
                primary_asset_id=primary,
                items=[
                    GalleryItemInput(asset_id=id, alt_text=by_id[id].alt_text) for id in asset_ids
                ],
            ),
        )

    async def update_alt_text(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        assignment_id: UUID,
        expected_version: int,
        alt_text: str,
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        gallery = await self.product_gallery(context, product_id)
        if assignment_id not in {item.assignment_id for item in gallery.items}:
            raise CatalogNotFoundError
        primary = next(item.asset_id for item in gallery.items if item.is_primary)
        return await self.replace_product_gallery(
            context,
            product_id,
            ReplaceProductGalleryRequest(
                expected_version=expected_version,
                primary_asset_id=primary,
                items=[
                    GalleryItemInput(
                        asset_id=item.asset_id,
                        alt_text=alt_text if item.assignment_id == assignment_id else item.alt_text,
                    )
                    for item in gallery.items
                ],
            ),
        )

    async def remove_assignment(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        assignment_id: UUID,
        expected_version: int,
    ) -> ProductGalleryResponse:
        context.require(Permission.PRODUCT_MANAGE)
        gallery = await self.product_gallery(context, product_id)
        removing = next(
            (item for item in gallery.items if item.assignment_id == assignment_id), None
        )
        if removing is None:
            raise CatalogNotFoundError
        remaining = [item for item in gallery.items if item.assignment_id != assignment_id]
        if removing.is_primary and remaining:
            raise CatalogValidationError("Select a new primary image before removal")
        primary = next((item.asset_id for item in remaining if item.is_primary), None)
        return await self.replace_product_gallery(
            context,
            product_id,
            ReplaceProductGalleryRequest(
                expected_version=expected_version,
                primary_asset_id=primary,
                items=[
                    GalleryItemInput(asset_id=item.asset_id, alt_text=item.alt_text)
                    for item in remaining
                ],
            ),
        )
