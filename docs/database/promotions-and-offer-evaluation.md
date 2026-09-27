# Promotions and deterministic offer evaluation

Phase 3H-A adds a store-owned promotion foundation and an administrator preview. It does
not add a storefront route, persistent carts, orders, redemption records, or usage-limit
enforcement. Persistent redemption counting is explicitly deferred until orders provide
an authoritative completed-purchase boundary.

## Promotion model

`promotions` stores percentage, fixed-amount, and Buy X Get Y definitions. Each row uses
a UUIDv7 identifier, the store currency, UTC `TIMESTAMPTZ` bounds, an optimistic version,
and one of `draft`, `active`, `suspended`, or `archived`. An archived promotion is terminal
and immutable. The schedule is a half-open interval `[starts_at, ends_at)`; `ends_at` may
be absent but, when present, must be later than `starts_at`. Different promotions may be
scheduled concurrently because priority and stacking are first-class conflict controls.

Coupon codes are stripped and uppercased at the request boundary, checked again by the
database, and unique per store. PostgreSQL remains authoritative for the store currency,
default active price list, products, variants, taxonomy membership, and prices. Preview
requests contain variant identifiers and integer quantities only; store ID and actor ID
come from `StoreAccessContext`, and callers cannot submit prices or currency.

`promotion_scope_assignments` provides historical product, variant, category, and
collection assignments. Every foreign key to a store-owned target carries `store_id`. A
replacement closes all current rows and inserts the new set at the same UTC instant. A
trigger prevents target,
ownership, actor, and timestamp rewrites and prevents a closed assignment from reopening.
The database rejects overlapping history periods for the same target and role. An explicit
`store_wide` mode avoids treating an accidentally empty scoped set as global.

## Evaluation rules

The reusable `promotion_evaluator` service is pure and has no HTTP or database dependency.
The admin preview loads authoritative state and supplies the evaluator with an immutable
snapshot. A future persistent cart service must call this same evaluator rather than copy
discount logic.

Applicable promotions are ordered by descending integer priority and then ascending UUID.
A non-stackable applied promotion blocks all lower-priority offers. Stackable offers apply
to the remaining line amount. Percentage discounts use integer basis points and floor the
result per unit. Fixed discounts consume the highest-priced eligible units first, with UUID
as a stable tie-breaker. Amount and unit caps are applied before recording an application.

For a Buy X Get Y offer whose reward scope is `qualifying`, eligible units are aggregated
across every matching cart line. A Buy 2 Get 1 Free group therefore consists of any three
eligible units, including different variants, colors, or sizes. Each complete group earns
one reward, and the evaluator selects the lowest authoritative unit price, then variant
UUID for ties. An optional explicit reward scope changes the calculation: each complete
set of X qualifying units earns up to Y units from the configured reward scope. No unit or
amount cap can be exceeded. When qualifying and explicit reward scopes overlap directly or
indirectly, reward units are reserved first and cannot also satisfy the X-unit purchase
requirement. The evaluator grants the largest feasible reward count, then selects the
cheapest feasible authoritative reward units with variant UUID as the stable tie-breaker.
For example, two units matching both sides of Buy 2 Get 1 earn no reward; three matching
units may reserve one reward and leave two distinct qualifying units.

Every line starts with `quantity * authoritative_unit_price_minor`. All calculations use
integer minor units. Discounts are capped by the remaining line amount and cart subtotal,
so neither a line nor the preview total can become negative. The evaluation timestamp is
an explicit UTC preview input; identical input and database state therefore produce the
same ordered result.

## Administration, audit, and grants

The authenticated routes under `/api/v1/admin/stores/{store_id}/promotions` support
bounded list/search/filter, create, detail, update, activate, suspend, archive, scope
replacement, coupon configuration, and preview. There is no public storefront route.
Successful state changes append identifier-only audit events in the request transaction.
No-op updates, lifecycle calls, scope replacements, and coupon configurations change
neither the optimistic version nor the audit log. A stale version returns structured 409.

`commerce_runtime` has `SELECT` and `INSERT` plus column-level `UPDATE` only. Promotion
scope history can update only its two removal columns. Runtime has no table-level update,
delete, truncate, ownership, sequence, function-execution, or schema-creation privileges.
`commerce_auth` and `PUBLIC` receive no promotion-table privileges.
