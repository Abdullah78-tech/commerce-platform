# Database migrations

Alembic migration revisions live in `versions/`. Generate and review each migration before applying it.

Alembic requires `MIGRATION_DATABASE_URL` using `commerce_migration`. It never uses
FastAPI's restricted `DATABASE_URL`; `alembic.ini` contains no fallback URL.
Import every future mapped model in `app/models/__init__.py`; `env.py` imports that
package before reading `Base.metadata`. Phase 2B defines the core identity and tenancy models.

See [database roles and initialization](../../docs/database/roles.md) for configuration
and production requirements. Phase 2A validation must not generate or run migrations.

Phase 2B migrations are deliberately ordered and hand-reviewed:

1. `0001` creates stores and users.
2. `0002` creates domains, memberships, and platform role assignments.
3. `0003` creates audit logs and grants explicit runtime privileges.
4. `0004` creates administrator authentication state and grants explicit runtime
   privileges on those three tables.

See [core identity and tenancy schema](../../docs/database/core-schema.md) for the
enforced invariants and privilege design.

Integration tests require explicit disposable-test opt-in, matching expected database
URLs, and a read-only empty-schema preflight. See the core schema validation section
above for required environment variables. Revisions `0001` through `0003` are Phase 2B;
Phase 2D adds revision `0004`.
