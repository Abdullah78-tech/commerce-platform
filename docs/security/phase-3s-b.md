# Phase 3S-B authentication privilege contraction

Migration `0009` completes the database boundary introduced in Phase 3S-A. Login,
logout, session validation, password verification and rehashing, email throttles,
client/global rate counters, and authentication audit events use `commerce_auth` through
`AUTH_DATABASE_URL`. Principal resolution starts on that connection. Store and platform
authorization then reload current user, store, membership, and platform-role state with
`commerce_runtime` through `DATABASE_URL`.

Before revoking anything, migration `0009` verifies that `commerce_auth` exists with its
non-privileged role flags, has CONNECT and schema USAGE without TEMP or schema CREATE,
owns no database object, inherits no role, and has exactly the table and column grants
established by migration `0008`. It also verifies the legacy runtime authentication
grants match migration `0004`. Any missing or additional privilege aborts the migration
transaction before revocation.

The migration revokes runtime SELECT, INSERT, and UPDATE on `admin_credentials`,
`admin_sessions`, and `admin_login_throttles`. Runtime never had access to
`admin_login_rate_limits`. Runtime keeps `users` access because current account state is
part of every authorization decision. It keeps stores, memberships, platform roles,
currency, catalog, and variant privileges for business operations. It keeps SELECT and
INSERT on `audit_logs` because authorization and business mutations record and inspect
their audit history through the runtime transaction.

Deploy in this order:

1. Provision `commerce_auth` with `infrastructure/postgres/20-auth-role.sql`.
2. Apply migration `0008` and deploy the Phase 3S-A separate-engine application.
3. Verify login, logout, session validation, throttling, and authorization in production.
4. Apply migration `0009` to contract runtime privileges.

Downgrading from `0009` to `0008` restores only SELECT, INSERT, and UPDATE on the three
authentication tables granted by migration `0004`. It does not change `commerce_auth`,
grant runtime access to `admin_login_rate_limits`, change ownership, or add role
membership. A downgrade temporarily re-expands credential and session exposure and
should be followed by a reviewed redeployment or prompt re-upgrade.

Database role separation still does not provide row-level store isolation. Store-scoped
application authorization remains mandatory, and PostgreSQL RLS remains deferred.
