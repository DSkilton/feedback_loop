import os

from sqlalchemy import inspect,text
from sqlalchemy.engine import make_url

SCHEMA_REVISION="20261222_initial"


def validate_deployment(url,demo,mode):
    deployment=os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE","local")
    if deployment not in ("local","staging"):
        raise RuntimeError("Only local or non-production staging deployments are approved.")
    if deployment=="staging":
        if demo or mode!="disabled":
            raise RuntimeError("Staging prohibits demo identities and live authentication pending institutional approval.")
        if make_url(url).get_backend_name()!="postgresql":
            raise RuntimeError("Staging requires PostgreSQL and reviewed initial migration.")
    return deployment


def require_runtime_role(conn):
    limited = conn.scalar(text("""
        SELECT current_user = 'feedback_runtime' AND session_user = current_user
          AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
          AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
          AND NOT has_database_privilege(current_database(), 'CREATE, TEMPORARY')
          AND NOT has_schema_privilege('public', 'CREATE')
          AND NOT has_table_privilege('public.alembic_version', 'INSERT, UPDATE, DELETE, TRUNCATE')
          AND NOT has_table_privilege('public.mvp_domain_events', 'UPDATE, DELETE, TRUNCATE')
          AND NOT has_table_privilege('public.mvp_events', 'UPDATE, DELETE, TRUNCATE')
          AND NOT has_table_privilege('public.mvp_evidence', 'UPDATE, DELETE, TRUNCATE')
          AND has_table_privilege('public.mvp_feedback', 'UPDATE')
        FROM pg_roles AS r WHERE rolname = current_user
    """))
    if not limited:
        raise RuntimeError("Staging requires the restricted feedback_runtime login and reviewed grants.")


def require_schema(engine):
    with engine.connect() as conn:
        if not inspect(conn).has_table("alembic_version"):
            raise RuntimeError("Staging schema missing; run the reviewed migration first.")
        revision=conn.execute(text("select version_num from alembic_version")).scalar_one_or_none()
        if revision!=SCHEMA_REVISION:
            raise RuntimeError("Staging schema revision differs from application; review migration before startup.")
        if conn.dialect.name == "postgresql":
            require_runtime_role(conn)
