# Development setup

## Prerequisites

Install Node.js, pnpm, Python, uv, Docker, and Docker Compose at the versions listed in the root README or newer compatible versions.

## Environment configuration

Copy each tracked example file and replace placeholder values locally:

```shell
Copy-Item .env.example .env
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env.local
```

Never commit the populated files.

Set all six root database passwords and five backend URLs as described in
[database roles and initialization](../database/roles.md). Administrative FastAPI paths
use `DATABASE_URL` with `commerce_runtime`, authentication uses `AUTH_DATABASE_URL`, and
public storefront reads use the fail-closed `STOREFRONT_DATABASE_URL` with
`commerce_storefront_app`, and public cart operations use the fail-closed
`CART_DATABASE_URL` with `commerce_cart_app`; Alembic uses
`MIGRATION_DATABASE_URL` with `commerce_migration`.
Set `COMMERCE_LOGIN_LIMIT_HMAC_KEY` to a distinct random secret.
Initialization only runs on a new data directory. Preserve existing database volumes;
changing to the PostgreSQL 18 image and volume target is not an in-place data upgrade.

## Install dependencies

```shell
pnpm install
uv sync --project backend --all-groups
```

## Run local services

```shell
docker compose up -d
uv run --project backend uvicorn app.main:app --app-dir backend --reload --no-proxy-headers
pnpm frontend:dev
```

The frontend is available at `http://localhost:3000`, the API at `http://localhost:8000`, and the API health endpoint at `http://localhost:8000/api/v1/health`.
Compose is development-only. PostgreSQL binds to loopback; Valkey has no host port.

## Validation

```shell
uv run --project backend ruff format --check --config backend/pyproject.toml backend worker
uv run --project backend ruff check --config backend/pyproject.toml backend worker
uv run --project backend pytest backend/tests
pnpm frontend:format:check
pnpm frontend:lint
pnpm frontend:typecheck
pnpm frontend:test
pnpm frontend:build
pnpm e2e:check
docker compose --env-file .env.example config
```
