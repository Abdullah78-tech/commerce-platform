# Phase 3G: multi-location inventory foundation

## Schema and exact quantities

Migration `0013` adds `inventory_locations`, `inventory_levels`, `inventory_movements`,
and `inventory_operations`. Every row has a `store_id` and a UUIDv7 primary key. Composite
foreign keys bind each level to a location and the correct product/variant in that store;
the ledger binds all five ownership identifiers to the level. Timestamps are timezone
aware. A location code is an uppercase 1–32 character operational identifier, reserved
uniquely for its store even after archival. The code never changes. Names are bounded to
120 characters. Fulfillment priority is 0–10000, with smaller values sorted first when
reading a variant's active locations. No customer address or private contact fields are
stored.

All inventory quantities are signed PostgreSQL `BIGINT` counts of **one millionth of a
selling unit**. Thus `1_000_000` means one item, kilogram, or other configured unit;
`250_000` means `0.25` of that unit. This fixed scale supports the existing variant
`quantity_scale` range 0–6. An adjustment or policy quantity must also be an exact
multiple of that variant's `quantity_step`. Decimal values are used only to convert the
variant's configured step to integer micro-units; request and persisted stock quantities
are integers. The API bounds magnitudes to 9 × 10¹⁸ micro-units, inside `BIGINT`.

One level exists per store, location, and variant. Its product ID is checked against the
variant by a composite foreign key. A level holds on-hand, reserved, safety stock,
low-stock threshold, backorder policy, and an optimistic version. There is no mutable
available-quantity column. During Phase 3G, `reserved_quantity` is always zero, enforced
by a named database check and by the absence of runtime UPDATE permission on that column.
Cart and checkout reservations, their records, release, expiry, and allocation rules are
deferred. No administrator reservation endpoint exists.

## Location and stock lifecycle

Locations begin active and can be archived only when every level at that location has
zero on-hand and reserved stock. Archived locations cannot be reopened or receive stock
changes through the administrator API. Their historical levels and movements remain.
Database triggers also reject code changes, reopening or changing an archive timestamp,
archival with stock, and on-hand changes after archival.
Location, level, and movement reads and writes are scoped by the authorized store. Writes
lock the active store, then the product and variant, then locations in ascending UUID
order, then levels in ascending location UUID order. This serializes same-store writes and
gives transfers a stable lock order. Versions reject stale writes with structured HTTP
409 responses. Identical location or policy updates, repeated level initialization, and
zero-delta adjustments are no-ops for versions, movements, and audit events.

Stock adjustments accept these bounded reason codes: `opening_stock`,
`manual_increase`, `manual_decrease`, `stock_count_correction`, `damaged`, and `returned`.
`transfer_out` and `transfer_in` are generated only by the transfer endpoint. Every
nonzero stock change inserts an immutable movement in the same transaction as the level
update and identifier-only audit event. Movements contain a signed delta, resulting
on-hand quantity and level version, actor from the authorization context, and an optional 100-character
ASCII operational reference limited to letters, digits, dots, underscores, and hyphens.
They contain no request body, private address,
credentials, or internal errors. Runtime has no UPDATE or DELETE on movements.
PostgreSQL guards require a new level to start with zero on-hand stock and version one.
A deferred constraint trigger rejects an on-hand update at commit unless a movement
for that level and resulting version records the exact delta and resulting quantity.
A complementary deferred constraint trigger rejects a movement unless its level was
updated in the current transaction, its store, location, product, and variant match,
its resulting balance and version equal the level's committed state, and its delta
equals the difference from the previous movement balance (zero before the first
movement). A movement cannot be committed early to authorize a later stock update.
The level trigger sets an internal stock-change transaction marker; runtime SQL has
no permission to set that column directly. This also works when a service uses a
savepoint within its transaction.
These commit checks intentionally support one stock change per level per transaction.
An atomic transfer changes each of two different levels once. The unique level/version
ledger key prevents an old movement from authorizing a later stock change.

`opening_stock` is a one-time positive adjustment for a level whose balance is zero
and which has no prior opening movement. Returning the balance to zero does not make
another opening legal. A partial unique index enforces this history rule in PostgreSQL.
Subsequent increases use `manual_increase`, `returned`, or a signed
`stock_count_correction`. Database checks require positive deltas for opening,
manual increase, returned, and transfer in; negative deltas for manual decrease,
damaged, and transfer out. Stock count corrections can have either sign, but every
persisted movement has a nonzero delta. A rejected repeated opening leaves the level,
idempotency record, movement ledger, and audit unchanged.

A negative adjustment cannot reduce a level below reserved stock unless backordering is
enabled. Backordering permits negative on-hand while reservations remain zero. Transfers
are synchronous and atomic between two active locations of the same store and variant.
The source must physically hold at least the transferred quantity beyond reservations;
the safety buffer does not prevent a deliberate administrator transfer. A transfer writes
matching negative and positive movements and one audit event. No in-transit workflow is
introduced.

Each adjustment and transfer requires a 16–128 character ASCII idempotency key. The
immutable `inventory_operations` table uniquely reserves the key per store and records
a SHA-256 fingerprint of the operation and its validated inputs plus a safe response
snapshot. An identical retry returns that snapshot before checking stale versions and
does not write another movement or audit event. Reuse with different inputs returns
`idempotency_conflict` (HTTP 409). Even a zero-delta request reserves its key. The store
lock serializes concurrent requests using the same key. Keys are operational identifiers,
not credentials, and are never written into audit logs.

## Availability versus activation

Availability is computed from **active** locations only. Each level contributes
`max(on_hand - reserved - safety_stock, 0)` micro-units. For a variant, contributions and
low-stock thresholds are summed. Positive availability at or below the summed threshold
is `low_stock`; more is `in_stock`. Zero availability is `backorder` if any active level
allows backorders, otherwise `out_of_stock`. No level also means `out_of_stock`. Archived
locations never contribute. Per-level responses use the same rule with that level's
threshold. Level listing supports availability and low-stock filters; variant availability
has its own administrator read endpoint.

Catalog activation remains independent of current stock: an active product can remain
visible while temporarily out of stock. Phase 3G does not require a location or positive
inventory for activation. Existing currency, price, variant, attribute, description, and
media readiness checks remain in force. No public storefront or checkout route is added.

## Permissions, grants, and operations

The existing permission matrix applies without broadening product management:

| Store role | `inventory:read` | `inventory:manage` |
| --- | --- | --- |
| Store owner | Yes | Yes |
| Store administrator | Yes | Yes |
| Inventory manager | Yes | Yes |
| Product manager | Yes | No |
| Order manager | Yes | No |
| Viewer | Yes | No |

Platform super-admin requests use the existing platform authorization context and audit
scope. Store and actor IDs come only from that context. The administrator API is rooted
at `/api/v1/admin/stores/{store_id}/inventory` and exposes locations, levels, adjustments,
transfers, variant availability, and cursor-paginated movement history. Requests reject
unknown fields and browser-supplied store or actor IDs.

`commerce_migration` owns the new tables. `commerce_runtime` receives SELECT and INSERT
on each; its UPDATE grant on locations is limited to name, status, priority, version, and
timestamps, and on levels to on-hand, safety stock, threshold, backorder, version, and
updated timestamp. It receives no UPDATE on movements or operations, nor DELETE,
TRUNCATE, schema CREATE, sequence, ownership, or role-management privileges.
`commerce_auth` and `PUBLIC` have no inventory-table privileges.

Operations should periodically reconcile each level's on-hand quantity with the ordered
movement ledger and investigate any mismatch. Compare the latest movement's resulting
quantity with the level after each committed stock operation. Future warehouse and
fulfillment integrations can consume the same store-scoped movements and active-location
priority; they must preserve the exact scale, idempotency, and transaction boundaries.
