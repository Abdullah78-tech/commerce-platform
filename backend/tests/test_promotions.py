"""Promotion contracts, permissions, metadata, and deterministic evaluator tests."""

import runpy
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.api.v1.routes.promotions import _call
from app.main import create_application
from app.models.promotion import Promotion, PromotionScopeAssignment
from app.schemas.promotions import (
    CouponConfigurationRequest,
    PromotionCreateRequest,
    PromotionPreviewRequest,
    ScopeReplacementRequest,
)
from app.security.permissions import Permission, StoreRole, permissions_for_role
from app.services.promotion_evaluator import (
    EvaluationLine,
    EvaluationPromotion,
    EvaluationScope,
    evaluate_offers,
)
from app.services.promotions import PromotionConflictError

PROMOTION_ID = UUID("00000000-0000-0000-0000-000000000010")


def _without_trailing_whitespace(value: str) -> str:
    return "\n".join(line.rstrip() for line in value.splitlines())


def _promotion(**changes: object) -> EvaluationPromotion:
    values: dict[str, object] = {
        "id": PROMOTION_ID,
        "promotion_type": "percentage",
        "priority": 100,
        "stackable": False,
        "eligibility_mode": "store_wide",
        "reward_scope_mode": "qualifying",
        "percentage_basis_points": 1000,
        "fixed_amount_minor": None,
        "buy_quantity": None,
        "get_quantity": None,
        "minimum_qualifying_quantity": 1,
        "minimum_subtotal_minor": 0,
        "maximum_discounted_units": None,
        "maximum_discount_amount_minor": None,
        "scopes": (),
    }
    values.update(changes)
    return EvaluationPromotion(**values)  # type: ignore[arg-type]


def _line(
    number: int,
    price: int,
    quantity: int = 1,
    *,
    product_number: int | None = None,
    category_numbers: tuple[int, ...] = (),
) -> EvaluationLine:
    return EvaluationLine(
        variant_id=UUID(int=number),
        product_id=UUID(int=product_number or number + 100),
        quantity=quantity,
        unit_price_minor=price,
        category_ids=frozenset(UUID(int=value) for value in category_numbers),
        collection_ids=frozenset(),
    )


def _explicit_buy_get(
    qualifying: tuple[EvaluationScope, ...],
    rewards: tuple[EvaluationScope, ...],
    **changes: object,
) -> EvaluationPromotion:
    return _promotion(
        promotion_type="buy_x_get_y",
        percentage_basis_points=None,
        buy_quantity=2,
        get_quantity=1,
        minimum_qualifying_quantity=2,
        eligibility_mode="scoped",
        reward_scope_mode="explicit",
        scopes=qualifying + rewards,
        **changes,
    )


def test_migration_0014_matches_promotion_metadata() -> None:
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0014_promotions_and_offer_evaluation.py"
        )
    )
    dialect = postgresql.dialect()
    statements = []
    for model in (Promotion, PromotionScopeAssignment):
        table = model.__table__
        assert isinstance(table, Table)
        statements.append(
            _without_trailing_whitespace(str(CreateTable(table).compile(dialect=dialect)).strip())
            + ";"
        )
        statements.extend(
            _without_trailing_whitespace(str(CreateIndex(index).compile(dialect=dialect)).strip())
            + ";"
            for index in sorted(table.indexes, key=lambda item: str(item.name))
        )
    assert migration["DDL"] == tuple(statements)


def test_promotion_requests_are_strict_and_normalize_coupon_codes() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValidationError):
        PromotionCreateRequest.model_validate(
            {
                "name": "Bad",
                "promotion_type": "percentage",
                "currency_code": "USD",
                "percentage_basis_points": 0,
                "starts_at": now,
                "store_id": str(uuid4()),
            }
        )
    with pytest.raises(ValidationError):
        PromotionCreateRequest(
            name="Bad schedule",
            promotion_type="fixed_amount",
            currency_code="USD",
            fixed_amount_minor=100,
            starts_at=now,
            ends_at=now,
        )
    coupon = CouponConfigurationRequest(expected_version=1, coupon_code="  save-10 ")
    assert coupon.coupon_code == "SAVE-10"
    with pytest.raises(ValidationError):
        CouponConfigurationRequest(expected_version=1, coupon_code=" x ")
    with pytest.raises(ValidationError):
        PromotionPreviewRequest.model_validate(
            {
                "evaluated_at": now.isoformat(),
                "lines": [{"variant_id": str(uuid4()), "quantity": 1, "price": 1}],
            }
        )
    with pytest.raises(ValidationError):
        ScopeReplacementRequest(
            expected_version=1,
            eligibility_mode="scoped",
            qualifying_scopes=[],
        )


def test_promotion_permission_matrix_is_explicit() -> None:
    for role in StoreRole:
        permissions = permissions_for_role(role)
        assert Permission.PROMOTIONS_READ in permissions
        assert (Permission.PROMOTIONS_MANAGE in permissions) == (
            role in {StoreRole.STORE_OWNER, StoreRole.STORE_ADMIN, StoreRole.PRODUCT_MANAGER}
        )


def test_promotion_routes_are_admin_only_and_authenticated() -> None:
    client = TestClient(create_application())
    prefix = f"/api/v1/admin/stores/{uuid4()}/promotions"
    assert client.get(prefix).status_code == 401
    assert client.post(f"{prefix}/preview", json={}).status_code == 401
    paths = client.get("/openapi.json").json()["paths"]
    storefront_paths = [path for path in paths if path.startswith("/api/v1/storefront")]
    assert storefront_paths
    assert not any("promotion" in path for path in storefront_paths)


async def test_stale_promotion_version_maps_to_structured_conflict() -> None:
    async def stale() -> None:
        raise PromotionConflictError("stale_version")

    with pytest.raises(HTTPException) as error:
        await _call(stale)
    assert error.value.status_code == 409
    assert error.value.detail == {"code": "stale_version"}


def test_percentage_rounding_and_fixed_amount_are_minor_unit_exact() -> None:
    line = _line(1, 333, quantity=3)
    percentage = evaluate_offers([_promotion(percentage_basis_points=1500)], [line])
    assert percentage.line_discounts[line.variant_id] == 147
    assert percentage.applications[0].discount_minor == 147
    fixed = evaluate_offers(
        [
            _promotion(
                promotion_type="fixed_amount",
                percentage_basis_points=None,
                fixed_amount_minor=1500,
            )
        ],
        [_line(1, 400), _line(2, 300)],
    )
    assert sum(fixed.line_discounts.values()) == 700


def test_buy_two_get_one_aggregates_three_different_variants_and_uses_cheapest() -> None:
    lines = [_line(1, 1200), _line(2, 900), _line(3, 500)]
    offer = _promotion(
        promotion_type="buy_x_get_y",
        percentage_basis_points=None,
        buy_quantity=2,
        get_quantity=1,
        minimum_qualifying_quantity=3,
    )
    result = evaluate_offers([offer], lines)
    assert result.line_discounts == {
        lines[0].variant_id: 0,
        lines[1].variant_id: 0,
        lines[2].variant_id: 500,
    }
    assert result.applications[0].discounted_units == 1


def test_explicit_same_scope_requires_distinct_qualifying_and_reward_units() -> None:
    product_id = UUID(int=501)
    scopes = (
        EvaluationScope("qualifying", "product", product_id),
        EvaluationScope("reward", "product", product_id),
    )
    offer = _explicit_buy_get(scopes[:1], scopes[1:])
    two_units = _line(1, 700, quantity=2, product_number=501)
    no_reward = evaluate_offers([offer], [two_units])
    assert no_reward.line_discounts[two_units.variant_id] == 0
    assert no_reward.applications == ()

    three_units = _line(1, 700, quantity=3, product_number=501)
    reward = evaluate_offers([offer], [three_units])
    assert reward.line_discounts[three_units.variant_id] == 700
    assert reward.applications[0].discounted_units == 1


def test_explicit_disjoint_products_keep_buy_and_reward_units_separate() -> None:
    qualifying = _line(1, 900, quantity=2, product_number=501)
    reward = _line(2, 400, product_number=502)
    offer = _explicit_buy_get(
        (EvaluationScope("qualifying", "product", qualifying.product_id),),
        (EvaluationScope("reward", "product", reward.product_id),),
    )
    result = evaluate_offers([offer], [qualifying, reward])
    assert result.line_discounts[qualifying.variant_id] == 0
    assert result.line_discounts[reward.variant_id] == 400


def test_explicit_indirect_category_product_overlap_reserves_qualifiers() -> None:
    category_id = UUID(int=601)
    qualifying_only = _line(1, 800, product_number=501, category_numbers=(601,))
    overlapping_reward = _line(2, 300, product_number=502, category_numbers=(601,))
    offer = _explicit_buy_get(
        (EvaluationScope("qualifying", "category", category_id),),
        (EvaluationScope("reward", "product", overlapping_reward.product_id),),
    )
    no_reward = evaluate_offers([offer], [qualifying_only, overlapping_reward])
    assert sum(no_reward.line_discounts.values()) == 0

    two_qualifiers = _line(1, 800, quantity=2, product_number=501, category_numbers=(601,))
    reward = evaluate_offers([offer], [two_qualifiers, overlapping_reward])
    assert reward.line_discounts[overlapping_reward.variant_id] == 300


def test_explicit_overlapping_variants_aggregate_without_reusing_rewards() -> None:
    product_id = UUID(int=501)
    variants = [
        _line(3, 900, product_number=501),
        _line(2, 600, product_number=501),
        _line(1, 600, product_number=501),
    ]
    offer = _explicit_buy_get(
        (EvaluationScope("qualifying", "product", product_id),),
        (EvaluationScope("reward", "product", product_id),),
    )
    result = evaluate_offers([offer], variants)
    assert sum(result.line_discounts.values()) == 600
    assert result.line_discounts[UUID(int=1)] == 600
    assert result.line_discounts[UUID(int=2)] == 0
    assert result.applications[0].discounted_units == 1


def test_explicit_rewards_choose_cheapest_feasible_unit_and_uuid_tie() -> None:
    category_id = UUID(int=601)
    qualifying_only = _line(10, 900, product_number=510, category_numbers=(601,))
    cheap_overlap = _line(1, 100, product_number=501, category_numbers=(601,))
    tied_reward_high_uuid = _line(3, 200, product_number=503)
    tied_reward_low_uuid = _line(2, 200, product_number=502)
    offer = _explicit_buy_get(
        (EvaluationScope("qualifying", "category", category_id),),
        (
            EvaluationScope("reward", "product", cheap_overlap.product_id),
            EvaluationScope("reward", "product", tied_reward_high_uuid.product_id),
            EvaluationScope("reward", "product", tied_reward_low_uuid.product_id),
        ),
    )
    result = evaluate_offers(
        [offer],
        [qualifying_only, cheap_overlap, tied_reward_high_uuid, tied_reward_low_uuid],
    )
    assert result.line_discounts[cheap_overlap.variant_id] == 0
    assert result.line_discounts[tied_reward_low_uuid.variant_id] == 200
    assert result.line_discounts[tied_reward_high_uuid.variant_id] == 0


def test_explicit_overlap_caps_and_stacking_never_make_totals_negative() -> None:
    line = _line(1, 500, quantity=6, product_number=501)
    product_id = line.product_id
    buy_get = _explicit_buy_get(
        (EvaluationScope("qualifying", "product", product_id),),
        (EvaluationScope("reward", "product", product_id),),
        id=UUID(int=20),
        priority=200,
        stackable=True,
        maximum_discounted_units=1,
        maximum_discount_amount_minor=300,
    )
    percentage = _promotion(
        id=UUID(int=21),
        priority=100,
        stackable=True,
        percentage_basis_points=10000,
    )
    result = evaluate_offers([percentage, buy_get], [line])
    assert [application.discount_minor for application in result.applications] == [300, 2700]
    assert result.line_discounts[line.variant_id] == 3000
    assert result.line_discounts[line.variant_id] <= line.quantity * line.unit_price_minor


def test_caps_stacking_priority_and_determinism_never_over_discount() -> None:
    line = _line(1, 1000, quantity=2)
    high = _promotion(
        id=UUID(int=20),
        priority=200,
        stackable=True,
        percentage_basis_points=5000,
        maximum_discounted_units=1,
        maximum_discount_amount_minor=400,
    )
    low = _promotion(
        id=UUID(int=21),
        priority=100,
        stackable=True,
        percentage_basis_points=5000,
    )
    first = evaluate_offers([low, high], [line])
    second = evaluate_offers([high, low], [line])
    assert first == second
    assert [item.promotion_id for item in first.applications] == [high.id, low.id]
    assert first.line_discounts[line.variant_id] == 1200
    assert 0 <= first.line_discounts[line.variant_id] <= 2000
    blocking = _promotion(id=UUID(int=19), priority=300, percentage_basis_points=10000)
    blocked = evaluate_offers([low, blocking], [line])
    assert len(blocked.applications) == 1
    assert blocked.line_discounts[line.variant_id] == 2000
