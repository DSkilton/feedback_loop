"""Synthetic recovery fixture for the isolated staging Compose project."""
import hashlib
import json
import os
import sys

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

if os.getenv("FEEDBACK_LOOP_SCHEMA_ONLY") != "1":
    raise SystemExit("Recovery checks require schema-only imports.")

from mvp import api
from mvp.deployment import SCHEMA_REVISION, require_schema, validate_deployment
from mvp.reporting import AggregateReportReadModel, ReportCounter, ReportProjectionState

TUTOR, LEARNER = "tutor-1", "learner-1"
EVIDENCE = b"Boundary tests: 0 accepted, -1 rejected.\r\n"
HISTORY = [
    (TUTOR, None, api.ACTION_REQUIRED, False),
    (LEARNER, api.ACTION_REQUIRED, api.IN_PROGRESS, False),
    (LEARNER, api.IN_PROGRESS, api.READY_FOR_REVIEW, False),
    (TUTOR, api.READY_FOR_REVIEW, api.CLOSED, True),
]


def drill_url(action):
    url = make_url(os.environ["FEEDBACK_LOOP_DB_URL"])
    databases = {"seed": {"feedback"}, "verify": {"feedback", "feedback_restored"}}
    if url.database not in databases.get(action, set()) or url.query:
        raise RuntimeError("Unexpected recovery action or database.")
    if (url.drivername, url.username, url.host, url.port) != ("postgresql+psycopg", "feedback_runtime", "postgres", 5432):
        raise RuntimeError("Recovery checks require the isolated Compose database.")
    mode = validate_deployment(url, os.getenv("FEEDBACK_LOOP_DEMO_MODE") != "0", os.getenv("FEEDBACK_LOOP_AUTH_MODE"))
    if mode != "staging":
        raise RuntimeError("Recovery checks require staging.")
    return url


def seed(db):
    if any(db.scalar(select(1).select_from(table).limit(1)) for table in api.Base.metadata.tables.values()):
        raise RuntimeError("Refusing to seed a non-empty database.")
    db.add_all([
        api.User(id=TUTOR, name="Synthetic tutor", role="tutor"),
        api.User(id=LEARNER, name="Synthetic learner", role="learner"),
        api.Course(id="computing", title="Synthetic computing course"),
        api.Assignment(id="tests", title="Boundary tests", module="Programming"),
    ])
    db.flush()
    db.add(api.Cohort(id="drill", course_id="computing", name="Synthetic cohort", academic_year="2026/27"))
    db.flush()
    db.add_all([
        api.Enrollment(cohort_id="drill", user_id=TUTOR, member_role="tutor"),
        api.Enrollment(cohort_id="drill", user_id=LEARNER, member_role="learner"),
        api.CohortAssignment(cohort_id="drill", assignment_id="tests"),
    ])
    feedback = api.Feedback(assignment_id="tests", cohort_id="drill", learner_id=LEARNER, tutor_id=TUTOR,
                            feedback_text="Your validation works for positive inputs.", next_step="Test zero and negative inputs.",
                            focus_tag="Testing", teams_reference="Synthetic handoff", status=api.CLOSED,
                            closed_at=api.utcnow(), version=len(HISTORY))
    db.add(feedback)
    db.flush()
    fid = feedback.id
    db.add(api.TeamsHandoff(feedback_id=fid, learner_id=LEARNER, teams_reference=feedback.teams_reference, confirmed_by=TUTOR))
    db.add(api.Note(feedback_id=fid, author_id=LEARNER, body="I tested both boundary cases."))
    db.add(api.Evidence(feedback_id=fid, author_id=LEARNER, filename="results.txt", media_type="text/plain",
                        digest=hashlib.sha256(EVIDENCE).hexdigest(), data=EVIDENCE))
    db.add(api.FeedbackReview(feedback_id=fid, tutor_id=TUTOR, judgement="good", decision_note="Both boundary cases pass."))
    for actor, previous, status, approved in HISTORY:
        kind = api.FEEDBACK_CREATED if previous is None else api.FEEDBACK_STATUS_CHANGED
        api.audit_feedback_change(db, api.FeedbackChanged(kind, fid, actor, previous, status, True, feedback.focus_tag, approved))
    db.flush()
    AggregateReportReadModel().ensure_initialized(db, api.Feedback)


def verify(db):
    feedback = db.scalars(select(api.Feedback)).one()
    evidence = db.scalars(select(api.Evidence)).one()
    if evidence.author_id != feedback.learner_id or evidence.feedback_id != feedback.id:
        raise RuntimeError("Evidence ownership mismatch.")
    if evidence.data != EVIDENCE or evidence.digest != hashlib.sha256(evidence.data).hexdigest():
        raise RuntimeError("Evidence content mismatch.")
    events = db.scalars(select(api.StructuredFeedbackEvent).order_by(api.StructuredFeedbackEvent.id))
    history = [(e.actor_id, e.previous_status, e.status, e.tutor_approved) for e in events]
    if feedback.status != api.CLOSED or feedback.version != len(HISTORY) or history != HISTORY:
        raise RuntimeError("Feedback history mismatch.")
    counters = dict(db.execute(select(ReportCounter.key, ReportCounter.value)).all())
    if not db.get(ReportProjectionState, "aggregate-v1") or counters != AggregateReportReadModel().expected_counters(db, api.Feedback):
        raise RuntimeError("Reporting projection mismatch.")


def snapshot(db):
    rows = {}
    for table in api.Base.metadata.tables.values():
        result = db.execute(select(table).order_by(*table.primary_key.columns))
        rows[table.name] = [tuple(row) for row in result]
    sequences = db.execute(text("SELECT sequencename, last_value FROM pg_sequences WHERE schemaname = 'public' ORDER BY sequencename"))
    state = [tuple(row) for row in sequences]
    content = json.dumps([rows, state], sort_keys=True, default=str).encode()
    return {"version": SCHEMA_REVISION, "counts": {name: len(items) for name, items in rows.items() if items},
            "sequences": len(state), "digest": hashlib.sha256(content).hexdigest()}


def check_permissions(engine):
    denied = [
        "CREATE TABLE public.forbidden_probe (id integer)",
        "UPDATE alembic_version SET version_num = version_num WHERE false",
        "DELETE FROM mvp_domain_events WHERE false",
        "UPDATE mvp_events SET description = description WHERE false",
        "DELETE FROM mvp_evidence WHERE false",
    ]
    with engine.connect() as conn:
        conn.execute(text("UPDATE mvp_feedback SET version = version WHERE false"))
        for statement in denied:
            try:
                with conn.begin_nested():
                    conn.execute(text(statement))
            except DBAPIError as error:
                if error.orig.sqlstate != "42501":
                    raise
            else:
                raise RuntimeError(f"Unexpected runtime privilege for {statement}")


def main(action):
    url = drill_url(action)
    engine = create_engine(url, hide_parameters=True)
    require_schema(engine)
    check_permissions(engine)
    with Session(engine) as db, db.begin():
        if action == "verify":
            db.execute(text("SET TRANSACTION READ ONLY"))
        database = db.scalar(text("SELECT current_database()"))
        if database != url.database or set(inspect(db.connection()).get_table_names()) != set(api.Base.metadata.tables) | {"alembic_version"}:
            raise RuntimeError("Unexpected database or schema.")
        if action == "seed":
            seed(db)
        verify(db)
        report = snapshot(db)
    print(json.dumps({"database": database, **report}, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1])
