-- Run as commerce_bootstrap with CART_DATABASE_PASSWORD and POSTGRES_DB.
-- The NOLOGIN group receives object privileges; the LOGIN role only inherits it.
\set ON_ERROR_STOP on
\set ECHO none
\getenv cart_password CART_DATABASE_PASSWORD
\getenv migration_password MIGRATION_DATABASE_PASSWORD
\getenv runtime_password RUNTIME_DATABASE_PASSWORD
\getenv auth_password AUTH_DATABASE_PASSWORD
\getenv storefront_password STOREFRONT_DATABASE_PASSWORD
\getenv database_name POSTGRES_DB

BEGIN;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';
SELECT 1 / CASE WHEN pg_catalog.length(:'cart_password') >= 16 THEN 1 ELSE 0 END;
SELECT 1 / CASE WHEN :'cart_password' NOT IN (
    :'migration_password', :'runtime_password', :'auth_password', :'storefront_password'
) THEN 1 ELSE 0 END;
DO $$
DECLARE
    cart_group pg_catalog.pg_roles%ROWTYPE;
    cart_login pg_catalog.pg_roles%ROWTYPE;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = current_user AND rolsuper
    ) THEN
        RAISE EXCEPTION 'An authorized role operator is required';
    END IF;
    SELECT * INTO cart_group FROM pg_catalog.pg_roles WHERE rolname = 'commerce_cart';
    IF FOUND AND (cart_group.rolcanlogin OR cart_group.rolsuper OR cart_group.rolcreatedb
        OR cart_group.rolcreaterole OR cart_group.rolreplication
        OR cart_group.rolbypassrls) THEN
        RAISE EXCEPTION 'commerce_cart has incompatible security attributes';
    END IF;
    IF FOUND AND EXISTS (
        SELECT 1 FROM pg_catalog.pg_auth_members WHERE member = cart_group.oid
    ) THEN
        RAISE EXCEPTION 'commerce_cart must not inherit another role';
    END IF;
    SELECT * INTO cart_login FROM pg_catalog.pg_roles WHERE rolname = 'commerce_cart_app';
    IF FOUND AND (NOT cart_login.rolcanlogin OR NOT cart_login.rolinherit
        OR cart_login.rolsuper OR cart_login.rolcreatedb OR cart_login.rolcreaterole
        OR cart_login.rolreplication OR cart_login.rolbypassrls) THEN
        RAISE EXCEPTION 'commerce_cart_app has incompatible security attributes';
    END IF;
    IF FOUND AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        JOIN pg_catalog.pg_roles granted_role ON granted_role.oid = membership.roleid
        WHERE membership.member = cart_login.oid
          AND granted_role.rolname <> 'commerce_cart'
    ) THEN
        RAISE EXCEPTION 'commerce_cart_app has unexpected role membership';
    END IF;
    IF cart_login.oid IS NOT NULL AND cart_group.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        WHERE membership.roleid = cart_group.oid
          AND membership.member = cart_login.oid
          AND membership.admin_option
    ) THEN
        RAISE EXCEPTION 'commerce_cart_app must not administer its group role';
    END IF;
    IF cart_login.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        WHERE membership.roleid = cart_login.oid
    ) THEN
        RAISE EXCEPTION 'commerce_cart_app must not have members';
    END IF;
    IF cart_group.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        JOIN pg_catalog.pg_roles member_role ON member_role.oid = membership.member
        WHERE membership.roleid = cart_group.oid
          AND member_role.rolname <> 'commerce_cart_app'
    ) THEN
        RAISE EXCEPTION 'commerce_cart has unexpected members';
    END IF;
END $$;
SELECT 'CREATE ROLE commerce_cart NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
       'NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_cart') \gexec
SELECT pg_catalog.format(
    'CREATE ROLE commerce_cart_app LOGIN PASSWORD %L INHERIT NOSUPERUSER NOCREATEDB '
    'NOCREATEROLE NOREPLICATION NOBYPASSRLS', :'cart_password'
) WHERE NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_cart_app'
) \gexec
SELECT pg_catalog.format('ALTER ROLE commerce_cart_app PASSWORD %L', :'cart_password') \gexec
GRANT commerce_cart TO commerce_cart_app;
ALTER ROLE commerce_cart_app SET statement_timeout = '10s';
ALTER ROLE commerce_cart_app SET lock_timeout = '5s';
ALTER ROLE commerce_cart_app SET idle_in_transaction_session_timeout = '15s';
REVOKE ALL ON DATABASE :"database_name" FROM commerce_cart_app;
REVOKE ALL ON SCHEMA public FROM commerce_cart_app;
GRANT CONNECT ON DATABASE :"database_name" TO commerce_cart;
GRANT USAGE ON SCHEMA public TO commerce_cart;
COMMIT;
