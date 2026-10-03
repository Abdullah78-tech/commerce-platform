# PostgreSQL roles and initialization

Development uses the pinned official `postgres:18.6-bookworm` image.

| Role | Purpose | Privileges |
| --- | --- | --- |
| `commerce_bootstrap` | Official image bootstrap and operator maintenance | Cluster superuser; never used by FastAPI or Alembic |
| `commerce_migration` | Reviewed Alembic schema changes | Database and public-schema owner; owns objects it creates; no superuser, role creation, database creation, replication, or BYPASSRLS privileges |
| `commerce_runtime` | Authorization and business queries | LOGIN, database CONNECT, public-schema USAGE, and migration-defined business-table grants; no authentication-table access after migration 0009 |
| `commerce_auth` | Administrator authentication | LOGIN, CONNECT, public-schema USAGE, and the exact authentication grants established by migration 0008 and verified by migration 0009 |
| `commerce_storefront` | Public storefront query boundary | NOLOGIN group, CONNECT, public-schema USAGE, the 25 table SELECT grants from migration 0016, and SELECT on the published-presentation view from migration 0017 |
| `commerce_storefront_app` | Public storefront application connection | LOGIN with membership only in `commerce_storefront`; no direct object grants |
| `commerce_cart` | Anonymous cart and reservation boundary | NOLOGIN group with migration-defined column/table grants, two filtered promotion views, and three reservation functions |
| `commerce_cart_app` | Public cart application connection | LOGIN with membership only in `commerce_cart`; no direct object grants |

Future reviewed migrations must grant the runtime role only the table and sequence
permissions their features need. There are no business tables, blanket default
table grants, or RLS policies in this phase. In particular, runtime does not receive
access to Alembic's version table. Keeping runtime separate from table ownership
and BYPASSRLS prepares it to be subject to future RLS policies. Role separation alone
does not implement store isolation; Phase 2C application checks provide the current
boundary, and future RLS policies will add database-level defense in depth.

## Final application privilege boundary

Migration `0009` removes the obsolete `commerce_runtime` SELECT, INSERT, and UPDATE
grants on `admin_credentials`, `admin_sessions`, and `admin_login_throttles`.
Runtime never receives access to `admin_login_rate_limits`. It retains the grants
defined by earlier migrations for `users`, stores, domains, memberships, platform
assignments, currency configuration, catalog and variant tables. Runtime also retains
SELECT and INSERT on `audit_logs`: authorization and business services reload current
user state and create business audit events through this connection.

Migration `0010` grants runtime SELECT and INSERT on `product_variant_prices` plus
UPDATE only on `amount_minor`, `version`, and `updated_at`. Runtime has no table-level
UPDATE, DELETE, TRUNCATE, sequence privilege, or ownership on that table. Authentication
receives no price-table privilege.

`commerce_auth` has the following final application-table privileges:

| Table | Table privileges | UPDATE columns |
| --- | --- | --- |
| `users` | SELECT | None |
| `admin_credentials` | SELECT | `password_hash`, `password_changed_at` |
| `admin_sessions` | SELECT, INSERT | `last_seen_at`, `revoked_at` |
| `admin_login_throttles` | SELECT, INSERT | `failure_count`, `window_started_at`, `blocked_until`, `updated_at` |
| `admin_login_rate_limits` | SELECT, INSERT | `attempt_count`, `window_started_at`, `expires_at`, `updated_at` |
| `audit_logs` | INSERT | None |

It has no business-table access, DELETE, TRUNCATE, table-level UPDATE, schema CREATE,
database TEMP, object ownership, or role membership. Migration `0009` verifies this
complete replacement privilege set before changing runtime. It also verifies the
legacy runtime grants match migration `0004`, so privilege drift fails atomically.

Deployment order is: provision `commerce_auth`, apply migration `0008`, deploy and
verify the separate authentication engine, then apply migration `0009`. Downgrading
`0009` to `0008` restores only runtime SELECT, INSERT, and UPDATE on the three tables
originally granted by migration `0004`; it does not grant runtime access to the shared
rate-limit table or alter any `commerce_auth` privilege.

Migration `0016` grants `commerce_storefront` SELECT on exactly the tables used by the
public repository: stores and verified domains; currencies, default currency settings,
and price lists; categories, collections, products, descriptions, variants, prices,
taxonomy assignments, options and values; public media assignments; storefront
attribute definitions, choices, assignments, and values; and inventory locations and
levels used to reduce stock to public availability. It grants no access to users,
memberships, platform roles, authentication tables, audit logs, promotions, inventory
history, enabled-currency administration, or selling units. It grants no write, sequence,
function-execution, ownership, CREATE, or TEMP privilege. Migration 0016 also replaces
legacy PUBLIC execution on the four Phase 3D-A catalog guard functions with direct
`commerce_runtime` execution required by deferred write-side variant validation, so
PUBLIC membership cannot bypass that boundary. `commerce_storefront_app` receives this surface
only through its single intended group membership. Downgrading 0016 revokes exactly
these SELECT grants and restores the 0015 table-privilege state; role provisioning and
base CONNECT/USAGE remain operator-managed.

Migration `0018` gives `commerce_cart` table SELECT/INSERT on carts, items,
reservations, and idempotency results; INSERT-only access to cart events; and UPDATE
only on the documented lifecycle columns. Business reads are column-level grants for
the authoritative catalog, default price, currency, media, option, taxonomy, location,
and inventory fields. Promotion definitions and historical scopes remain inaccessible;
the role reads only `cart_active_promotions` and `cart_current_promotion_scopes`
security-barrier views. It can execute only `cart_lock_variant`,
`cart_lock_inventory_levels`, and `cart_adjust_inventory_level`. The functions are
owned by `commerce_migration`, validate store identity internally, use a fixed
`pg_catalog, public` search path, and are not executable by PUBLIC or another
application role. See [Persistent carts and reservations](carts-and-reservations.md)
for the exact lifecycle and operational boundary.

## Credentials and connection URLs

The root `.env.example` describes Compose inputs. Copy it to an untracked `.env`
and replace all six password placeholders with distinct local secrets:

- `POSTGRES_PASSWORD`: bootstrap password (the Compose bootstrap username is fixed).
- `MIGRATION_DATABASE_PASSWORD`: migration-owner password.
- `RUNTIME_DATABASE_PASSWORD`: runtime password.
- `AUTH_DATABASE_PASSWORD`: authentication password.
- `STOREFRONT_DATABASE_PASSWORD`: public storefront application password.
- `CART_DATABASE_PASSWORD`: anonymous cart application password; it must be distinct
  from every other database password.

Copy `backend/.env.example` to untracked `backend/.env`. Set `DATABASE_URL` to the
runtime credentials, `MIGRATION_DATABASE_URL` to the migration credentials,
`AUTH_DATABASE_URL` to the auth credentials, and `STOREFRONT_DATABASE_URL` to
`commerce_storefront_app`. Set `CART_DATABASE_URL` to `commerce_cart_app`, using the
same database and host/port but its distinct password.

Migration `0017` does not grant either storefront role access to
`storefront_configurations`, `storefront_configuration_revisions`, or
`storefront_revision_references`. The group receives SELECT only on the security-barrier
`storefront_published_configurations` view. The view contains the published presentation
document and publication timestamp, never draft pointers, actor identifiers, administrative
versions, or historical references. The login role continues to have no direct object grants.
Percent-encode special characters in URL
user information, including `%`, `@`, `/`, and `#`. Root password inputs are raw
passwords, not URL-encoded values. Environment variables override backend `.env`.
The old `COMMERCE_DATABASE_URL` variable is no longer used.

All URLs must use `postgresql+asyncpg` and their designated role name. The only
supported URL query option is `ssl` (for example `?ssl=require`); other query
options are rejected to prevent connection identity overrides. No connection URL
has an implicit default. Development health checks can run without a database;
database access requires `DATABASE_URL`. Production startup also requires the
authentication and storefront URLs and rejects recognizable placeholder passwords. A
public read requires `STOREFRONT_DATABASE_URL` even outside production; its engine
never falls back to runtime, authentication, cart, or migration credentials. A cart
request likewise requires `CART_DATABASE_URL` and never falls back to another engine.
Alembic always
requires `MIGRATION_DATABASE_URL` and never falls back to the runtime URL or `alembic.ini`.
In production, a supplied migration URL is checked for placeholders too.
Runtime deployments should omit migration credentials; the migration environment
must supply only its owner URL and environment name. Alembic does not load API,
authentication, CORS, host, cookie, or login-limiter settings.
Do not log settings dumps, URLs, environment files, or validation input objects.

## First start and existing data

The official image runs `infrastructure/postgres/10-roles.sql`, then
`infrastructure/postgres/20-auth-role.sql`, and finally
`infrastructure/postgres/30-storefront-role.sql`, and then
`infrastructure/postgres/40-cart-role.sql` only when initializing an empty data
directory. They read passwords with psql `\getenv` and use SQL-literal quoting,
without shell interpolation or password command-line arguments. The first script
creates the migration and runtime roles, transfers database/schema ownership, and
removes PUBLIC database/schema privileges. The second creates `commerce_auth`; the third
creates the storefront group and login and grants the login only its intended membership.
The fourth creates the cart group and login with the same membership-only architecture.
Those scripts grant only database CONNECT and schema USAGE to their respective
application boundary; migrations 0008 and 0016 grant table access. Credentials are not
echoed by any script.
Compose explicitly selects SCRAM authentication for TCP connections, including
loopback connections. Local Unix-socket access inside the container retains the
official image's trusted operator access; Docker access is therefore privileged.

For an existing database, run `infrastructure/postgres/20-auth-role.sql` as
`commerce_bootstrap` with host `psql` before upgrading to 0008. Set `POSTGRES_DB`
and `AUTH_DATABASE_PASSWORD` in the operator environment and let psql prompt for
the bootstrap password:

```powershell
psql -h 127.0.0.1 -U commerce_bootstrap -d $env:POSTGRES_DB -f infrastructure/postgres/20-auth-role.sql
```

Before upgrading an existing database to 0016, provision the storefront roles in the
same way with a distinct `STOREFRONT_DATABASE_PASSWORD`:

```powershell
psql -h 127.0.0.1 -U commerce_bootstrap -d $env:POSTGRES_DB -f infrastructure/postgres/30-storefront-role.sql
```

Before upgrading an existing database to 0018, provision the cart roles with a
distinct `CART_DATABASE_PASSWORD`:

```powershell
psql -h 127.0.0.1 -U commerce_bootstrap -d $env:POSTGRES_DB -f infrastructure/postgres/40-cart-role.sql
```

These idempotent scripts safely quote and suppress password statements, check existing
role flags and memberships, and create or rotate only their named application-role
boundary; they change no application tables. They require a superuser operator
connection. Alembic downgrade removes migration-managed grants but leaves roles and
passwords in place. Review role removal separately. See
[Phase 3S-A hardening](../security/phase-3s-a.md).

Restarting an initialized container does **not** rerun initialization, change
passwords, or reconcile grants. Changing environment values alone does not rotate
existing credentials. An operator must apply reviewed role/password changes to
an existing database. If initialization fails, inspect the failure and preserve
the data directory; restarting may skip initialization after a partial first start.

PostgreSQL 18's official image uses `PGDATA=/var/lib/postgresql/18/docker`; mount
the persistent volume at `/var/lib/postgresql`, not the pre-18 target
`/var/lib/postgresql/data`. This layout is documented in the
[official image documentation](https://github.com/docker-library/docs/blob/master/postgres/README.md).
Changing the image and mount does not upgrade PostgreSQL 17 data. Preserve any
existing volume and use a separately planned, backed-up `pg_upgrade` or dump/restore
procedure. Never delete or replace existing volumes to make initialization run.

The SQL initialization file works with Windows and Linux bind mounts and needs no
shell executable bit. Validate initialization only in a newly created, explicitly
named disposable test volume. Phase 2A does not generate or run Alembic migrations.
