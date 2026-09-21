# Database migrations

Alembic migration revisions live in `versions/`. Generate and review each migration before applying it.

Alembic requires `MIGRATION_DATABASE_URL` using `commerce_migration`. It never uses
FastAPI's restricted `DATABASE_URL`; `alembic.ini` contains no fallback URL.
Import every future mapped model in `app/models/__init__.py`; `env.py` imports that
package before reading `Base.metadata`. No business models or migrations exist yet.

See [database roles and initialization](../../docs/database/roles.md) for configuration
and production requirements. Phase 2A validation must not generate or run migrations.
