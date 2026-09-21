# Commerce Platform

A professional multi-store e-commerce platform foundation. One modular codebase will support visually distinct storefronts while preserving strict store data isolation. Business features are intentionally outside this initial foundation.

## Repository structure

- `frontend/` — Next.js App Router storefront and administration user interface
- `backend/` — FastAPI modular monolith and database access layer
- `worker/` — package reserved for background job processes
- `infrastructure/` — deployment and infrastructure configuration
- `docs/` — architecture, development, security, and database documentation
- `scripts/` — repository automation scripts
- `tests/e2e/` — cross-application Playwright tests
- `.github/workflows/` — continuous integration workflows

## Prerequisites

- Node.js 22 or newer
- pnpm 12 or newer
- Python 3.12 or newer
- uv 0.12 or newer
- Docker with Docker Compose for local PostgreSQL and Valkey services

## Local setup

1. Copy `.env.example` to `.env` and replace every placeholder used for local services.
2. Copy `backend/.env.example` to `backend/.env` and set separate runtime and migration database URLs, following [database roles and initialization](docs/database/roles.md).
3. Copy `frontend/.env.example` to `frontend/.env.local`.
4. Install JavaScript dependencies with `pnpm install`.
5. Install backend dependencies with `uv sync --project backend --all-groups`.
6. Start PostgreSQL and Valkey with `docker compose up -d`.

Only example environment files belong in version control. Never commit populated environment files or secrets.

## Development commands

Start the frontend:

```shell
pnpm frontend:dev
```

Start the backend from the repository root:

```shell
uv run --project backend uvicorn app.main:app --app-dir backend --reload
```

Stop local services:

```shell
docker compose down
```

## Tests

```shell
uv run --project backend pytest backend/tests
pnpm frontend:test
pnpm e2e:check
pnpm e2e
```

`pnpm e2e:check` validates Playwright configuration and test discovery without starting a browser. Playwright browser binaries are installed separately when full end-to-end tests are needed:

```shell
pnpm exec playwright install
```

## Formatting and linting

```shell
uv run --project backend ruff format --config backend/pyproject.toml backend worker
uv run --project backend ruff check --config backend/pyproject.toml backend worker
pnpm frontend:format
pnpm frontend:format:check
pnpm frontend:lint
pnpm frontend:typecheck
```

See `docs/development/setup.md` for detailed setup and validation guidance.
