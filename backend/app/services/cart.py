"""Authoritative anonymous cart orchestration and inventory reservations."""

import asyncio
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hmac import compare_digest
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.cart import (
    Cart,
    CartIdempotencyRecord,
    CartItem,
    InventoryReservation,
)
from app.repositories.cart import (
    AuthoritativeCartVariant,
    CartPromotionScope,
    CartRepository,
    InventoryCandidate,
)
from app.schemas.cart import (
    CartCleanupResult,
    CartDiscountAllocation,
    CartImage,
    CartLineResponse,
    CartPromotionApplication,
    CartResponse,
    CartSelectedOption,
)
from app.security.cart import (
    cart_secret_digest,
    generate_cart_secret,
    secrets_match,
    valid_cart_secret,
)
from app.services.media_storage import LocalMediaStorage, MediaStorage
from app.services.promotion_evaluator import (
    EvaluationLine,
    EvaluationPromotion,
    EvaluationScope,
    evaluate_offers,
)

_QUANTITY_FACTOR = 1_000_000


class CartError(Exception):
    pass


class CartNotFoundError(CartError):
    pass


class CartValidationError(CartError):
    pass


class CartConflictError(CartError):
    def __init__(self, current_version: int) -> None:
        super().__init__("Cart version is stale")
        self.current_version = current_version


class CartIdempotencyConflictError(CartError):
    pass


class CartInventoryUnavailableError(CartError):
    pass


@dataclass(frozen=True, slots=True)
class CartAccess:
    response: CartResponse
    cart_token: str | None = None
    csrf_token: str | None = None


def quantity_to_storage(quantity: Decimal) -> int:
    scaled = quantity * _QUANTITY_FACTOR
    integral = scaled.to_integral_value()
    if scaled != integral or integral <= 0 or integral > 10**18 - 1:
        raise CartValidationError("Quantity is invalid")
    return int(integral)


def storage_to_quantity(quantity: int) -> Decimal:
    return Decimal(quantity) / Decimal(_QUANTITY_FACTOR)


def _scope_target(scope: CartPromotionScope) -> UUID:
    value = scope.variant_id or scope.product_id or scope.category_id or scope.collection_id
    if value is None:
        raise RuntimeError("Promotion scope has no target")
    return value


def _request_hash(operation: str, payload: dict[str, object]) -> str:
    encoded = json.dumps(
        {"operation": operation, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class CartService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        storage: MediaStorage | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.repo = CartRepository(session)
        self.storage = storage or LocalMediaStorage(settings)

    async def get_or_create(
        self, store_id: UUID, cart_token: str | None, csrf_cookie: str | None
    ) -> CartAccess:
        await self.cleanup_expired(store_id=store_id, limit=100)
        cart: Cart | None = None
        if valid_cart_secret(cart_token):
            assert cart_token is not None
            digest = cart_secret_digest(cart_token)
            cart = await self.repo.current_cart(store_id, digest, lock=True)
            if cart is not None and not compare_digest(cart.token_digest, digest):
                cart = None
        now = await self.repo.database_now()
        if cart is not None and cart.status == "active" and cart.expires_at > now:
            rotated_csrf: str | None = None
            if not valid_cart_secret(csrf_cookie) or not secrets_match(
                csrf_cookie or "", cart.csrf_token_digest
            ):
                rotated_csrf = generate_cart_secret()
                cart.csrf_token_digest = cart_secret_digest(rotated_csrf)
            changed = await self._refresh_authority(cart, now, extend_reservations=False)
            if changed:
                self._change_cart(cart, now)
                await self._event(cart, "refreshed", {})
            return CartAccess(await self._render(cart, now), csrf_token=rotated_csrf)
        if cart is not None and cart.status == "active":
            await self._expire_cart(cart, now)
        return await self._create_cart(store_id, now)

    async def add_item(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        variant_id: UUID,
        quantity: Decimal,
        idempotency_key: str,
    ) -> CartResponse:
        stored_quantity = quantity_to_storage(quantity)
        payload: dict[str, object] = {
            "version": version,
            "variant_id": str(variant_id),
            "quantity": stored_quantity,
        }
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "add_item", payload
        )
        if replay is not None:
            return replay
        now = await self.repo.database_now()
        authority = await self._authority(store_id, variant_id)
        self._validate_quantity(authority, stored_quantity)
        if authority.currency_code != cart.currency_code:
            raise CartValidationError("Cart currency is unavailable")
        item = await self.repo.item_for_variant(store_id, cart.id, variant_id, lock=True)
        if item is None:
            if (
                len(await self.repo.active_items(store_id, cart.id))
                >= self.settings.cart_max_active_lines
            ):
                raise CartValidationError("Cart line limit reached")
            item = CartItem(
                store_id=store_id,
                cart_id=cart.id,
                product_id=authority.product.id,
                variant_id=authority.variant.id,
                quantity=stored_quantity,
                unit_price_minor=authority.price_minor,
                currency_code=authority.currency_code,
                added_at=now,
                updated_at=now,
            )
            self.repo.add(item)
            await self.session.flush()
            await self._ensure_reservation_cycle(cart, now)
            await self._reconcile_reservations(cart, item, stored_quantity, now)
            event = "item_added"
        else:
            target = item.quantity + stored_quantity
            self._validate_quantity(authority, target)
            await self._ensure_reservation_cycle(cart, now)
            await self._reconcile_reservations(cart, item, target, now)
            item.quantity = target
            item.unit_price_minor = authority.price_minor
            item.updated_at = now
            event = "item_changed"
        self._change_cart(cart, now)
        await self._event(cart, event, {"item_id": str(item.id)})
        return await self._finish(cart, now, idempotency_key, "add_item", payload)

    async def change_item(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        item_id: UUID,
        quantity: Decimal,
        idempotency_key: str,
    ) -> CartResponse:
        target = quantity_to_storage(quantity)
        payload: dict[str, object] = {
            "version": version,
            "item_id": str(item_id),
            "quantity": target,
        }
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "change_item", payload
        )
        if replay is not None:
            return replay
        item = await self.repo.item(store_id, cart.id, item_id, lock=True)
        if item is None:
            raise CartNotFoundError
        authority = await self._authority(store_id, item.variant_id)
        self._validate_quantity(authority, target)
        now = await self.repo.database_now()
        cycle_renewed = await self._ensure_reservation_cycle(cart, now)
        reservations_changed = await self._reconcile_reservations(cart, item, target, now)
        changed = (
            target != item.quantity
            or item.unit_price_minor != authority.price_minor
            or cycle_renewed
            or reservations_changed
        )
        if changed:
            item.quantity = target
            item.unit_price_minor = authority.price_minor
            item.updated_at = now
            self._change_cart(cart, now)
            await self._event(cart, "item_changed", {"item_id": str(item.id)})
        return await self._finish(cart, now, idempotency_key, "change_item", payload)

    async def remove_item(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        item_id: UUID,
        idempotency_key: str,
    ) -> CartResponse:
        payload: dict[str, object] = {"version": version, "item_id": str(item_id)}
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "remove_item", payload
        )
        if replay is not None:
            return replay
        item = await self.repo.item(store_id, cart.id, item_id, lock=True)
        if item is None:
            raise CartNotFoundError
        now = await self.repo.database_now()
        await self._release_quantity(cart, item, None, "removed", now)
        self._remove_item(item, "removed", now)
        self._change_cart(cart, now)
        await self._event(cart, "item_removed", {"item_id": str(item.id)})
        return await self._finish(cart, now, idempotency_key, "remove_item", payload)

    async def clear(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        idempotency_key: str,
    ) -> CartResponse:
        payload: dict[str, object] = {"version": version}
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "clear", payload
        )
        if replay is not None:
            return replay
        now = await self.repo.database_now()
        items = await self.repo.active_items(store_id, cart.id)
        for item in items:
            await self._release_quantity(cart, item, None, "cleared", now)
            self._remove_item(item, "cleared", now)
        if items:
            self._change_cart(cart, now)
            await self._event(cart, "cleared", {})
        return await self._finish(cart, now, idempotency_key, "clear", payload)

    async def apply_coupon(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        coupon_code: str,
        idempotency_key: str,
    ) -> CartResponse:
        payload: dict[str, object] = {"version": version, "coupon_code": coupon_code}
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "apply_coupon", payload
        )
        if replay is not None:
            return replay
        now = await self.repo.database_now()
        matches = await self.repo.active_promotions(store_id, now, {coupon_code})
        if not any(promotion.coupon_code == coupon_code for promotion in matches):
            raise CartValidationError("Coupon is unavailable")
        if cart.coupon_code != coupon_code:
            cart.coupon_code = coupon_code
            self._change_cart(cart, now)
            await self._event(cart, "coupon_applied", {})
        return await self._finish(cart, now, idempotency_key, "apply_coupon", payload)

    async def remove_coupon(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        idempotency_key: str,
    ) -> CartResponse:
        payload: dict[str, object] = {"version": version}
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "remove_coupon", payload
        )
        if replay is not None:
            return replay
        now = await self.repo.database_now()
        if cart.coupon_code is not None:
            cart.coupon_code = None
            self._change_cart(cart, now)
            await self._event(cart, "coupon_removed", {})
        return await self._finish(cart, now, idempotency_key, "remove_coupon", payload)

    async def refresh(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        idempotency_key: str,
    ) -> CartResponse:
        payload: dict[str, object] = {"version": version}
        cart, replay = await self._begin_mutation(
            store_id, cart_token, csrf_token, version, idempotency_key, "refresh", payload
        )
        if replay is not None:
            return replay
        now = await self.repo.database_now()
        changed = await self._refresh_authority(cart, now, extend_reservations=True)
        if changed:
            self._change_cart(cart, now)
            await self._event(cart, "refreshed", {})
        return await self._finish(cart, now, idempotency_key, "refresh", payload)

    async def abandon(
        self,
        *,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        idempotency_key: str,
    ) -> None:
        payload: dict[str, object] = {"version": version}
        if not valid_cart_secret(cart_token) or not valid_cart_secret(csrf_token):
            raise CartNotFoundError
        token_digest = cart_secret_digest(cart_token)
        cart = await self.repo.current_cart(store_id, token_digest, lock=True)
        if (
            cart is None
            or not compare_digest(cart.token_digest, token_digest)
            or not secrets_match(csrf_token, cart.csrf_token_digest)
        ):
            raise CartNotFoundError
        request_digest = _request_hash("abandon", payload)
        existing = await self.repo.idempotency(store_id, cart.id, idempotency_key)
        if existing is not None:
            if (
                not compare_digest(existing.request_hash, request_digest)
                or existing.operation != "abandon"
            ):
                raise CartIdempotencyConflictError
            return
        if cart.status != "active":
            raise CartNotFoundError
        if cart.version != version:
            raise CartConflictError(cart.version)
        now = await self.repo.database_now()
        for item in await self.repo.active_items(store_id, cart.id):
            await self._release_quantity(cart, item, None, "abandoned", now)
            self._remove_item(item, "abandoned", now)
        cart.status = "abandoned"
        cart.terminal_at = now
        self._change_cart(cart, now)
        await self._event(cart, "abandoned", {})
        self.repo.add(
            CartIdempotencyRecord(
                store_id=cart.store_id,
                cart_id=cart.id,
                idempotency_key=idempotency_key,
                request_hash=request_digest,
                operation="abandon",
                response={},
            )
        )
        await self.session.flush()

    async def cleanup_expired(
        self, *, store_id: UUID | None = None, limit: int = 100
    ) -> CartCleanupResult:
        if not 1 <= limit <= 1000:
            raise ValueError("Cleanup limit is invalid")
        now = await self.repo.database_now()
        candidates = await self.repo.due_reservations(now, limit, store_id)
        expired_count = 0
        for candidate in candidates:
            cart = await self.repo.cart_by_id(candidate.store_id, candidate.cart_id, lock=True)
            if cart is None or not await self.repo.lock_variant(
                candidate.store_id, candidate.variant_id
            ):
                continue
            await self.repo.lock_inventory_levels(candidate.store_id, candidate.variant_id)
            reservation = await self.repo.reservation(
                candidate.store_id, candidate.reservation_id, lock=True
            )
            if (
                reservation is None
                or reservation.status != "active"
                or reservation.expires_at > now
            ):
                continue
            await self.repo.adjust_inventory(
                reservation.store_id, reservation.inventory_level_id, -reservation.quantity
            )
            reservation.status = "expired"
            reservation.released_at = now
            reservation.release_reason = "expired"
            if cart.status == "active":
                self._change_cart(cart, now)
                await self._event(cart, "reservation_expired", {})
            expired_count += 1
        carts = await self.repo.expired_active_carts(now, limit, store_id)
        for cart in carts:
            await self._expire_cart(cart, now)
        return CartCleanupResult(reservations_expired=expired_count, carts_expired=len(carts))

    async def _create_cart(self, store_id: UUID, now: datetime) -> CartAccess:
        currency_code = await self.repo.currency_code(store_id)
        if currency_code is None:
            raise CartValidationError("Storefront is unavailable")
        cart_token = generate_cart_secret()
        csrf_token = generate_cart_secret()
        cart = Cart(
            store_id=store_id,
            token_digest=cart_secret_digest(cart_token),
            csrf_token_digest=cart_secret_digest(csrf_token),
            currency_code=currency_code,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(days=self.settings.cart_token_ttl_days),
            reservation_hold_until=now
            + timedelta(minutes=self.settings.cart_reservation_max_lifetime_minutes),
        )
        self.repo.add(cart)
        await self.session.flush()
        await self._event(cart, "created", {})
        return CartAccess(
            response=await self._render(cart, now),
            cart_token=cart_token,
            csrf_token=csrf_token,
        )

    async def _load_active(self, store_id: UUID, cart_token: str, csrf_token: str) -> Cart:
        if not valid_cart_secret(cart_token) or not valid_cart_secret(csrf_token):
            raise CartNotFoundError
        digest = cart_secret_digest(cart_token)
        cart = await self.repo.current_cart(store_id, digest, lock=True)
        now = await self.repo.database_now()
        if (
            cart is None
            or not compare_digest(cart.token_digest, digest)
            or cart.status != "active"
            or cart.expires_at <= now
            or not secrets_match(csrf_token, cart.csrf_token_digest)
        ):
            raise CartNotFoundError
        return cart

    async def _begin_mutation(
        self,
        store_id: UUID,
        cart_token: str,
        csrf_token: str,
        version: int,
        key: str,
        operation: str,
        payload: dict[str, object],
    ) -> tuple[Cart, CartResponse | None]:
        await self.cleanup_expired(store_id=store_id, limit=100)
        cart = await self._load_active(store_id, cart_token, csrf_token)
        digest = _request_hash(operation, payload)
        existing = await self.repo.idempotency(store_id, cart.id, key)
        if existing is not None:
            if not compare_digest(existing.request_hash, digest) or existing.operation != operation:
                raise CartIdempotencyConflictError
            return cart, CartResponse.model_validate(existing.response)
        if cart.version != version:
            raise CartConflictError(cart.version)
        return cart, None

    async def _finish(
        self,
        cart: Cart,
        now: datetime,
        key: str,
        operation: str,
        payload: dict[str, object],
    ) -> CartResponse:
        await self.session.flush()
        response = await self._render(cart, now)
        self.repo.add(
            CartIdempotencyRecord(
                store_id=cart.store_id,
                cart_id=cart.id,
                idempotency_key=key,
                request_hash=_request_hash(operation, payload),
                operation=operation,
                response=response.model_dump(mode="json"),
            )
        )
        await self.session.flush()
        return response

    async def _authority(self, store_id: UUID, variant_id: UUID) -> AuthoritativeCartVariant:
        authority = await self.repo.authoritative_variant(store_id, variant_id)
        if authority is None:
            raise CartNotFoundError
        media = authority.media
        if (
            media.byte_size is None
            or media.checksum_sha256 is None
            or media.width is None
            or media.height is None
            or not await asyncio.to_thread(
                self.storage.available,
                media.storage_key,
                media.byte_size,
                media.checksum_sha256,
            )
        ):
            raise CartNotFoundError
        return authority

    @staticmethod
    def _validate_quantity(authority: AuthoritativeCartVariant, quantity: int) -> None:
        minimum = int(authority.variant.minimum_quantity * _QUANTITY_FACTOR)
        step = int(authority.variant.quantity_step * _QUANTITY_FACTOR)
        scale_quantum = 10 ** (6 - authority.variant.quantity_scale)
        if quantity < minimum or quantity % scale_quantum or (quantity - minimum) % step:
            raise CartValidationError("Quantity does not match the selling unit")

    async def _reserve(self, cart: Cart, item: CartItem, quantity: int, now: datetime) -> None:
        if quantity <= 0:
            return
        if now >= cart.reservation_hold_until:
            raise CartInventoryUnavailableError
        if not await self.repo.lock_variant(cart.store_id, item.variant_id):
            raise CartInventoryUnavailableError
        await self.repo.lock_inventory_levels(cart.store_id, item.variant_id)
        candidates = await self.repo.inventory_candidates(cart.store_id, item.variant_id)
        if not candidates:
            raise CartInventoryUnavailableError
        active = {
            reservation.inventory_level_id: reservation
            for reservation in await self.repo.active_reservations(
                cart.store_id, cart.id, item.id, lock=True
            )
        }
        remaining = quantity
        expiry = min(
            now + timedelta(minutes=self.settings.cart_reservation_ttl_minutes),
            cart.reservation_hold_until,
        )
        allocations: dict[UUID, tuple[InventoryCandidate, int]] = {}
        for candidate in candidates:
            amount = min(candidate.physical_available, remaining)
            if amount > 0:
                allocations[candidate.level_id] = (candidate, amount)
                remaining -= amount
            if remaining == 0:
                break
        if remaining:
            backorder = next(
                (candidate for candidate in candidates if candidate.allow_backorder), None
            )
            if backorder is None:
                raise CartInventoryUnavailableError
            prior = allocations.get(backorder.level_id, (backorder, 0))[1]
            allocations[backorder.level_id] = (backorder, prior + remaining)
            remaining = 0
        for candidate, amount in allocations.values():
            await self.repo.adjust_inventory(cart.store_id, candidate.level_id, amount)
            previous = active.get(candidate.level_id)
            previous_quantity = 0
            if previous is not None:
                previous_quantity = previous.quantity
                previous.status = "released"
                previous.released_at = now
                previous.release_reason = "reallocated"
                await self.session.flush()
            self.repo.add(
                InventoryReservation(
                    store_id=cart.store_id,
                    cart_id=cart.id,
                    cart_item_id=item.id,
                    product_id=item.product_id,
                    variant_id=item.variant_id,
                    location_id=candidate.location_id,
                    inventory_level_id=candidate.level_id,
                    quantity=previous_quantity + amount,
                    reserved_at=now,
                    expires_at=expiry,
                )
            )
        await self.session.flush()

    async def _release_quantity(
        self, cart: Cart, item: CartItem, quantity: int | None, reason: str, now: datetime
    ) -> int:
        if not await self.repo.lock_variant(cart.store_id, item.variant_id):
            raise RuntimeError("Cart reservation variant is unavailable")
        await self.repo.lock_inventory_levels(cart.store_id, item.variant_id)
        reservations = await self.repo.active_reservations(
            cart.store_id, cart.id, item.id, lock=True
        )
        available = sum(reservation.quantity for reservation in reservations)
        remaining = available if quantity is None else quantity
        released_total = remaining
        for reservation in sorted(
            reservations, key=lambda row: (row.inventory_level_id.int, row.id.int), reverse=True
        ):
            if remaining == 0:
                break
            released = min(reservation.quantity, remaining)
            await self.repo.adjust_inventory(
                cart.store_id, reservation.inventory_level_id, -released
            )
            reservation.status = "expired" if reason == "expired" else "released"
            reservation.released_at = now
            reservation.release_reason = reason
            remainder = reservation.quantity - released
            if remainder:
                await self.session.flush()
                self.repo.add(
                    InventoryReservation(
                        store_id=reservation.store_id,
                        cart_id=reservation.cart_id,
                        cart_item_id=reservation.cart_item_id,
                        product_id=reservation.product_id,
                        variant_id=reservation.variant_id,
                        location_id=reservation.location_id,
                        inventory_level_id=reservation.inventory_level_id,
                        quantity=remainder,
                        reserved_at=now,
                        expires_at=reservation.expires_at,
                    )
                )
            remaining -= released
        if remaining:
            raise RuntimeError("Cart reservation history is inconsistent")
        await self.session.flush()
        return released_total

    async def _reconcile_reservations(
        self, cart: Cart, item: CartItem, target: int, now: datetime
    ) -> bool:
        if not await self.repo.lock_variant(cart.store_id, item.variant_id):
            raise CartInventoryUnavailableError
        await self.repo.lock_inventory_levels(cart.store_id, item.variant_id)
        reservations = await self.repo.active_reservations(
            cart.store_id, cart.id, item.id, lock=True
        )
        reserved = sum(reservation.quantity for reservation in reservations)
        if target > reserved:
            await self._reserve(cart, item, target - reserved, now)
        elif target < reserved:
            await self._release_quantity(cart, item, reserved - target, "decreased", now)
        return target != reserved

    async def _ensure_reservation_cycle(self, cart: Cart, now: datetime) -> bool:
        if now < cart.reservation_hold_until:
            return False
        released_any = False
        for item in await self.repo.active_items(cart.store_id, cart.id):
            released = await self._release_quantity(cart, item, None, "expired", now)
            released_any = released_any or released > 0
        await self.session.flush()
        if await self.repo.active_reservations(cart.store_id, cart.id):
            raise RuntimeError("A reservation cycle cannot overlap active reservations")
        renewed_until = min(
            now + timedelta(minutes=self.settings.cart_reservation_max_lifetime_minutes),
            cart.expires_at,
        )
        if renewed_until <= now:
            raise CartNotFoundError
        cart.reservation_hold_until = renewed_until
        if released_any:
            await self._event(cart, "reservation_expired", {})
        return True

    async def _refresh_authority(
        self, cart: Cart, now: datetime, *, extend_reservations: bool
    ) -> bool:
        changed = await self._ensure_reservation_cycle(cart, now) if extend_reservations else False
        for item in await self.repo.active_items(cart.store_id, cart.id):
            try:
                authority = await self._authority(cart.store_id, item.variant_id)
                self._validate_quantity(authority, item.quantity)
            except (CartNotFoundError, CartValidationError):
                await self._release_quantity(cart, item, None, "removed", now)
                self._remove_item(item, "unavailable", now)
                changed = True
                continue
            if item.unit_price_minor != authority.price_minor:
                item.unit_price_minor = authority.price_minor
                item.updated_at = now
                changed = True
            if extend_reservations:
                changed = (
                    await self._reconcile_reservations(cart, item, item.quantity, now) or changed
                )
                reservations = await self.repo.active_reservations(
                    cart.store_id, cart.id, item.id, lock=True
                )
                target = min(
                    now + timedelta(minutes=self.settings.cart_reservation_ttl_minutes),
                    cart.reservation_hold_until,
                )
                for reservation in reservations:
                    if target > reservation.expires_at:
                        reservation.expires_at = target
                        changed = True
        return changed

    async def _expire_cart(self, cart: Cart, now: datetime) -> None:
        for item in await self.repo.active_items(cart.store_id, cart.id):
            await self._release_quantity(cart, item, None, "expired", now)
            self._remove_item(item, "expired", now)
        cart.status = "expired"
        cart.terminal_at = now
        self._change_cart(cart, now)
        await self._event(cart, "expired", {})

    @staticmethod
    def _remove_item(item: CartItem, reason: str, now: datetime) -> None:
        item.status = "removed"
        item.removed_at = now
        item.removal_reason = reason
        item.updated_at = now

    @staticmethod
    def _change_cart(cart: Cart, now: datetime) -> None:
        cart.version += 1
        cart.updated_at = now

    async def _event(self, cart: Cart, event_type: str, details: dict[str, object]) -> None:
        await self.repo.add_event(
            store_id=cart.store_id,
            cart_id=cart.id,
            event_type=event_type,
            details=details,
        )

    async def _render(self, cart: Cart, now: datetime) -> CartResponse:
        items = await self.repo.active_items(cart.store_id, cart.id)
        authorities: dict[UUID, AuthoritativeCartVariant] = {}
        options: dict[UUID, list[tuple[str, str]]] = {}
        for item in items:
            authorities[item.variant_id] = await self._authority(cart.store_id, item.variant_id)
            options[item.variant_id] = await self.repo.variant_options(
                cart.store_id, item.product_id, item.variant_id
            )
        _evaluation, line_discounts, promotion_apps = await self._evaluate(
            cart, items, authorities, now
        )
        response_lines: list[CartLineResponse] = []
        for item in sorted(items, key=lambda row: row.id.int):
            authority = authorities[item.variant_id]
            subtotal = (item.quantity * authority.price_minor) // _QUANTITY_FACTOR
            discount = min(line_discounts.get(item.variant_id, 0), subtotal)
            reservations = await self.repo.active_reservations(cart.store_id, cart.id, item.id)
            reserved = sum(row.quantity for row in reservations)
            candidates = {
                candidate.level_id: candidate
                for candidate in await self.repo.inventory_candidates(
                    cart.store_id, item.variant_id
                )
            }
            backorder = any(
                candidates.get(row.inventory_level_id) is not None
                and candidates[row.inventory_level_id].allow_backorder
                and candidates[row.inventory_level_id].reserved_quantity
                > max(
                    candidates[row.inventory_level_id].on_hand_quantity
                    - candidates[row.inventory_level_id].safety_stock_quantity,
                    0,
                )
                for row in reservations
            )
            availability = (
                "unavailable"
                if reserved < item.quantity
                else "backorder"
                if backorder
                else "in_stock"
            )
            media = authority.media
            selected = options[item.variant_id]
            variant_name = (
                f"{authority.product.name} — {', '.join(value for _name, value in selected)}"
                if selected
                else authority.product.name
            )
            response_lines.append(
                CartLineResponse(
                    id=item.id,
                    product_slug=authority.product.slug,
                    product_name=authority.product.name,
                    variant_name=variant_name,
                    selected_options=[
                        CartSelectedOption(name=name, value=value) for name, value in selected
                    ],
                    primary_image=CartImage(
                        url=f"/api/v1/storefront/media/{media.id}",
                        alt=authority.media_alt,
                        mime_type=media.mime_type,  # type: ignore[arg-type]
                        width=media.width or 0,
                        height=media.height or 0,
                    ),
                    quantity=storage_to_quantity(item.quantity),
                    unit_price_minor=authority.price_minor,
                    subtotal_minor=subtotal,
                    discounts=(
                        [CartDiscountAllocation(kind="promotion", amount_minor=discount)]
                        if discount
                        else []
                    ),
                    discount_minor=discount,
                    total_minor=subtotal - discount,
                    availability=availability,  # type: ignore[arg-type]
                    reservation_expires_at=min(
                        (row.expires_at for row in reservations), default=None
                    ),
                )
            )
        subtotal = sum(line.subtotal_minor for line in response_lines)
        discount = min(sum(line.discount_minor for line in response_lines), subtotal)
        return CartResponse(
            status="active",
            version=cart.version,
            currency_code=cart.currency_code,
            coupon_code=cart.coupon_code,
            lines=response_lines,
            subtotal_minor=subtotal,
            discount_minor=discount,
            total_minor=subtotal - discount,
            promotions=promotion_apps,
            expires_at=cart.expires_at,
        )

    async def _evaluate(
        self,
        cart: Cart,
        items: list[CartItem],
        authorities: dict[UUID, AuthoritativeCartVariant],
        now: datetime,
    ) -> tuple[bool, dict[UUID, int], list[CartPromotionApplication]]:
        if not items:
            return False, {}, []
        codes = {cart.coupon_code} if cart.coupon_code else set()
        promotions = await self.repo.active_promotions(cart.store_id, now, codes)
        if any(row.currency_code != cart.currency_code for row in promotions):
            raise CartValidationError("Promotion currency is unavailable")
        assignments = await self.repo.current_promotion_scopes(
            cart.store_id, {row.id for row in promotions}
        )
        scopes: dict[UUID, list[EvaluationScope]] = defaultdict(list)
        for assignment in assignments:
            scopes[assignment.promotion_id].append(
                EvaluationScope(
                    scope_role=assignment.scope_role,
                    scope_type=assignment.scope_type,
                    target_id=_scope_target(assignment),
                )
            )
        authoritative_lines = await self.repo.promotion_lines(
            cart.store_id,
            {item.variant_id: item.product_id for item in items},
        )
        evaluation_lines: list[EvaluationLine] = []
        for item in items:
            authority = authorities[item.variant_id]
            preview = authoritative_lines.get(item.variant_id)
            if preview is None:
                continue
            step = int(authority.variant.quantity_step * _QUANTITY_FACTOR)
            units = item.quantity // step
            step_price = max(1, (authority.price_minor * step) // _QUANTITY_FACTOR)
            evaluation_lines.append(
                EvaluationLine(
                    variant_id=item.variant_id,
                    product_id=item.product_id,
                    quantity=units,
                    unit_price_minor=step_price,
                    category_ids=preview.category_ids,
                    collection_ids=preview.collection_ids,
                )
            )
        evaluation_promotions = [
            EvaluationPromotion(
                id=row.id,
                promotion_type=row.promotion_type,
                priority=row.priority,
                stackable=row.stackable,
                eligibility_mode=row.eligibility_mode,
                reward_scope_mode=row.reward_scope_mode,
                percentage_basis_points=row.percentage_basis_points,
                fixed_amount_minor=row.fixed_amount_minor,
                buy_quantity=row.buy_quantity,
                get_quantity=row.get_quantity,
                minimum_qualifying_quantity=row.minimum_qualifying_quantity,
                minimum_subtotal_minor=row.minimum_subtotal_minor,
                maximum_discounted_units=row.maximum_discounted_units,
                maximum_discount_amount_minor=row.maximum_discount_amount_minor,
                scopes=tuple(scopes[row.id]),
            )
            for row in promotions
        ]
        result = evaluate_offers(evaluation_promotions, evaluation_lines)
        apps = [
            CartPromotionApplication(
                kind=application.promotion_type,  # type: ignore[arg-type]
                discount_minor=application.discount_minor,
                discounted_units=application.discounted_units,
            )
            for application in result.applications
        ]
        return bool(result.applications), result.line_discounts, apps
