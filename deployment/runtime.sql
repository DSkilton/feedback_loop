\set ON_ERROR_STOP on
SELECT current_database() AS database_name \gset

BEGIN;
REVOKE ALL ON DATABASE :"database_name" FROM PUBLIC, feedback_runtime;
REVOKE ALL ON SCHEMA public FROM PUBLIC, feedback_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, feedback_runtime;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, feedback_runtime;

GRANT CONNECT ON DATABASE :"database_name" TO feedback_runtime;
GRANT USAGE ON SCHEMA public TO feedback_runtime;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO feedback_runtime;
GRANT SELECT ON alembic_version TO feedback_runtime;

GRANT SELECT, INSERT ON
    mvp_assignment_iv_events, mvp_assignment_revisions, mvp_assignments, mvp_cohort_assignments,
    mvp_cohorts, mvp_comments, mvp_courses, mvp_criteria, mvp_departments, mvp_document_receipts,
    mvp_domain_events, mvp_enrolments, mvp_events, mvp_evidence, mvp_faculties, mvp_feedback_reviews,
    mvp_feedback_submissions, mvp_organisation_changes, mvp_report_maintenance_audit,
    mvp_report_projection_state, mvp_target_links, mvp_target_reviews, mvp_teams_handoffs, mvp_users
TO feedback_runtime;

GRANT SELECT, INSERT, UPDATE ON
    mvp_assignment_iv_notices, mvp_assignment_verification, mvp_feedback, mvp_improvement_targets,
    mvp_moderation, mvp_notification_preferences, mvp_notifications, mvp_teams_activity_delivery,
    mvp_teams_activity_preferences, mvp_teams_feedback_publications
TO feedback_runtime;

GRANT SELECT, INSERT, DELETE ON
    mvp_course_coordinators, mvp_course_departments, mvp_department_responsibilities
TO feedback_runtime;

GRANT SELECT, INSERT, UPDATE, DELETE ON mvp_report_counters, mvp_verified_teams_submissions TO feedback_runtime;
COMMIT;
