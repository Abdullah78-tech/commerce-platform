"""Pure deterministic offer evaluation reusable by previews and future cart services."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class EvaluationScope:
    scope_role: str
    scope_type: str
    target_id: UUID


@dataclass(frozen=True, slots=True)
class EvaluationPromotion:
    id: UUID
    promotion_type: str
    priority: int
    stackable: bool
    eligibility_mode: str
    reward_scope_mode: str
    percentage_basis_points: int | None
    fixed_amount_minor: int | None
    buy_quantity: int | None
    get_quantity: int | None
    minimum_qualifying_quantity: int
    minimum_subtotal_minor: int
    maximum_discounted_units: int | None
    maximum_discount_amount_minor: int | None
    scopes: tuple[EvaluationScope, ...]


@dataclass(frozen=True, slots=True)
class EvaluationLine:
    variant_id: UUID
    product_id: UUID
    quantity: int
    unit_price_minor: int
    category_ids: frozenset[UUID]
    collection_ids: frozenset[UUID]


@dataclass(frozen=True, slots=True)
class EvaluationApplication:
    promotion_id: UUID
    promotion_type: str
    discount_minor: int
    discounted_units: int


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    line_discounts: dict[UUID, int]
    applications: tuple[EvaluationApplication, ...]


@dataclass(slots=True)
class _Segment:
    count: int
    remaining_minor: int


@dataclass(slots=True)
class _LineState:
    line: EvaluationLine
    segments: list[_Segment]
    discount_minor: int = 0

    @property
    def remaining_minor(self) -> int:
        return sum(segment.count * segment.remaining_minor for segment in self.segments)


def _matches(line: EvaluationLine, scopes: tuple[EvaluationScope, ...], role: str) -> bool:
    for scope in scopes:
        if scope.scope_role != role:
            continue
        if scope.scope_type == "variant" and scope.target_id == line.variant_id:
            return True
        if scope.scope_type == "product" and scope.target_id == line.product_id:
            return True
        if scope.scope_type == "category" and scope.target_id in line.category_ids:
            return True
        if scope.scope_type == "collection" and scope.target_id in line.collection_ids:
            return True
    return False


def _eligible(
    promotion: EvaluationPromotion, states: list[_LineState], role: str
) -> list[_LineState]:
    actual_role = (
        "qualifying" if role == "reward" and promotion.reward_scope_mode == "qualifying" else role
    )
    if actual_role == "qualifying" and promotion.eligibility_mode == "store_wide":
        return list(states)
    return [state for state in states if _matches(state.line, promotion.scopes, actual_role)]


def _split_apply(
    state: _LineState,
    unit_limit: int,
    amount_limit: int,
    discount_for_unit: Callable[[int], int],
) -> tuple[int, int]:
    """Apply a per-unit function while preserving deterministic unit segments."""
    if unit_limit <= 0 or amount_limit <= 0:
        return 0, 0
    new_segments: list[_Segment] = []
    amount = 0
    units = 0
    units_left = unit_limit
    amount_left = amount_limit
    for segment in state.segments:
        if units_left <= 0 or amount_left <= 0 or segment.remaining_minor <= 0:
            new_segments.append(segment)
            continue
        selected = min(segment.count, units_left)
        per_unit = min(discount_for_unit(segment.remaining_minor), segment.remaining_minor)
        if per_unit <= 0:
            new_segments.append(segment)
            continue
        full_count = min(selected, amount_left // per_unit)
        if full_count:
            new_segments.append(_Segment(full_count, segment.remaining_minor - per_unit))
            amount += full_count * per_unit
            amount_left -= full_count * per_unit
            units += full_count
            units_left -= full_count
        consumed = full_count
        if consumed < selected and amount_left > 0:
            partial = min(per_unit, amount_left)
            new_segments.append(_Segment(1, segment.remaining_minor - partial))
            amount += partial
            amount_left -= partial
            units += 1
            units_left -= 1
            consumed += 1
        if segment.count > consumed:
            new_segments.append(_Segment(segment.count - consumed, segment.remaining_minor))
    state.segments = _merge_segments(new_segments)
    state.discount_minor += amount
    return amount, units


def _merge_segments(segments: list[_Segment]) -> list[_Segment]:
    merged: list[_Segment] = []
    for segment in segments:
        if segment.count <= 0:
            continue
        if merged and merged[-1].remaining_minor == segment.remaining_minor:
            merged[-1].count += segment.count
        else:
            merged.append(segment)
    return merged


def _apply_percentage(
    promotion: EvaluationPromotion, eligible: list[_LineState]
) -> tuple[int, int]:
    assert promotion.percentage_basis_points is not None
    percentage_basis_points = promotion.percentage_basis_points
    unit_limit = promotion.maximum_discounted_units or sum(s.line.quantity for s in eligible)
    amount_limit = promotion.maximum_discount_amount_minor or sum(
        state.remaining_minor for state in eligible
    )
    total = 0
    units = 0
    for state in sorted(
        eligible, key=lambda item: (-item.line.unit_price_minor, item.line.variant_id.int)
    ):
        amount, count = _split_apply(
            state,
            unit_limit - units,
            amount_limit - total,
            lambda remaining: (remaining * percentage_basis_points) // 10000,
        )
        total += amount
        units += count
        if units >= unit_limit or total >= amount_limit:
            break
    return total, units


def _apply_fixed(promotion: EvaluationPromotion, eligible: list[_LineState]) -> tuple[int, int]:
    assert promotion.fixed_amount_minor is not None
    amount_limit = min(
        promotion.fixed_amount_minor,
        promotion.maximum_discount_amount_minor or promotion.fixed_amount_minor,
    )
    unit_limit = promotion.maximum_discounted_units or sum(s.line.quantity for s in eligible)
    total = 0
    units = 0
    for state in sorted(
        eligible, key=lambda item: (-item.line.unit_price_minor, item.line.variant_id.int)
    ):
        amount, count = _split_apply(
            state,
            unit_limit - units,
            amount_limit - total,
            lambda remaining: remaining,
        )
        total += amount
        units += count
        if units >= unit_limit or total >= amount_limit:
            break
    return total, units


def _positive_units(state: _LineState) -> int:
    return sum(segment.count for segment in state.segments if segment.remaining_minor > 0)


def _explicit_reward_allocations(
    promotion: EvaluationPromotion,
    qualifying: list[_LineState],
    rewards: list[_LineState],
) -> list[tuple[_LineState, int]]:
    """Choose the cheapest rewards while reserving distinct qualifying units."""
    assert promotion.buy_quantity is not None and promotion.get_quantity is not None
    buy_quantity = promotion.buy_quantity
    get_quantity = promotion.get_quantity
    qualifying_units = sum(state.line.quantity for state in qualifying)
    qualifying_ids = {state.line.variant_id for state in qualifying}
    reward_availability = [
        (state, _positive_units(state), state.line.variant_id in qualifying_ids)
        for state in rewards
    ]
    overlap_units = sum(count for _state, count, overlap in reward_availability if overlap)
    reward_only_units = sum(count for _state, count, overlap in reward_availability if not overlap)
    upper_bound = min(
        overlap_units + reward_only_units,
        (qualifying_units // buy_quantity) * get_quantity,
    )
    if promotion.maximum_discounted_units is not None:
        upper_bound = min(upper_bound, promotion.maximum_discounted_units)

    def feasible(reward_units: int) -> bool:
        if reward_units == 0:
            return True
        required_groups = (reward_units + get_quantity - 1) // get_quantity
        minimum_overlap = max(0, reward_units - reward_only_units)
        return (
            minimum_overlap <= overlap_units
            and qualifying_units - minimum_overlap >= required_groups * buy_quantity
        )

    low = 0
    high = upper_bound
    while low < high:
        candidate = (low + high + 1) // 2
        if feasible(candidate):
            low = candidate
        else:
            high = candidate - 1
    reward_units = low
    if reward_units == 0:
        return []

    required_groups = (reward_units + get_quantity - 1) // get_quantity
    overlap_limit = qualifying_units - required_groups * buy_quantity
    overlap_used = 0
    units_left = reward_units
    allocations: list[tuple[_LineState, int]] = []
    for state, available, overlap in sorted(
        reward_availability,
        key=lambda item: (item[0].line.unit_price_minor, item[0].line.variant_id.int),
    ):
        if units_left == 0:
            break
        allowed = available
        if overlap:
            allowed = min(allowed, overlap_limit - overlap_used)
        selected = min(allowed, units_left)
        if selected <= 0:
            continue
        allocations.append((state, selected))
        units_left -= selected
        if overlap:
            overlap_used += selected
    return allocations


def _apply_buy_get(
    promotion: EvaluationPromotion,
    qualifying: list[_LineState],
    rewards: list[_LineState],
) -> tuple[int, int]:
    assert promotion.buy_quantity is not None and promotion.get_quantity is not None
    qualifying_units = sum(state.line.quantity for state in qualifying)
    if promotion.reward_scope_mode == "explicit":
        allocations = _explicit_reward_allocations(promotion, qualifying, rewards)
    else:
        group = promotion.buy_quantity + promotion.get_quantity
        reward_units = (qualifying_units // group) * promotion.get_quantity
        reward_units = min(reward_units, sum(state.line.quantity for state in rewards))
        if promotion.maximum_discounted_units is not None:
            reward_units = min(reward_units, promotion.maximum_discounted_units)
        allocations = []
        units_left = reward_units
        for state in sorted(
            rewards, key=lambda item: (item.line.unit_price_minor, item.line.variant_id.int)
        ):
            selected = min(_positive_units(state), units_left)
            if selected > 0:
                allocations.append((state, selected))
                units_left -= selected
            if units_left == 0:
                break
    amount_limit = promotion.maximum_discount_amount_minor or sum(
        state.remaining_minor for state in rewards
    )
    total = 0
    units = 0
    # Authoritative original unit price determines the cheapest reward. UUID breaks ties.
    for state, allocated_units in allocations:
        amount, count = _split_apply(
            state,
            allocated_units,
            amount_limit - total,
            lambda remaining: remaining,
        )
        total += amount
        units += count
        if total >= amount_limit:
            break
    return total, units


def evaluate_offers(
    promotions: list[EvaluationPromotion], lines: list[EvaluationLine]
) -> EvaluationResult:
    """Evaluate already-authorized, scheduled offers without I/O or ambient state."""
    states = [
        _LineState(line=line, segments=[_Segment(line.quantity, line.unit_price_minor)])
        for line in sorted(lines, key=lambda item: item.variant_id.int)
    ]
    applications: list[EvaluationApplication] = []
    for promotion in sorted(promotions, key=lambda item: (-item.priority, item.id.int)):
        if applications and not promotion.stackable:
            continue
        qualifying = _eligible(promotion, states, "qualifying")
        qualifying_quantity = sum(state.line.quantity for state in qualifying)
        qualifying_subtotal = sum(
            state.line.quantity * state.line.unit_price_minor for state in qualifying
        )
        if (
            qualifying_quantity < promotion.minimum_qualifying_quantity
            or qualifying_subtotal < promotion.minimum_subtotal_minor
        ):
            continue
        if promotion.promotion_type == "percentage":
            discount, discounted_units = _apply_percentage(promotion, qualifying)
        elif promotion.promotion_type == "fixed_amount":
            discount, discounted_units = _apply_fixed(promotion, qualifying)
        else:
            rewards = _eligible(promotion, states, "reward")
            discount, discounted_units = _apply_buy_get(promotion, qualifying, rewards)
        if discount <= 0:
            continue
        applications.append(
            EvaluationApplication(
                promotion_id=promotion.id,
                promotion_type=promotion.promotion_type,
                discount_minor=discount,
                discounted_units=discounted_units,
            )
        )
        if not promotion.stackable:
            break
    return EvaluationResult(
        line_discounts={state.line.variant_id: state.discount_minor for state in states},
        applications=tuple(applications),
    )
