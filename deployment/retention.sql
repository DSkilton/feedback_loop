\set ON_ERROR_STOP on
SELECT current_database() AS database_name \gset

BEGIN;
CREATE ROLE feedback_retention NOLOGIN;
GRANT CONNECT ON DATABASE :"database_name" TO feedback_retention;
GRANT USAGE ON SCHEMA public TO feedback_retention;
GRANT SELECT (id, role) ON mvp_users TO feedback_retention;
GRANT SELECT (id, cohort_id, version, status, closed_at), UPDATE (updated_at) ON mvp_feedback TO feedback_retention;
GRANT SELECT (id, feedback_id, digest, created_at), DELETE ON mvp_evidence TO feedback_retention;
GRANT INSERT, SELECT (id) ON mvp_events TO feedback_retention;
GRANT USAGE ON SEQUENCE mvp_events_id_seq TO feedback_retention;
COMMIT;
