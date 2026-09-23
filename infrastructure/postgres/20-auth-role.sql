-- Run as commerce_bootstrap (or an explicitly authorized operator) with
-- AUTH_DATABASE_PASSWORD and POSTGRES_DB in the environment. Safe to rerun.
\set ON_ERROR_STOP on
\set ECHO none
\getenv auth_password AUTH_DATABASE_PASSWORD
\getenv database_name POSTGRES_DB

BEGIN;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';
SELECT 1 / CASE WHEN pg_catalog.length(:'auth_password') >= 16 THEN 1 ELSE 0 END;
DO $$
DECLARE existing pg_catalog.pg_roles%ROWTYPE;
BEGIN
    SELECT * INTO existing FROM pg_catalog.pg_roles WHERE rolname = 'commerce_auth';
    IF FOUND AND (NOT existing.rolcanlogin OR existing.rolsuper OR existing.rolcreatedb
        OR existing.rolcreaterole OR existing.rolreplication OR existing.rolbypassrls) THEN
        RAISE EXCEPTION 'commerce_auth has incompatible security attributes';
    END IF;
    IF FOUND AND EXISTS (
        SELECT 1 FROM pg_catalog.pg_auth_members WHERE member = existing.oid
    ) THEN
        RAISE EXCEPTION 'commerce_auth must not inherit another role';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = current_user
          AND rolsuper
    ) THEN
        RAISE EXCEPTION 'An authorized role operator is required';
    END IF;
END $$;
SELECT pg_catalog.format(
    'CREATE ROLE commerce_auth LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
    :'auth_password'
) WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_auth') \gexec
SELECT pg_catalog.format('ALTER ROLE commerce_auth PASSWORD %L', :'auth_password') \gexec
GRANT CONNECT ON DATABASE :"database_name" TO commerce_auth;
GRANT USAGE ON SCHEMA public TO commerce_auth;
COMMIT;
