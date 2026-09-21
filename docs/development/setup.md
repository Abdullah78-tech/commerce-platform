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

## Install dependencies

```shell
pnpm install
uv sync --project backend --all-groups
```

## Run local services

```shell
docker compose up -d
uv run --project backend uvicorn app.main:app --app-dir backend --reload
pnpm frontend:dev
```

The frontend is available at `http://localhost:3000`, the API at `http://localhost:8000`, and the API health endpoint at `http://localhost:8000/api/v1/health`.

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
