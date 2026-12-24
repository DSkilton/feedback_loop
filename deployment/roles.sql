\set ON_ERROR_STOP on
\getenv admin_password POSTGRES_PASSWORD
\getenv migration_password FEEDBACK_LOOP_MIGRATION_PASSWORD
\getenv runtime_password FEEDBACK_LOOP_RUNTIME_PASSWORD

SELECT count(DISTINCT secret) = 3 AND bool_and(secret ~ '^[A-Za-z0-9_-]{32,}$') AS valid_credentials
FROM (VALUES (:'admin_password'), (:'migration_password'), (:'runtime_password')) AS supplied(secret) \gset

\if :valid_credentials
\else
DO $$ BEGIN RAISE EXCEPTION 'Provide three distinct URL-safe staging secrets of at least 32 characters'; END $$;
\endif

BEGIN;
CREATE ROLE feedback_migrator LOGIN PASSWORD :'migration_password';
CREATE ROLE feedback_runtime LOGIN PASSWORD :'runtime_password';
ALTER DATABASE feedback OWNER TO feedback_migrator;
REVOKE ALL ON DATABASE feedback FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
COMMIT;
