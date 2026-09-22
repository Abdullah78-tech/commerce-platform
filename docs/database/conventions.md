# Database conventions

PostgreSQL is the system of record. SQLAlchemy 2 asynchronous APIs provide application access, and Alembic manages reviewed schema migrations.

See [database roles and initialization](roles.md) for PostgreSQL 18 storage,
bootstrap/migration/runtime role separation, and future RLS prerequisites.
See [core identity and tenancy schema](core-schema.md) for the Phase 2B tables,
constraints, history rules, and runtime grants.

## Identifiers and ownership

- Use UUID or ULID primary identifiers.
- Include a non-null `store_id` foreign key on every store-owned record.
- Include `store_id` in uniqueness constraints and indexes when uniqueness is scoped to a store.
- Filter all store-owned queries by the established store context.
- Derive `store_id` for store-owned writes from the verified authorization context;
  never trust a second request-supplied store identifier.

## Data types

- Store timestamps as timezone-aware UTC values.
- Use `NUMERIC` in PostgreSQL and `Decimal` in Python for monetary values.
- Never use floating-point values for money.

## Integrity and migrations

- Apply foreign keys, check constraints, unique constraints, and indexes at the database level.
- Give constraints deterministic names through the shared SQLAlchemy naming convention.
- Generate, inspect, and test every Alembic revision before applying it.
- Keep migrations forward-compatible with rolling deployment needs when deployment begins.
