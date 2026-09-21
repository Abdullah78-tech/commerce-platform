-- psql quotes credentials as SQL literals; never interpolate them through a shell.
\set ON_ERROR_STOP on
\set ECHO none
\getenv migration_password MIGRATION_DATABASE_PASSWORD
\getenv runtime_password RUNTIME_DATABASE_PASSWORD
\getenv database_name POSTGRES_DB

BEGIN;
-- Suppress statement logging while setting passwords, including error statements.
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';
CREATE ROLE commerce_migration LOGIN PASSWORD :'migration_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE commerce_runtime LOGIN PASSWORD :'runtime_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER DATABASE :"database_name" OWNER TO commerce_migration;
REVOKE ALL ON DATABASE :"database_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"database_name" TO commerce_runtime;
ALTER SCHEMA public OWNER TO commerce_migration;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO commerce_runtime;
COMMIT;
