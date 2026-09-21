# PROJECT LANGUAGE

- Use English for every filename, directory, variable, function, class, database table, code comment, API field, test and technical document.
- Customer-facing text must be translation-ready.
- Use UTF-8 encoding.

# ARCHITECTURE

- This is a professional monorepo.
- Keep Next.js and React code inside frontend/.
- Keep FastAPI code inside backend/.
- Keep background workers inside worker/.
- Keep deployment configuration inside infrastructure/.
- Keep architectural documentation inside docs/.
- Do not duplicate business logic.
- Use a modular-monolith architecture initially.
- Do not introduce microservices without a documented requirement.

# FRONTEND

- Use Next.js App Router, React and TypeScript.
- Enable TypeScript strict mode.
- Use Server Components by default.
- Use Client Components only when browser interaction requires them.
- Use accessible semantic HTML.
- Create responsive layouts.
- Keep API calls in dedicated service modules.
- Use ESLint and Prettier.
- Use Vitest for unit tests and Playwright for end-to-end tests.

# BACKEND

- Use FastAPI.
- Follow PEP 8.
- Use modern Python type hints.
- Use Pydantic for request and response validation.
- Use SQLAlchemy 2 asynchronous patterns.
- Use Alembic for database migrations.
- Separate routes, schemas, models, repositories and services.
- API routes must not contain complex business logic.
- Use Ruff for formatting and linting.
- Use Pytest for tests.

# DATABASE

- Use PostgreSQL.
- Use UUID or ULID primary identifiers.
- Use timezone-aware UTC timestamps.
- Use NUMERIC/Decimal for money, never float.
- Apply foreign keys, indexes and database constraints.
- Every store-owned record must include store_id.
- Prevent cross-store data access.

# SECURITY

- Never place real passwords, tokens, credentials or secrets in source code.
- Provide only .env.example files with placeholder values.
- Validate all external input.
- Enforce permissions in FastAPI, never only in the frontend.
- Use secure password hashing.
- Protect the platform-super-admin role.
- Do not log passwords, tokens or payment credentials.

# QUALITY

- Make focused and reviewable changes.
- Do not add unnecessary dependencies.
- Run formatting, linting and tests after changes.
- Never claim tests passed unless they were actually run.
- Report all changed files, commands and unresolved errors.
- Do not delete existing user work without explicit approval.
