# Persistent carts and inventory reservations

Phase 4D-A adds anonymous, store-scoped carts without adding checkout, orders, customer
accounts, fulfillment, or a frontend cart. Public routes resolve the store from the existing
verified-domain dependency; no cart request accepts a store, actor, owner, location, price,
currency, title, image, availability, or discount identity from the browser.

## Data model and lifecycle

Migration `0018` is the only schema revision for this phase. `carts`, `cart_items`,
`inventory_reservations`, `cart_events`, and `cart_idempotency_records` use UUIDv7 primary
keys, `TIMESTAMPTZ`, named constraints, and store-aware composite foreign keys. Quantities
are signed `BIGINT` millionths of a selling unit; prices and totals are integer minor units in
the store's authoritative default currency. No floating-point arithmetic is used.

A cart moves from `active` to one terminal state: `converted`, `expired`, or `abandoned`.
Terminal carts cannot change or reactivate. Cart items move once from `active` to `removed`;
the removal reason distinguishes explicit removal, clearing, expiry, abandonment, conversion,
and authoritative unavailability. Reservations move once from `active` to `released` or
`expired`. Released items, reservations, events, and idempotency records are immutable and no
cart-history table permits DELETE. Cart currency, identity, creation and expiry boundaries,
and item currency/identity are immutable. Versions and update timestamps cannot move backward.

`inventory_levels.reserved_quantity` is no longer forced to zero. It must remain nonnegative
and cannot exceed on-hand stock after safety stock unless that level's pre-existing explicit
`allow_backorder` policy is enabled. Reserving and releasing changes only
`reserved_quantity` and the inventory-level optimistic version. It never changes on-hand stock
and never creates an inventory movement: the movement ledger remains an on-hand-stock ledger.

One cart item may allocate across multiple active inventory locations. The service locks all
candidate levels by level UUID, then allocates by fulfillment priority and level UUID. A later
increase reserves only its delta. A decrease releases deterministically from the highest level
UUID/reservation UUID first. Replacement rows preserve the old reservation before inserting
the new active allocation, and a partial unique index permits only one active reservation per
cart item and level.

## Identity, cookies, CSRF, and errors

Cart and CSRF secrets contain 256 bits from the operating system CSPRNG. PostgreSQL stores only
fixed-size SHA-256 digests. Comparisons use constant-time digest comparison. Raw secrets are
never placed in JSON, events, audit logs, error details, or identifiers.

`commerce_cart` is a host-only cookie scoped to `/api/v1/storefront/cart`, with `HttpOnly`,
`SameSite=Strict`, a bounded lifetime, and `Secure` by default in production. The separate
`commerce_cart_csrf` cookie uses the same host/path/lifetime boundary but is intentionally not
HttpOnly so browser code can copy it to `X-Cart-CSRF-Token`; it does not authorize a cart by
itself. Every mutation requires exactly one cookie header, one Origin, one CSRF header, and one
idempotency header. Duplicate cart-cookie names or security headers fail closed.

Mutation Origin must match the already resolved storefront hostname. Production accepts HTTPS
on the default TLS port only. `Sec-Fetch-Site`, when supplied, must be `same-origin`. A trusted
proxy affects domain resolution through the existing allowlist; untrusted forwarded headers do
not affect store identity. Missing/malformed tokens and foreign store resources return generic
denial/not-found responses without revealing another store, cart, inventory location, database
error, token, or filesystem path. Cart requests have a streaming 16 KiB default body limit,
strict Pydantic schemas, at most 50 active lines by default, six-decimal bounded quantities, and
bounded coupon/idempotency strings.

## Public API and authoritative evaluation

The domain-resolved routes are:

- `GET /api/v1/storefront/cart` creates or loads the current cart.
- `POST /api/v1/storefront/cart/items` adds or merges a variant.
- `PATCH|DELETE /api/v1/storefront/cart/items/{item_id}` changes or historically removes it.
- `POST /api/v1/storefront/cart/clear` historically clears active lines.
- `PUT|DELETE /api/v1/storefront/cart/coupon` applies or removes a normalized coupon.
- `POST /api/v1/storefront/cart/refresh` refreshes authority and reservation expiry.
- `POST /api/v1/storefront/cart/abandon` terminally abandons the cart and clears cookies.

Only product/variant identifiers and quantities enter item requests. PostgreSQL supplies product
publication/lifecycle state, sellable variant rules, default-price-list minor-unit prices, store
currency, ready raster primary media, active locations, stock, and backorder policy. Invalid,
draft, deleted, unpublished, unpriced, media-invalid, foreign, or inactive resources are exposed
only as generic unavailability. Quantity validation uses the variant's `quantity_scale`, minimum,
and step in millionths.

The cart calls the Phase 3H pure deterministic promotion evaluator; no promotion arithmetic is
duplicated in an HTTP route or repository. Decimal selling quantities are converted to exact
integer selling-step units, with each step's authoritative minor-unit price rounded down before
evaluation. The existing evaluator supplies priority, UUID tie-breaking, stacking, percentage,
fixed, Buy X Get Y, caps, and nonnegative-total behavior. Responses expose only a promotion kind,
discounted units, and minor-unit amount—not promotion IDs, definitions, schedules, scopes, names,
versions, or actors. Coupon codes are normalized by the existing promotion contract.

Each mutation carries the cart's optimistic version and a 16–128 character idempotency key. The
canonical request fingerprint uses stored integer quantity, identifiers, operation, and version.
The same key and payload returns its stored result; a different payload conflicts. A valid no-op
does not change the cart version, write an event, or replace reservations. It creates at most one
idempotency result, and replays create nothing. All cart, item, reservation, version, event, and
idempotency changes share one database transaction; handled HTTP failures explicitly roll back
before becoming generic responses.

## Reservation expiry and operations

The default reservation interval is 15 minutes. One continuous hold cycle is bounded by
`COMMERCE_CART_RESERVATION_MAX_LIFETIME_MINUTES` (two hours by default and never more than one
day), and its boundary never exceeds cart expiry. Refresh may extend individual reservations only
within the current cycle; additions do not move that boundary, so repeated small changes cannot
hold stock indefinitely.

After a cycle boundary has elapsed, cleanup or the next explicit inventory mutation first releases
every remaining active reservation under the normal lock order. Only when no active reservation
remains may an explicit add, quantity change, or refresh move the boundary forward and begin a new
bounded cycle. Refresh then revalidates and attempts to re-reserve every still-valid line; a line
mutation reconciles its complete target quantity. A plain GET performs cleanup and authority
checks but never starts a cycle or silently reacquires inventory. Failed re-reservation rolls back
the boundary, reservation history, inventory totals, cart/item versions, events, and idempotency
record with the rest of the transaction.

The database permits a renewal only for an active cart after the old boundary has elapsed, with no
active reservation, a strictly later future boundary, and a boundary no later than both cart
expiry and one day from PostgreSQL time. Backward movement, overlapping cycles, terminal-cart
renewal, and unrestricted extension are rejected. Cart-token expiry (30 days by default), cycle
expiry, reservation expiry, and abandonment remain distinct. An expired reservation is
historically marked `expired` and releases its exact quantity. Cart expiry separately removes
remaining lines and makes the cart terminal.

Cart reads/mutations perform bounded, store-scoped opportunistic cleanup before normal work.
Operators should additionally schedule the idempotent bounded command so catalog availability is
reconciled even during periods without cart traffic:

```shell
uv run --project backend python -m app.tasks.expire_cart_reservations --limit 500
```

The command uses the dedicated cart credential, PostgreSQL `clock_timestamp()`, skip-safe
candidate discovery, and cart → variant → inventory → reservation locking. Multiple cleanup
workers recheck each reservation under lock; already released rows are no-ops. Monitor cleanup
failures, oldest active reservation expiry, active/reserved divergence, cart conflict rates, and
database lock timeouts. Application and database hosts must use reliable UTC-synchronized clocks;
PostgreSQL time is authoritative.

## Database boundary

`CART_DATABASE_URL` is mandatory whenever a cart engine is used and in every production API
process. It must identify `commerce_cart_app`, has no fallback to any other URL, and production
rejects a password reused by runtime, authentication, storefront, or supplied migration
credentials. `commerce_cart_app` is LOGIN and inherits only the NOLOGIN `commerce_cart` group.

Migration `0018` grants the group:

- table SELECT and INSERT on carts, items, reservations, and idempotency records;
- INSERT without SELECT on immutable cart events;
- column UPDATE only for permitted cart/item/reservation lifecycle fields, including the guarded
  `reservation_hold_until` renewal column;
- column SELECT for the exact authoritative product, variant, price, currency, media, option,
  taxonomy, location, and inventory fields used by cart queries;
- SELECT on security-barrier `cart_active_promotions` and
  `cart_current_promotion_scopes` views rather than promotion definitions/history;
- EXECUTE only on the three migration-owned, fixed-search-path functions that lock a variant,
  lock inventory levels, and atomically adjust reserved quantity after internal store checks.

It receives no authentication, audit, membership, platform-role, promotion-history, inventory
movement/operation, administrative configuration, sequence, DELETE, TRUNCATE, REFERENCES,
TRIGGER, ownership, schema CREATE, database CREATE/TEMP, or role-management privilege. The LOGIN
role has no direct object grants. PUBLIC, authentication, runtime, and storefront roles receive no
cart object or cart-function access. Downgrade revokes column/table/view/function grants, drops the
Phase 4D-A objects, restores the Phase 3G deferred-reservation constraints, and leaves only the
operator-provisioned CONNECT/USAGE role state that existed at revision `0017`.

## Deferred boundaries

There is no customer ownership or customer-cart merge yet. A future authenticated customer-cart
merge must explicitly choose a winning currency, validate every line through this service,
re-reserve inventory under the same lock order, preserve source histories, and use a new
idempotent operation. Checkout must never convert reservations into sales by changing these cart
tables alone. Orders, payment authorization, tax, shipping, fraud review, permanent redemption
counting, stock decrement, inventory movements, and fulfillment remain separate future phases.
