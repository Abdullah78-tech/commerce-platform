# Authorization core

Phase 2C establishes the server-side authorization boundary for the multi-store schema.
Phase 2D adds administrator login and sessions. Phase 3C exposes the first protected
catalog administration routes; bearer tokens and row-level security remain deferred.

## Trust boundary

`VerifiedPrincipal` represents an identity resolved from a valid, opaque server-side
administrator session. Tests may replace that dependency through FastAPI's explicit
dependency override mechanism. Request headers, cookies, query parameters, and request
bodies are never interpreted as verified user IDs, roles, memberships, or store
authorization. The session cookie is only an opaque credential; identity and lifecycle
state come from PostgreSQL.

A route may accept a store UUID only as the requested resource identifier. For every
protected request, authorization reloads the user, store, current membership, and
platform assignment from PostgreSQL. The user and store must be active and not soft
deleted. An ordinary membership must be active, unrevoked, and match both the verified
user and requested store. Suspended or revoked memberships deny access immediately.
The current active `platform_super_admin` may access any active, non-deleted store
without a membership.

Successful authorization produces a frozen, request-scoped `StoreAccessContext`.
Repositories take this context and add its `store_id` to reads. Store-owned writes
derive `store_id` from the context instead of accepting a second caller-supplied value.
This application boundary remains necessary after RLS is introduced.

## Store roles and permissions

The source-of-truth permission matrix is `app.security.permissions.ROLE_PERMISSIONS`.
Every role receives the common read permissions for the store, domains, products,
orders, inventory, promotions, and store settings.

| Role | Additional permissions |
| --- | --- |
| `store_owner` | Every store permission, including ownership transfer |
| `store_admin` | Store/domain/settings administration, membership management, and product/order/inventory/promotion management |
| `product_manager` | Product and promotion management |
| `order_manager` | Order management |
| `inventory_manager` | Inventory management |
| `viewer` | None beyond common read permissions |

Only owners and the platform super-admin path receive `ownership:transfer`. Generic
membership assignment and role-change operations reject `store_owner`; ownership moves
through a dedicated operation that locks the store to serialize transfers. After taking
the lock, it rechecks that a store-scoped actor is still the current owner and that the
successor's user and membership are both active. A verified platform super-admin may
perform the transfer without being the current owner. Staff roles have no membership
management permission. Platform role operations require `PlatformAccessContext`, which
is produced only by the separate platform authorization check; a store context cannot
manage platform privilege.

## Transactions and audit

The request database dependency owns a transaction covering authorization and the
operation. Sensitive membership, ownership, domain, and platform-role services append
their audit row through the same SQLAlchemy session, so the change and event commit or
roll back together. Platform super-admin access to a store emits
`authorization.platform_store_access` with `authorization_scope=platform`, the actor,
and the target `store_id`, matching the Phase 2B audit constraints. Store-authorized
administrative events use `authorization_scope=store`.

Audit events contain action names and record identifiers only. They must never include
credentials, tokens, session data, request bodies, or payment data.

Phase 3B exposes authenticated currency catalog search, store currency settings read,
and one-time initialization routes. Initialization requires `store_settings:manage`,
derives the store and actor from `StoreAccessContext`, and records
`store_currency.initialized` in the same transaction. No route replaces an initialized
currency.

Phase 3C catalog administration uses `product:read` for category, collection, and product
reads. It uses `product:manage` for creation, field updates, category moves and ordering,
collection ordering, assignment replacement, and archival. Store owners, store admins,
and product managers can manage catalog records. Inventory managers and viewers retain
read access and cannot write. Every repository query is scoped by the authorized
`StoreAccessContext`; request schemas do not accept writable store or actor identifiers.
Current authorization state is still reloaded for every request, so revoked memberships
and suspended stores deny access immediately.

Catalog mutations emit the identifier-only events listed in the catalog foundation
document. A platform super-admin event uses platform authorization scope and the target
store ID. The data mutation and its event share the request transaction.

Phase 3D-A applies the same `product:read` and `product:manage` permissions to selling
unit reads, option and value administration, variant reads and writes, previews,
generation, and search. Option and variant writes derive ownership and actor IDs from
`StoreAccessContext`; none can be supplied in a request body. Identifier-only events
cover option and value creation, update, reorder, and archive, plus variant creation,
update, archive, and generation. Platform actions preserve platform authorization scope.
See [Product options and variants](../database/variants-foundation.md) for lifecycle
and concurrency rules.

Phase 3D-B uses the same permissions for variant prices and controlled activation.
`product:read` covers price reads and readiness evaluation; `product:manage` covers
price writes and activation. Browser requests cannot supply store ownership, actor
identity, authorization role, or readiness decisions. Runtime services re-read all
readiness state after taking store, product, and child locks. Price and activation
events contain identifiers only, and platform super-admin actions retain platform audit
scope. `commerce_auth` has no pricing or catalog access. See
[Variant pricing and catalog readiness](../database/variant-pricing-readiness.md).

Phase 3H-A introduces `promotions:read` for every store role and
`promotions:manage` for store owners, store admins, and product managers. Promotion
requests derive store and actor identity only from `StoreAccessContext`; preview requests
cannot supply price or currency. Identifier-only mutation audits share the request
transaction. Persistent coupon redemption and usage counting remain deferred until orders
exist. See [Promotions and deterministic offer evaluation](../database/promotions-and-offer-evaluation.md).

Phase 4B introduces `storefront:manage` for store owners and store administrators. Draft,
preview, validation, and published-configuration reads use the existing `product:read`
permission. Product managers and other operational roles cannot change or publish storefront
presentation. Platform super administrators retain cross-store management through the
platform-scoped `StoreAccessContext`; assigned store administrators remain limited to their
own stores. See [Storefront presentation configuration](../database/storefront-presentation.md).

Phase 4C applies that matrix to the visual administrator. Its browser controls are not an
authorization boundary: the same backend dependencies protect every editor read, draft save,
preview, and publish. The bounded editor-context projection uses `product:read`; mutations
continue to require `storefront:manage`. Same-origin writes forward the secure administrator
session and matching CSRF value, and no request body may choose an actor, owner, membership,
or authorization scope. See [Storefront administration](../development/storefront-administration.md).
The authorized-store discovery route returns only current active membership stores to an
ordinary principal and all active stores to a current platform super administrator. Its
bounded search cursors are principal- and scope-bound. Store selection never grants access;
every subsequent store route reconstructs `StoreAccessContext` from current database state.
