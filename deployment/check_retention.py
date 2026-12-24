"""Run only on the isolated PostgreSQL schema test service."""
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from deployment.fixture import seed
from mvp.api import Event, Evidence, Feedback, User
from mvp.deployment import require_schema
from mvp.retention import RetentionPolicy, run


def check():
    runtime = make_url(os.environ["FEEDBACK_LOOP_DB_URL"])
    if os.getenv("GITHUB_ACTIONS") != "true" or runtime.host != "127.0.0.1" or runtime.database != "feedback":
        raise RuntimeError("Use only the local schema test service.")
    engine = create_engine(runtime)
    require_schema(engine)
    with Session(engine) as db, db.begin():
        seed(db)
        db.add(User(id="test-admin", name="Synthetic operator", role="admin"))
        thread = db.scalars(select(Feedback)).one()
        old = datetime.now(timezone.utc) - timedelta(days=70)
        thread.closed_at = old
        db.add(Evidence(feedback_id=thread.id, author_id=thread.learner_id, digest="test", data=b"old synthetic",
                        filename="old.txt", media_type="text/plain", created_at=old))

    operator = os.environ["FEEDBACK_LOOP_RETENTION_DB_URL"]
    policy = RetentionPolicy(cohort="drill", closed_days=30, hold_feedback_ids=[], reference="CI-47")
    preview = run(operator, policy, "test-admin", None)
    if preview["attachments"] != 1 or preview["deleted"] != 0:
        raise RuntimeError("Unexpected retention preview.")
    applied = run(operator, policy, "test-admin", preview["preview"])
    with Session(engine) as db:
        if applied["deleted"] != 1 or db.scalars(select(Evidence.filename)).one() != "results.txt":
            raise RuntimeError("The retained evidence does not match the preview.")
        if not db.scalar(select(Event.id).where(Event.actor_id == "test-admin")):
            raise RuntimeError("Audit event missing.")
    print("PASS. Retention login removed only the expired sample and recorded an audit event.")


if __name__ == "__main__":
    check()
