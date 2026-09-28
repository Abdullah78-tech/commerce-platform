-- Run as commerce_bootstrap (or an explicitly authorized operator) with
-- STOREFRONT_DATABASE_PASSWORD and POSTGRES_DB in the environment. Safe to rerun.
\set ON_ERROR_STOP on
\set ECHO none
\getenv storefront_password STOREFRONT_DATABASE_PASSWORD
\getenv database_name POSTGRES_DB

BEGIN;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';
SELECT 1 / CASE WHEN pg_catalog.length(:'storefront_password') >= 16 THEN 1 ELSE 0 END;
DO $$
DECLARE
    storefront_group pg_catalog.pg_roles%ROWTYPE;
    storefront_login pg_catalog.pg_roles%ROWTYPE;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = current_user AND rolsuper
    ) THEN
        RAISE EXCEPTION 'An authorized role operator is required';
    END IF;

    SELECT * INTO storefront_group
    FROM pg_catalog.pg_roles
    WHERE rolname = 'commerce_storefront';
    IF FOUND AND (storefront_group.rolcanlogin OR storefront_group.rolsuper
        OR storefront_group.rolcreatedb OR storefront_group.rolcreaterole
        OR storefront_group.rolreplication OR storefront_group.rolbypassrls) THEN
        RAISE EXCEPTION 'commerce_storefront has incompatible security attributes';
    END IF;
    IF FOUND AND EXISTS (
        SELECT 1 FROM pg_catalog.pg_auth_members
        WHERE member = storefront_group.oid
    ) THEN
        RAISE EXCEPTION 'commerce_storefront must not inherit another role';
    END IF;

    SELECT * INTO storefront_login
    FROM pg_catalog.pg_roles
    WHERE rolname = 'commerce_storefront_app';
    IF FOUND AND (NOT storefront_login.rolcanlogin OR NOT storefront_login.rolinherit
        OR storefront_login.rolsuper
        OR storefront_login.rolcreatedb OR storefront_login.rolcreaterole
        OR storefront_login.rolreplication OR storefront_login.rolbypassrls) THEN
        RAISE EXCEPTION 'commerce_storefront_app has incompatible security attributes';
    END IF;
    IF FOUND AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        JOIN pg_catalog.pg_roles granted_role ON granted_role.oid = membership.roleid
        WHERE membership.member = storefront_login.oid
          AND granted_role.rolname <> 'commerce_storefront'
    ) THEN
        RAISE EXCEPTION 'commerce_storefront_app has unexpected role membership';
    END IF;
    IF storefront_login.oid IS NOT NULL AND storefront_group.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        WHERE membership.roleid = storefront_group.oid
          AND membership.member = storefront_login.oid
          AND membership.admin_option
    ) THEN
        RAISE EXCEPTION 'commerce_storefront_app must not administer its group role';
    END IF;
    IF storefront_login.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        WHERE membership.roleid = storefront_login.oid
    ) THEN
        RAISE EXCEPTION 'commerce_storefront_app must not have members';
    END IF;
    IF storefront_group.oid IS NOT NULL AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_auth_members membership
        JOIN pg_catalog.pg_roles member_role ON member_role.oid = membership.member
        WHERE membership.roleid = storefront_group.oid
          AND member_role.rolname <> 'commerce_storefront_app'
    ) THEN
        RAISE EXCEPTION 'commerce_storefront has unexpected members';
    END IF;
END $$;
SELECT 'CREATE ROLE commerce_storefront NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_storefront'
) \gexec
SELECT pg_catalog.format(
    'CREATE ROLE commerce_storefront_app LOGIN INHERIT PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
    :'storefront_password'
) WHERE NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_storefront_app'
) \gexec
SELECT pg_catalog.format(
    'ALTER ROLE commerce_storefront_app PASSWORD %L', :'storefront_password'
) \gexec
GRANT commerce_storefront TO commerce_storefront_app;
REVOKE ALL ON DATABASE :"database_name" FROM commerce_storefront_app;
REVOKE ALL ON SCHEMA public FROM commerce_storefront_app;
GRANT CONNECT ON DATABASE :"database_name" TO commerce_storefront;
GRANT USAGE ON SCHEMA public TO commerce_storefront;
COMMIT;
