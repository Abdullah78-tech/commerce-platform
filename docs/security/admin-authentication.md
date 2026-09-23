# Administrator authentication

Phase 2D adds administrator authentication without exposing store-management or
catalog routes. Passwords use Argon2id with a unique random salt. The database stores
only password hashes, SHA-256 hashes of opaque session and CSRF tokens, fixed expiry
times, and revocation state. Raw passwords and tokens must never be logged or written
to audit events.

## Initial platform super-admin

After applying the current migrations, an operator with the migration database
configuration creates the first account interactively from `backend/`:

```powershell
.venv/Scripts/python.exe -m scripts.create_initial_super_admin --email admin@example.com
```

The script prompts twice for the password without placing it in command history or an
environment variable. It takes a transaction-scoped advisory lock and refuses to run
if any platform-super-admin assignment exists, including revoked history. User,
credential, platform assignment, and system-scoped audit event commit together. There
is no HTTP bootstrap endpoint.

## Login and sessions

`POST /api/v1/admin/auth/login` accepts an email and password. Responses do not reveal
whether an account exists, is disabled, or is deleted. Argon2 verification also runs
against a dummy hash for unknown accounts. Repeated failures are serialized by a
PostgreSQL advisory lock and limited per normalized-email hash. Five failures within
15 minutes block that identifier for 15 minutes by default; all durations and the
threshold have bounded settings.

Successful login creates a random, fixed-expiry server-side session. Only its hash is
stored. The session cookie is HTTP-only and SameSite Strict. In production both session
and CSRF cookies are Secure. The separate CSRF cookie is readable by the browser so its
value can be sent in `X-CSRF-Token`; the server compares both values to the stored hash
using constant-time comparisons.

Every authenticated `POST`, `PUT`, `PATCH`, or `DELETE` request passes CSRF validation
inside `require_verified_principal`. Safe requests still require a valid session.
Missing, unknown, revoked, or expired sessions return HTTP 401. Disabled or soft-deleted
users are denied and the presented session is revoked. Logout requires CSRF, revokes
the server session, clears both cookies, and returns no reusable credential.

The principal contains only the database user ID resolved from the opaque session.
Browser-supplied user IDs, roles, memberships, and store IDs never establish identity
or permission. Phase 2C continues to reload user, store, platform role, and exact-store
membership state before granting store access.

## Audit and transactions

Initial account creation, successful and failed login, rate limiting, and logout create
identifier-only audit events. Authentication changes and their audit events share the
same request or operator transaction. Failed login responses are returned normally so
the throttle and audit transaction commits; unexpected failures roll it back.

Migration `0004` creates `admin_credentials`, `admin_sessions`, and
`admin_login_throttles`. Migration `0008` adds shared login counters and the separate
`commerce_auth` role grants. Migration `0009` verifies those grants and removes the old
runtime authentication-table privileges. Authentication uses `AUTH_DATABASE_URL`;
authorization and business operations use `DATABASE_URL` and reload current state after
principal resolution. See [Phase 3S-A hardening](phase-3s-a.md) and
[Phase 3S-B privilege contraction](phase-3s-b.md).
