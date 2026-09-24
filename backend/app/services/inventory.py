"""Store-scoped inventory lifecycle, exact movements, and retry-safe transfers."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory import (
    InventoryLevel,
    InventoryLocation,
    InventoryMovement,
    InventoryOperation,
)
from app.models.product_variant import ProductVariant
from app.repositories.catalog import CatalogRepository
from app.repositories.inventory import InventoryRepository
from app.repositories.variants import VariantRepository
from app.schemas.inventory import (
    MAX_QUANTITY,
    AdjustmentRequest,
    AdjustmentResponse,
    AvailabilityState,
    LevelCreateRequest,
    LevelResponse,
    LevelUpdateRequest,
    LocationCreateRequest,
    LocationUpdateRequest,
    TransferRequest,
    TransferResponse,
    VariantAvailabilityResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService


class InventoryNotFoundError(Exception):
    pass


class InventoryValidationError(Exception):
    pass


class InventoryConflictError(Exception):
    def __init__(self, code: str = "stale_version") -> None:
        super().__init__("Inventory conflicts with current state")
        self.code = code


def _now() -> datetime:
    return datetime.now(UTC)


def _fingerprint(operation: str, subject: str, payload: AdjustmentRequest | TransferRequest) -> str:
    data = payload.model_dump(mode="json", exclude={"idempotency_key"})
    encoded = json.dumps(
        {"operation": operation, "subject": subject, "payload": data},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _level_response(level: InventoryLevel) -> LevelResponse:
    available = max(
        level.on_hand_quantity - level.reserved_quantity - level.safety_stock_quantity, 0
    )
    state: AvailabilityState
    if available > level.low_stock_threshold:
        state = "in_stock"
    elif available > 0:
        state = "low_stock"
    elif level.allow_backorder:
        state = "backorder"
    else:
        state = "out_of_stock"
    return LevelResponse.model_validate(
        {
            "id": level.id,
            "location_id": level.location_id,
            "product_id": level.product_id,
            "variant_id": level.variant_id,
            "on_hand_quantity": level.on_hand_quantity,
            "reserved_quantity": level.reserved_quantity,
            "safety_stock_quantity": level.safety_stock_quantity,
            "low_stock_threshold": level.low_stock_threshold,
            "allow_backorder": level.allow_backorder,
            "version": level.version,
            "created_at": level.created_at,
            "updated_at": level.updated_at,
            "available_quantity": available,
            "availability_state": state,
        }
    )


class InventoryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.catalog = CatalogRepository(session)
        self.variants = VariantRepository(session)
        self.repo = InventoryRepository(session)
        self.audit = AuditService(session)

    async def _flush(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as error:
            raise InventoryConflictError("inventory_conflict") from error

    async def _store(self, context: StoreAccessContext) -> None:
        if not await self.catalog.lock_active_store(context=context):
            raise InventoryNotFoundError

    async def _product_variant(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        *,
        lock: bool,
    ) -> ProductVariant:
        product = await self.catalog.get_product(
            context=context, product_id=product_id, for_update=lock
        )
        if product is None or product.status == "archived":
            raise InventoryNotFoundError
        variant = await self.variants.get_variant(
            context=context, product_id=product_id, variant_id=variant_id, for_update=lock
        )
        if variant is None or variant.status == "archived":
            raise InventoryNotFoundError
        return variant

    async def _active_location(
        self, context: StoreAccessContext, location_id: UUID, *, lock: bool
    ) -> InventoryLocation:
        location = await self.repo.location(context.store_id, location_id, lock=lock)
        if location is None:
            raise InventoryNotFoundError
        if location.status != "active":
            raise InventoryValidationError("Archived locations cannot change stock")
        return location

    @staticmethod
    def _check_quantity(variant: ProductVariant, quantity: int, *, allow_zero: bool = True) -> None:
        if abs(quantity) > MAX_QUANTITY or (not allow_zero and quantity == 0):
            raise InventoryValidationError("Inventory quantity is outside the supported range")
        quantum = 10 ** (6 - variant.quantity_scale)
        step = int(variant.quantity_step * 1_000_000)
        if quantity % quantum or quantity % step:
            raise InventoryValidationError("Inventory quantity must fit the variant scale and step")

    async def create_location(
        self, context: StoreAccessContext, payload: LocationCreateRequest
    ) -> InventoryLocation:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        location = InventoryLocation(
            store_id=context.store_id,
            code=payload.code,
            name=payload.name,
            fulfillment_priority=payload.fulfillment_priority,
        )
        self.session.add(location)
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.location_created",
            subject_type="inventory_location",
            subject_id=location.id,
        )
        return location

    async def list_locations(
        self,
        context: StoreAccessContext,
        *,
        cursor: UUID | None,
        limit: int,
        search: str | None,
        status: str | None,
    ) -> list[InventoryLocation]:
        context.require(Permission.INVENTORY_READ)
        return await self.repo.locations(
            context.store_id, cursor=cursor, limit=limit, search=search, status=status
        )

    async def location(self, context: StoreAccessContext, location_id: UUID) -> InventoryLocation:
        context.require(Permission.INVENTORY_READ)
        location = await self.repo.location(context.store_id, location_id)
        if location is None:
            raise InventoryNotFoundError
        return location

    async def update_location(
        self, context: StoreAccessContext, location_id: UUID, payload: LocationUpdateRequest
    ) -> InventoryLocation:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        location = await self._active_location(context, location_id, lock=True)
        if location.version != payload.expected_version:
            raise InventoryConflictError
        changes = payload.model_dump(exclude={"expected_version"}, exclude_unset=True)
        if all(getattr(location, field) == value for field, value in changes.items()):
            return location
        for field, value in changes.items():
            setattr(location, field, value)
        location.version += 1
        location.updated_at = _now()
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.location_updated",
            subject_type="inventory_location",
            subject_id=location.id,
        )
        return location

    async def archive_location(
        self, context: StoreAccessContext, location_id: UUID, expected_version: int
    ) -> InventoryLocation:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        location = await self.repo.location(context.store_id, location_id, lock=True)
        if location is None:
            raise InventoryNotFoundError
        if location.version != expected_version:
            raise InventoryConflictError
        if location.status == "archived":
            return location
        if await self.repo.location_has_stock(context.store_id, location_id):
            raise InventoryValidationError("Location must have zero on-hand and reserved stock")
        location.status = "archived"
        now = _now()
        location.archived_at = now
        location.updated_at = now
        location.version += 1
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.location_archived",
            subject_type="inventory_location",
            subject_id=location.id,
        )
        return location

    async def initialize_level(
        self, context: StoreAccessContext, payload: LevelCreateRequest
    ) -> LevelResponse:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        variant = await self._product_variant(
            context, payload.product_id, payload.variant_id, lock=True
        )
        await self._active_location(context, payload.location_id, lock=True)
        for quantity in (payload.safety_stock_quantity, payload.low_stock_threshold):
            self._check_quantity(variant, quantity)
        existing = await self.repo.level_at(
            context.store_id, payload.location_id, payload.variant_id
        )
        if existing is not None:
            if (
                existing.product_id == payload.product_id
                and existing.safety_stock_quantity == payload.safety_stock_quantity
                and existing.low_stock_threshold == payload.low_stock_threshold
                and existing.allow_backorder == payload.allow_backorder
            ):
                return _level_response(existing)
            raise InventoryConflictError("level_exists")
        level = InventoryLevel(
            store_id=context.store_id,
            location_id=payload.location_id,
            product_id=payload.product_id,
            variant_id=payload.variant_id,
            safety_stock_quantity=payload.safety_stock_quantity,
            low_stock_threshold=payload.low_stock_threshold,
            allow_backorder=payload.allow_backorder,
        )
        self.session.add(level)
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.level_initialized",
            subject_type="inventory_level",
            subject_id=level.id,
        )
        return _level_response(level)

    async def _locked_level(
        self, context: StoreAccessContext, level_id: UUID
    ) -> tuple[InventoryLevel, ProductVariant]:
        initial = await self.repo.level(context.store_id, level_id)
        if initial is None:
            raise InventoryNotFoundError
        variant = await self._product_variant(
            context, initial.product_id, initial.variant_id, lock=True
        )
        await self._active_location(context, initial.location_id, lock=True)
        level = await self.repo.level(context.store_id, level_id, lock=True)
        if level is None:
            raise InventoryNotFoundError
        return level, variant

    async def level(self, context: StoreAccessContext, level_id: UUID) -> LevelResponse:
        context.require(Permission.INVENTORY_READ)
        level = await self.repo.level(context.store_id, level_id)
        if level is None:
            raise InventoryNotFoundError
        return _level_response(level)

    async def list_levels(
        self,
        context: StoreAccessContext,
        *,
        cursor: UUID | None,
        limit: int,
        product_id: UUID | None,
        variant_id: UUID | None,
        location_id: UUID | None,
        availability_state: str | None,
        low_stock: bool | None,
    ) -> list[LevelResponse]:
        context.require(Permission.INVENTORY_READ)
        levels = await self.repo.levels(
            context.store_id,
            cursor=cursor,
            limit=limit,
            product_id=product_id,
            variant_id=variant_id,
            location_id=location_id,
            availability_state=availability_state,
            low_stock=low_stock,
        )
        return [_level_response(level) for level in levels]

    async def update_level(
        self, context: StoreAccessContext, level_id: UUID, payload: LevelUpdateRequest
    ) -> LevelResponse:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        level, variant = await self._locked_level(context, level_id)
        if level.version != payload.expected_version:
            raise InventoryConflictError
        changes = payload.model_dump(exclude={"expected_version"}, exclude_unset=True)
        for field in ("safety_stock_quantity", "low_stock_threshold"):
            if field in changes:
                self._check_quantity(variant, changes[field])
        if changes.get("allow_backorder") is False and level.on_hand_quantity < 0:
            raise InventoryValidationError("Negative stock requires backordering")
        if all(getattr(level, field) == value for field, value in changes.items()):
            return _level_response(level)
        for field, value in changes.items():
            setattr(level, field, value)
        level.version += 1
        level.updated_at = _now()
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.level_updated",
            subject_type="inventory_level",
            subject_id=level.id,
        )
        return _level_response(level)

    async def variant_availability(
        self, context: StoreAccessContext, product_id: UUID, variant_id: UUID
    ) -> VariantAvailabilityResponse:
        context.require(Permission.INVENTORY_READ)
        await self._product_variant(context, product_id, variant_id, lock=False)
        levels = await self.repo.variant_levels(context.store_id, product_id, variant_id)
        available = sum(
            max(level.on_hand_quantity - level.reserved_quantity - level.safety_stock_quantity, 0)
            for level in levels
        )
        threshold = sum(level.low_stock_threshold for level in levels)
        state: AvailabilityState
        if available > threshold:
            state = "in_stock"
        elif available > 0:
            state = "low_stock"
        elif any(level.allow_backorder for level in levels):
            state = "backorder"
        else:
            state = "out_of_stock"
        return VariantAvailabilityResponse(
            product_id=product_id,
            variant_id=variant_id,
            available_quantity=available,
            availability_state=state,
            active_location_count=len(levels),
        )

    async def _retry_result[T](
        self,
        context: StoreAccessContext,
        key: str,
        request_hash: str,
        operation_type: str,
        response_type: type[T],
    ) -> T | None:
        existing = await self.repo.operation(context.store_id, key)
        if existing is None:
            return None
        if existing.request_hash != request_hash or existing.operation_type != operation_type:
            raise InventoryConflictError("idempotency_conflict")
        return response_type.model_validate(existing.result)  # type: ignore[attr-defined]

    async def adjust(
        self, context: StoreAccessContext, level_id: UUID, payload: AdjustmentRequest
    ) -> AdjustmentResponse:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        request_hash = _fingerprint("adjustment", str(level_id), payload)
        retry = await self._retry_result(
            context, payload.idempotency_key, request_hash, "adjustment", AdjustmentResponse
        )
        if retry is not None:
            return retry
        level, variant = await self._locked_level(context, level_id)
        if level.version != payload.expected_version:
            raise InventoryConflictError
        self._check_quantity(variant, payload.quantity_delta)
        if payload.reason_code == "opening_stock":
            if await self.repo.has_opening_stock(context.store_id, level.id):
                raise InventoryValidationError("Opening stock has already been recorded")
            if level.on_hand_quantity != 0 or payload.quantity_delta <= 0:
                raise InventoryValidationError(
                    "Opening stock requires an empty level and positive quantity"
                )
        updated = level.on_hand_quantity + payload.quantity_delta
        if abs(updated) > MAX_QUANTITY:
            raise InventoryValidationError("Inventory quantity is outside the supported range")
        if updated < level.reserved_quantity and not level.allow_backorder:
            raise InventoryValidationError("Insufficient stock")
        if payload.quantity_delta == 0:
            result = AdjustmentResponse(level=_level_response(level), movement_id=None)
        else:
            level.on_hand_quantity = updated
            level.version += 1
            level.updated_at = _now()
            movement = InventoryMovement(
                store_id=context.store_id,
                location_id=level.location_id,
                product_id=level.product_id,
                variant_id=level.variant_id,
                inventory_level_id=level.id,
                movement_type="adjustment",
                quantity_delta=payload.quantity_delta,
                resulting_on_hand_quantity=updated,
                resulting_level_version=level.version,
                reason_code=payload.reason_code,
                external_reference=payload.external_reference,
                actor_user_id=context.principal_user_id,
            )
            self.session.add(movement)
            await self._flush()
            self.audit.record_store_event(
                context=context,
                action="inventory.stock_adjusted",
                subject_type="inventory_level",
                subject_id=level.id,
            )
            result = AdjustmentResponse(level=_level_response(level), movement_id=movement.id)
        self.session.add(
            InventoryOperation(
                store_id=context.store_id,
                idempotency_key=payload.idempotency_key,
                request_hash=request_hash,
                operation_type="adjustment",
                result=result.model_dump(mode="json"),
            )
        )
        await self._flush()
        return result

    async def transfer(
        self, context: StoreAccessContext, payload: TransferRequest
    ) -> TransferResponse:
        context.require(Permission.INVENTORY_MANAGE)
        await self._store(context)
        request_hash = _fingerprint("transfer", "locations", payload)
        retry = await self._retry_result(
            context, payload.idempotency_key, request_hash, "transfer", TransferResponse
        )
        if retry is not None:
            return retry
        source = await self.repo.level(context.store_id, payload.source_level_id)
        destination = await self.repo.level(context.store_id, payload.destination_level_id)
        if source is None or destination is None:
            raise InventoryNotFoundError
        if source.location_id == destination.location_id:
            raise InventoryValidationError("Transfer locations must differ")
        if (source.product_id, source.variant_id) != (
            destination.product_id,
            destination.variant_id,
        ):
            raise InventoryValidationError("Transfer levels must belong to the same variant")
        variant = await self._product_variant(
            context, source.product_id, source.variant_id, lock=True
        )
        for location_id in sorted((source.location_id, destination.location_id)):
            await self._active_location(context, location_id, lock=True)
        locked: dict[UUID, InventoryLevel] = {}
        for level in sorted((source, destination), key=lambda item: item.location_id):
            row = await self.repo.level(context.store_id, level.id, lock=True)
            if row is None:
                raise InventoryNotFoundError
            locked[row.id] = row
        source = locked[payload.source_level_id]
        destination = locked[payload.destination_level_id]
        if (
            source.version != payload.expected_source_version
            or destination.version != payload.expected_destination_version
        ):
            raise InventoryConflictError
        self._check_quantity(variant, payload.quantity, allow_zero=False)
        if source.on_hand_quantity - source.reserved_quantity < payload.quantity:
            raise InventoryValidationError("Insufficient stock")
        if abs(destination.on_hand_quantity + payload.quantity) > MAX_QUANTITY:
            raise InventoryValidationError("Inventory quantity is outside the supported range")
        source.on_hand_quantity -= payload.quantity
        destination.on_hand_quantity += payload.quantity
        now = _now()
        source.version += 1
        destination.version += 1
        source.updated_at = destination.updated_at = now
        out_movement = InventoryMovement(
            store_id=context.store_id,
            location_id=source.location_id,
            product_id=source.product_id,
            variant_id=source.variant_id,
            inventory_level_id=source.id,
            movement_type="transfer_out",
            quantity_delta=-payload.quantity,
            resulting_on_hand_quantity=source.on_hand_quantity,
            resulting_level_version=source.version,
            reason_code="transfer_out",
            external_reference=payload.external_reference,
            actor_user_id=context.principal_user_id,
        )
        in_movement = InventoryMovement(
            store_id=context.store_id,
            location_id=destination.location_id,
            product_id=destination.product_id,
            variant_id=destination.variant_id,
            inventory_level_id=destination.id,
            movement_type="transfer_in",
            quantity_delta=payload.quantity,
            resulting_on_hand_quantity=destination.on_hand_quantity,
            resulting_level_version=destination.version,
            reason_code="transfer_in",
            external_reference=payload.external_reference,
            actor_user_id=context.principal_user_id,
        )
        self.session.add_all((out_movement, in_movement))
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="inventory.stock_transferred",
            subject_type="inventory_level",
            subject_id=source.id,
        )
        result = TransferResponse(
            source=_level_response(source),
            destination=_level_response(destination),
            transfer_out_movement_id=out_movement.id,
            transfer_in_movement_id=in_movement.id,
        )
        self.session.add(
            InventoryOperation(
                store_id=context.store_id,
                idempotency_key=payload.idempotency_key,
                request_hash=request_hash,
                operation_type="transfer",
                result=result.model_dump(mode="json"),
            )
        )
        await self._flush()
        return result

    async def movements(
        self,
        context: StoreAccessContext,
        *,
        cursor: UUID | None,
        limit: int,
        level_id: UUID | None,
        product_id: UUID | None,
        variant_id: UUID | None,
        location_id: UUID | None,
    ) -> list[InventoryMovement]:
        context.require(Permission.INVENTORY_READ)
        return await self.repo.movements(
            context.store_id,
            cursor=cursor,
            limit=limit,
            level_id=level_id,
            product_id=product_id,
            variant_id=variant_id,
            location_id=location_id,
        )
