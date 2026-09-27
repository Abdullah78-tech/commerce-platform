"""Promotion administration, lifecycle enforcement, and authoritative previews."""

from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.promotion import Promotion, PromotionScopeAssignment
from app.repositories.promotions import PromotionRepository
from app.schemas.promotions import (
    CouponConfigurationRequest,
    PreviewLineResponse,
    PromotionApplicationResponse,
    PromotionCreateRequest,
    PromotionDetailResponse,
    PromotionPreviewRequest,
    PromotionPreviewResponse,
    PromotionResponse,
    PromotionScopeInput,
    PromotionScopeResponse,
    PromotionUpdateRequest,
    ScopeReplacementRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.promotion_evaluator import (
    EvaluationLine,
    EvaluationPromotion,
    EvaluationScope,
    evaluate_offers,
)


class PromotionNotFoundError(Exception):
    pass


class PromotionValidationError(Exception):
    pass


class PromotionConflictError(Exception):
    def __init__(self, code: str = "stale_version") -> None:
        super().__init__("Promotion conflicts with current state")
        self.code = code


def _now() -> datetime:
    return datetime.now(UTC)


def _target_id(scope: PromotionScopeAssignment) -> UUID:
    target = scope.variant_id or scope.product_id or scope.category_id or scope.collection_id
    if target is None:
        raise RuntimeError("Promotion scope has no target")
    return target


def _scope_response(scope: PromotionScopeAssignment) -> PromotionScopeResponse:
    return PromotionScopeResponse(
        id=scope.id,
        scope_role=scope.scope_role,  # type: ignore[arg-type]
        scope_type=scope.scope_type,  # type: ignore[arg-type]
        target_id=_target_id(scope),
        assigned_at=scope.assigned_at,
    )


class PromotionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = PromotionRepository(session)
        self.audit = AuditService(session)

    async def _flush(self, conflict_code: str = "promotion_conflict") -> None:
        try:
            await self.session.flush()
        except IntegrityError as error:
            raise PromotionConflictError(conflict_code) from error

    async def _locked(self, context: StoreAccessContext, promotion_id: UUID) -> Promotion:
        promotion = await self.repo.promotion(context.store_id, promotion_id, lock=True)
        if promotion is None:
            raise PromotionNotFoundError
        return promotion

    async def _currency(self, context: StoreAccessContext) -> str:
        settings = await self.repo.currency_settings(context.store_id)
        if settings is None:
            raise PromotionValidationError("Store currency must be configured first")
        return settings.default_currency_code

    async def create(
        self, context: StoreAccessContext, payload: PromotionCreateRequest
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        currency = await self._currency(context)
        if payload.currency_code != currency:
            raise PromotionValidationError("Promotion currency must match the store currency")
        promotion = Promotion(
            store_id=context.store_id,
            created_by_user_id=context.principal_user_id,
            **payload.model_dump(),
        )
        self.repo.add(promotion)
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.created",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def list(
        self,
        context: StoreAccessContext,
        *,
        cursor: UUID | None,
        limit: int,
        search: str | None,
        status: str | None,
        promotion_type: str | None,
    ) -> list[Promotion]:
        context.require(Permission.PROMOTIONS_READ)
        return await self.repo.promotions(
            context.store_id,
            cursor=cursor,
            limit=limit,
            search=search,
            status=status,
            promotion_type=promotion_type,
        )

    async def detail(
        self, context: StoreAccessContext, promotion_id: UUID
    ) -> PromotionDetailResponse:
        context.require(Permission.PROMOTIONS_READ)
        promotion = await self.repo.promotion(context.store_id, promotion_id)
        if promotion is None:
            raise PromotionNotFoundError
        scopes = await self.repo.current_scopes(context.store_id, {promotion_id})
        return PromotionDetailResponse(
            **PromotionResponse.model_validate(promotion).model_dump(),
            scopes=[_scope_response(scope) for scope in scopes],
        )

    async def update(
        self,
        context: StoreAccessContext,
        promotion_id: UUID,
        payload: PromotionUpdateRequest,
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != payload.expected_version:
            raise PromotionConflictError()
        if promotion.status == "archived":
            raise PromotionValidationError("Archived promotions are immutable")
        changes = payload.model_dump(exclude={"expected_version"}, exclude_unset=True)
        starts_at = changes.get("starts_at", promotion.starts_at)
        ends_at = changes.get("ends_at", promotion.ends_at)
        if ends_at is not None and ends_at <= starts_at:
            raise PromotionValidationError("Promotion end must be after its start")
        if all(getattr(promotion, field) == value for field, value in changes.items()):
            return promotion
        for field, value in changes.items():
            setattr(promotion, field, value)
        promotion.version += 1
        promotion.updated_at = _now()
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.updated",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def _validate_activation(self, context: StoreAccessContext, promotion: Promotion) -> None:
        now = _now()
        if promotion.ends_at is not None and promotion.ends_at <= now:
            raise PromotionValidationError("An expired promotion cannot be activated")
        scopes = await self.repo.current_scopes(context.store_id, {promotion.id})
        qualifying = [scope for scope in scopes if scope.scope_role == "qualifying"]
        rewards = [scope for scope in scopes if scope.scope_role == "reward"]
        if promotion.eligibility_mode == "scoped" and not qualifying:
            raise PromotionValidationError("Scoped promotion requires qualifying scopes")
        if promotion.reward_scope_mode == "explicit" and not rewards:
            raise PromotionValidationError("Explicit reward scope is empty")
        if promotion.promotion_type == "buy_x_get_y":
            assert promotion.buy_quantity is not None and promotion.get_quantity is not None
            if promotion.minimum_qualifying_quantity < promotion.buy_quantity:
                raise PromotionValidationError("Minimum quantity cannot be below buy quantity")

    async def activate(
        self, context: StoreAccessContext, promotion_id: UUID, expected_version: int
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != expected_version:
            raise PromotionConflictError()
        if promotion.status == "archived":
            raise PromotionValidationError("Archived promotions cannot reactivate")
        if promotion.status == "active":
            return promotion
        if promotion.status not in {"draft", "suspended"}:
            raise PromotionValidationError("Promotion cannot be activated from its current state")
        await self._validate_activation(context, promotion)
        promotion.status = "active"
        promotion.version += 1
        promotion.updated_at = _now()
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.activated",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def suspend(
        self, context: StoreAccessContext, promotion_id: UUID, expected_version: int
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != expected_version:
            raise PromotionConflictError()
        if promotion.status == "suspended":
            return promotion
        if promotion.status != "active":
            raise PromotionValidationError("Only active promotions can be suspended")
        promotion.status = "suspended"
        promotion.version += 1
        promotion.updated_at = _now()
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.suspended",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def archive(
        self, context: StoreAccessContext, promotion_id: UUID, expected_version: int
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != expected_version:
            raise PromotionConflictError()
        if promotion.status == "archived":
            return promotion
        now = _now()
        promotion.status = "archived"
        promotion.archived_at = now
        promotion.updated_at = now
        promotion.version += 1
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.archived",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def configure_coupon(
        self,
        context: StoreAccessContext,
        promotion_id: UUID,
        payload: CouponConfigurationRequest,
    ) -> Promotion:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != payload.expected_version:
            raise PromotionConflictError()
        if promotion.status == "archived":
            raise PromotionValidationError("Archived promotions are immutable")
        if promotion.coupon_code == payload.coupon_code:
            return promotion
        promotion.coupon_code = payload.coupon_code
        promotion.version += 1
        promotion.updated_at = _now()
        await self._flush("coupon_code_conflict")
        self.audit.record_store_event(
            context=context,
            action="promotion.coupon_configured",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return promotion

    async def _resolve_scope(
        self, context: StoreAccessContext, scope: PromotionScopeInput
    ) -> dict[str, UUID | str | None]:
        values: dict[str, UUID | str | None] = {
            "scope_type": scope.scope_type,
            "product_id": None,
            "variant_id": None,
            "category_id": None,
            "collection_id": None,
        }
        if scope.scope_type == "product":
            valid_ids = await self.repo.product_ids(context.store_id, {scope.target_id})
            if scope.target_id not in valid_ids:
                raise PromotionValidationError("Product scope is unavailable")
            values["product_id"] = scope.target_id
        elif scope.scope_type == "variant":
            products = await self.repo.variant_products(context.store_id, {scope.target_id})
            product_id = products.get(scope.target_id)
            if product_id is None:
                raise PromotionValidationError("Variant scope is unavailable")
            values["variant_id"] = scope.target_id
            values["product_id"] = product_id
        elif scope.scope_type == "category":
            valid_ids = await self.repo.category_ids(context.store_id, {scope.target_id})
            if scope.target_id not in valid_ids:
                raise PromotionValidationError("Category scope is unavailable")
            values["category_id"] = scope.target_id
        else:
            if scope.target_id not in await self.repo.collection_ids(
                context.store_id, {scope.target_id}
            ):
                raise PromotionValidationError("Collection scope is unavailable")
            values["collection_id"] = scope.target_id
        return values

    async def replace_scopes(
        self,
        context: StoreAccessContext,
        promotion_id: UUID,
        payload: ScopeReplacementRequest,
    ) -> PromotionDetailResponse:
        context.require(Permission.PROMOTIONS_MANAGE)
        promotion = await self._locked(context, promotion_id)
        if promotion.version != payload.expected_version:
            raise PromotionConflictError()
        if promotion.status == "archived":
            raise PromotionValidationError("Archived promotions are immutable")
        if promotion.promotion_type != "buy_x_get_y" and payload.reward_scope_mode != "qualifying":
            raise PromotionValidationError("Only Buy X Get Y supports an explicit reward scope")
        requested: list[tuple[str, PromotionScopeInput, dict[str, UUID | str | None]]] = []
        for role, scopes in (
            ("qualifying", payload.qualifying_scopes),
            ("reward", payload.reward_scopes),
        ):
            for scope in scopes:
                requested.append((role, scope, await self._resolve_scope(context, scope)))
        current = await self.repo.current_scopes(context.store_id, {promotion_id})
        current_keys = {(row.scope_role, row.scope_type, _target_id(row)) for row in current}
        requested_keys = {(role, scope.scope_type, scope.target_id) for role, scope, _ in requested}
        if (
            current_keys == requested_keys
            and promotion.eligibility_mode == payload.eligibility_mode
            and promotion.reward_scope_mode == payload.reward_scope_mode
        ):
            return await self.detail(context, promotion_id)
        now = _now()
        for scope in current:
            scope.removed_at = now
            scope.removed_by_user_id = context.principal_user_id
        if current:
            await self._flush()
        for role, _scope, values in requested:
            self.repo.add(
                PromotionScopeAssignment(
                    store_id=context.store_id,
                    promotion_id=promotion.id,
                    scope_role=role,
                    assigned_by_user_id=context.principal_user_id,
                    assigned_at=now,
                    **values,
                )
            )
        promotion.eligibility_mode = payload.eligibility_mode
        promotion.reward_scope_mode = payload.reward_scope_mode
        promotion.version += 1
        promotion.updated_at = now
        await self._flush()
        self.audit.record_store_event(
            context=context,
            action="promotion.scopes_replaced",
            subject_type="promotion",
            subject_id=promotion.id,
        )
        return await self.detail(context, promotion_id)

    async def preview(
        self, context: StoreAccessContext, payload: PromotionPreviewRequest
    ) -> PromotionPreviewResponse:
        context.require(Permission.PROMOTIONS_READ)
        quantities = {line.variant_id: line.quantity for line in payload.lines}
        try:
            currency, authoritative = await self.repo.authoritative_lines(
                context.store_id, set(quantities)
            )
        except LookupError as error:
            raise PromotionValidationError(str(error)) from error
        if set(authoritative) != set(quantities):
            raise PromotionValidationError("One or more preview variants are unavailable")
        promotions = await self.repo.active_promotions(
            context.store_id,
            evaluated_at=payload.evaluated_at,
            coupon_codes=set(payload.coupon_codes),
        )
        if any(promotion.currency_code != currency for promotion in promotions):
            raise PromotionValidationError("Promotion currency does not match the store currency")
        assignments = await self.repo.current_scopes(
            context.store_id, {promotion.id for promotion in promotions}
        )
        scopes: dict[UUID, list[EvaluationScope]] = defaultdict(list)
        for assignment in assignments:
            scopes[assignment.promotion_id].append(
                EvaluationScope(
                    scope_role=assignment.scope_role,
                    scope_type=assignment.scope_type,
                    target_id=_target_id(assignment),
                )
            )
        evaluation_promotions = [
            EvaluationPromotion(
                id=promotion.id,
                promotion_type=promotion.promotion_type,
                priority=promotion.priority,
                stackable=promotion.stackable,
                eligibility_mode=promotion.eligibility_mode,
                reward_scope_mode=promotion.reward_scope_mode,
                percentage_basis_points=promotion.percentage_basis_points,
                fixed_amount_minor=promotion.fixed_amount_minor,
                buy_quantity=promotion.buy_quantity,
                get_quantity=promotion.get_quantity,
                minimum_qualifying_quantity=promotion.minimum_qualifying_quantity,
                minimum_subtotal_minor=promotion.minimum_subtotal_minor,
                maximum_discounted_units=promotion.maximum_discounted_units,
                maximum_discount_amount_minor=promotion.maximum_discount_amount_minor,
                scopes=tuple(scopes[promotion.id]),
            )
            for promotion in promotions
        ]
        evaluation_lines = [
            EvaluationLine(
                variant_id=line.variant_id,
                product_id=authoritative[line.variant_id].product_id,
                quantity=line.quantity,
                unit_price_minor=authoritative[line.variant_id].unit_price_minor,
                category_ids=authoritative[line.variant_id].category_ids,
                collection_ids=authoritative[line.variant_id].collection_ids,
            )
            for line in payload.lines
        ]
        result = evaluate_offers(evaluation_promotions, evaluation_lines)
        response_lines = []
        for line in sorted(evaluation_lines, key=lambda item: item.variant_id.int):
            subtotal = line.quantity * line.unit_price_minor
            discount = min(result.line_discounts[line.variant_id], subtotal)
            response_lines.append(
                PreviewLineResponse(
                    variant_id=line.variant_id,
                    product_id=line.product_id,
                    quantity=line.quantity,
                    unit_price_minor=line.unit_price_minor,
                    subtotal_minor=subtotal,
                    discount_minor=discount,
                    total_minor=subtotal - discount,
                )
            )
        subtotal = sum(line.subtotal_minor for line in response_lines)
        discount = min(sum(line.discount_minor for line in response_lines), subtotal)
        return PromotionPreviewResponse(
            currency_code=currency,
            evaluated_at=payload.evaluated_at,
            subtotal_minor=subtotal,
            discount_minor=discount,
            total_minor=subtotal - discount,
            lines=response_lines,
            applications=[
                PromotionApplicationResponse(
                    promotion_id=application.promotion_id,
                    promotion_type=application.promotion_type,  # type: ignore[arg-type]
                    discount_minor=application.discount_minor,
                    discounted_units=application.discounted_units,
                )
                for application in result.applications
            ],
        )
