# Core identity and tenancy schema

Phase 2B introduces the minimum relational foundation for stores, identities,
administrative assignments, and audit history. Phase 2D adds administrator authentication,
Phase 3B adds the store currency foundation, and Phase 3C adds catalog taxonomy and draft
products. Row-level security (RLS) remains future work.

## Tables and ownership

The six Phase 2B tables use PostgreSQL `uuid` primary keys with PostgreSQL 18 `uuidv7()`
server defaults. Timestamps use `timestamp with time zone`; applications must supply
and interpret them as UTC. `commerce_migration` owns every table and index.
`commerce_runtime` owns no schema object and cannot create objects or roles.

- `stores` records a store name, globally unique normalized slug, soft deletion, and
  non-null `status` (`active` by default or `suspended`).
- `store_domains` belongs to a store. Hostnames are normalized lowercase values and
  remain globally reserved after soft deletion. A partial unique index permits only
  one non-deleted primary domain per store.
- `users` contains identity metadata only. It intentionally has no password or session
  fields. Its non-null `status` defaults to `active`; `disabled` is the other allowed
  value. A functional unique index on `lower(email)` reserves an email regardless of
  case, including after ordinary soft deletion.
- `platform_role_assignments` is separate from store membership. Its only role in this
  phase is `platform_super_admin`; a partial unique index permits at most one current
  assignment globally. Revocation records the timestamp and actor instead of deleting
  history.
- `store_memberships` belongs to a store and supports `store_owner`, `store_admin`,
  `product_manager`, `order_manager`, `inventory_manager`, and `viewer`. Partial unique
  indexes permit one current membership per user/store and one current owner per store.
  A user can hold memberships in multiple stores. Revocation preserves history.
- `audit_logs` is append-only for the runtime role. Store-scoped events carry
  `store_id`. Every row explicitly declares non-null `authorization_scope`: `platform`,
  `store`, or `system` (no implicit default). Store scope requires `store_id`; both
  platform and store scope require `actor_user_id`. Platform scope permits a target
  `store_id`, including super-admin actions within a store. System scope represents
  automated events and permits a null actor, with an optional target store. Audit rows
  contain action and subject identifiers, not free-form
  request bodies, credentials, tokens, session material, or other secret-bearing data.

Foreign keys use restrictive deletion behavior so identity, store, assignment, and
audit history cannot be orphaned by physical deletion. Soft-deleted stores, users,
and domains retain their identity reservations. Revoked assignments retain historical
links but release current-assignment reservations.

## Runtime privileges

Migration `0003` grants `commerce_runtime` `SELECT`, `INSERT`, and `UPDATE` on stores,
domains, users, platform assignments, and memberships. It deliberately withholds
`DELETE`, requiring soft deletion or revocation and retaining history. Audit logs grant
only `SELECT` and `INSERT`, which makes existing audit rows immutable from the runtime
role's perspective. Phase 2C backend services enforce current-state authorization and
store-scoped repository access; database RLS remains future work.

UUID keys use no sequences, so runtime needs and receives no sequence privilege.
Privileges are explicit per table rather than schema-wide defaults. Future migrations
must grant only the access needed by each new object and must not grant access to
`alembic_version`.

Migration `0005` grants runtime `SELECT` only on the maintained global `currencies`
catalog. It grants `SELECT` and `INSERT` on `store_currency_settings`,
`store_enabled_currencies`, and `price_lists`, while withholding `UPDATE` and `DELETE`. See
`docs/database/currency-foundation.md` for initialization and catalog-maintenance rules.
The global catalog retains every current ISO List One entry and explicitly separates its
reference classification from storefront selectability.

Migration `0006` grants runtime `SELECT`, `INSERT`, and `UPDATE` on categories,
collections, products, and their historical assignment tables. It withholds `DELETE` so
archival, soft deletion, and assignment removal retain identifiers and history. See
`docs/database/catalog-foundation.md` for catalog constraints and service rules.

## Migration order

1. `0001` creates stores and users.
2. `0002` creates domains, platform role assignments, and store memberships.
3. `0003` creates audit logs and applies runtime grants.
4. `0004` creates administrator credentials, sessions, login throttles, and their
   explicit runtime grants.
5. `0005` creates and seeds the currency catalog, then creates store currency settings,
   enabled currencies, a default price-list foundation, and their explicit runtime
   grants.
6. `0006` creates categories, collections, draft products, category assignments, and
   collection assignments, followed by their indexes and explicit runtime grants.

Downgrade revokes runtime grants before removing the tables. Migrations run only with
the Phase 2A `MIGRATION_DATABASE_URL`; the runtime URL cannot own or migrate objects.
Integration validation must use a newly named disposable PostgreSQL 18 volume and must
never reuse or delete an existing project or validation volume.

## Lifecycle semantics

Database CHECK constraints restrict every status value. Store suspension and user
disabling are independent of soft deletion; neither changes identity reservations
or automatically rewrites memberships. Future authorization must reject suspended
stores, disabled users, soft-deleted identities/stores, and non-active memberships.

Membership `status` is non-null and defaults to `active`. `active` and `suspended`
require `revoked_at IS NULL` and `revoked_by_user_id IS NULL`. Both are current and
reserve the unique user/store pair (and the owner slot for `store_owner`). Suspension
can be reversed by restoring `active`; it does not permit a replacement membership.
`revoked` requires a non-null `revoked_at` at or after `assigned_at` and a non-null
`revoked_by_user_id`. Status and revocation fields must change in the same statement.
Revocation releases the current-membership reservations while retaining history;
a subsequent grant should insert a new row. These CHECK constraints enforce row
consistency, not an immutable state-transition history. Platform role assignments
continue to use their existing timestamp-based revocation contract.

## Disposable integration validation

Run from `backend/`:

```powershell
.venv/Scripts/python.exe -m pytest tests/integration/test_schema_migrations.py -v
```

Use a new uniquely named PostgreSQL 18 database and volume for each run. Supply:

- `PHASE2B_DISPOSABLE_TEST_OPT_IN=yes`.
- `PHASE2B_EXPECTED_DATABASE=phase2b_test_<unique_suffix>`.
- `PHASE2B_MIGRATION_DATABASE_URL` and `PHASE2B_RUNTIME_DATABASE_URL`, with their
  designated roles, pointing to that exact database and the same host/port.

With neither URL supplied, database tests skip; partial configuration fails closed.
Before any Alembic call, URL validation rejects identity-overriding query parameters.
Both connections run an explicitly read-only preflight, verify database/server
identity and the public target schema, and reject any non-system tables, views,
sequences, or Alembic version relation (even an empty version table). Connection or
preflight errors abort validation. Use an exclusively held disposable instance;
the preflight is not a lock against concurrent external DDL.

Only after preflight passes may this run upgrade and subsequently downgrade its own
schema. Cached application settings are cleared so old URLs cannot redirect Alembic.
An existing project database is never upgraded or downgraded by this test. A focused
PostgreSQL refusal test compares schema metadata and every table's rows, including
Alembic revision data, before/after rejection and asserts neither migration command
was called. The suite also compares migrated schema to ORM metadata, including types
and defaults. Never point it at or remove existing validation volumes.
