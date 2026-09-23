# Phase 3S-A authentication hardening

This expansion added `commerce_auth` without removing any `commerce_runtime` grants.
Migration `0009` subsequently completes the privilege contraction described in
[Phase 3S-B](phase-3s-b.md).
`commerce_auth` is a LOGIN role with no superuser, database creation, role creation,
replication, or BYPASSRLS privilege. Migration 0008 grants SELECT on `users` and
`admin_credentials`; UPDATE only on `admin_credentials.password_hash` and
`password_changed_at`; SELECT, INSERT, and limited counter/session UPDATE on the
authentication tables; and INSERT on `audit_logs`. It has no store, catalog,
membership, or platform-assignment access. A leaked auth credential can still
change password hashes. Keep it distinct from the runtime and migration secrets.

FastAPI uses `DATABASE_URL` for store authorization and business transactions and
`AUTH_DATABASE_URL` for login, logout, session validation, email throttling, and
authentication audit events. Both engines have bounded pools. They do not share an
atomic transaction. The attended initial-super-admin script uses
`MIGRATION_DATABASE_URL`, takes its existing advisory lock, and prompts for a
password without exposing it in arguments or logs.

The new environment values are `AUTH_DATABASE_URL`, `AUTH_DATABASE_PASSWORD` for
PostgreSQL provisioning, `COMMERCE_LOGIN_LIMIT_HMAC_KEY`,
`COMMERCE_TRUSTED_HOSTS`, `COMMERCE_TRUSTED_PROXY_ADDRESSES`,
`COMMERCE_REQUEST_BODY_MAX_BYTES`, `COMMERCE_AUTH_BODY_MAX_BYTES`, and the three
`COMMERCE_LOGIN_*_MAX` threshold settings. Production rejects debug mode,
wildcard or missing trusted hosts, unsafe CORS origins, placeholder credentials
and HMAC keys, or insecure administrator cookies. Migration credentials should not
be present in the API process.

Login retains the five-failure per-email throttle and adds shared PostgreSQL
limits of 20 client attempts per five minutes, 100 per hour, and 600 globally per
minute. A client IP is stored only as an HMAC-SHA-256 digest. Limit responses are
429 with integer `Retry-After` and `Cache-Control: no-store`; storage failures
return 503. Repeated client/global denials do not write audit events. Expired
windows reset on reuse. Schedule `python -m scripts.prune_login_rate_limits` with
only `MIGRATION_DATABASE_URL` to remove rows older than one day; the auth role has
no DELETE grant. Password input is 1–1024 characters, auth route
bodies are capped at 8 KiB, and all request bodies at 1 MiB. Excess returns 413.

The application uses the direct peer IP unless it is explicitly listed in
`COMMERCE_TRUSTED_PROXY_ADDRESSES`. A trusted proxy must replace incoming
`X-Forwarded-For` with exactly one IP literal. Multiple values, lists, malformed
values, or a simultaneous `Forwarded` header are rejected. Always run Uvicorn
with `--no-proxy-headers`; otherwise its built-in handling can rewrite the peer
before application validation. TLS redirect and HSTS remain reverse-proxy duties.

The root `compose.yaml` is development-only. PostgreSQL is bound to 127.0.0.1;
Valkey has no host port, while containers keep their Compose network access.
No local TLS is added. Existing PostgreSQL volumes do not rerun init scripts.
Before migration 0008 on an existing installation, follow the attended
`20-auth-role.sql` provisioning procedure in `docs/database/roles.md`.
