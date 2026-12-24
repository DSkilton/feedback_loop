"""Preview and apply an explicit, cohort-scoped evidence retention policy."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .workflow import CLOSED


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    cohort: str = Field(min_length=1, max_length=40)
    closed_days: int = Field(ge=1, le=36500)
    hold_feedback_ids: list[PositiveInt]
    reference: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")


def process(db: Session, policy: RetentionPolicy, actor: str, approval: str | None = None):
    from .api import User, Feedback, Evidence, Event

    if db.scalar(select(User.role).where(User.id == actor)) != "admin":
        raise ValueError("A designated quality administrator account is required.")
    cutoff = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    cutoff -= timedelta(days=policy.closed_days)
    query = select(Feedback.id, Feedback.version, Feedback.closed_at, Evidence.id, Evidence.created_at, Evidence.digest).join(
        Evidence, Evidence.feedback_id == Feedback.id
    ).where(
        Feedback.cohort_id == policy.cohort, Feedback.status == CLOSED, Feedback.closed_at < cutoff,
        Evidence.created_at < cutoff, Feedback.id.not_in(policy.hold_feedback_ids),
    ).order_by(Feedback.id, Evidence.id)
    if approval is not None:
        query = query.with_for_update(of=Feedback)
    rows = db.execute(query).all()
    target = db.get_bind().url
    location = [target.drivername, target.host, target.port, target.database]
    manifest = [location, actor, policy.model_dump(), cutoff, [tuple(row) for row in rows]]
    token = hashlib.sha256(json.dumps(manifest, default=str, sort_keys=True).encode()).hexdigest()
    counts = Counter(row[0] for row in rows)
    report = {"before_utc": cutoff.date().isoformat(), "threads": len(counts), "attachments": len(rows),
              "reference": policy.reference, "deleted": 0}
    if approval is None:
        return {**report, "preview": token}
    if approval != token:
        raise ValueError("The preview does not match. Review a fresh preview before deleting.")
    if rows:
        removed = db.execute(delete(Evidence).where(Evidence.id.in_([row[3] for row in rows])))
        if removed.rowcount != len(rows):
            raise ValueError("The evidence set changed during deletion.")
        for fid, count in counts.items():
            description = f"Evidence retention {policy.reference} removed {count} attachment(s) after {policy.closed_days} days."
            db.add(Event(feedback_id=fid, actor_id=actor, description=description))
        db.flush()
    return {**report, "deleted": len(rows)}


def run(url, policy, actor, approval):
    if os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local") not in ("local", "staging"):
        raise ValueError("Retention is only available for synthetic local or staging databases.")
    target = make_url(url)
    if target.get_backend_name() == "sqlite":
        if os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local") != "local" or not target.database or target.query or not Path(target.database).is_file():
            raise ValueError("Select an existing synthetic SQLite database.")
    elif target.drivername != "postgresql+psycopg" or target.username != "feedback_retention" or target.query:
        raise ValueError("Use the separate feedback_retention PostgreSQL login.")
    engine = create_engine(target, hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            if engine.dialect.name == "postgresql":
                allowed = db.scalar(text("""
                    SELECT current_user = 'feedback_retention' AND session_user = current_user
                    AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)
                    AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
                    AND NOT has_table_privilege('public.mvp_events', 'UPDATE, DELETE, TRUNCATE')
                    AND NOT has_column_privilege('public.mvp_evidence', 'data', 'SELECT')
                    FROM pg_roles AS r WHERE rolname = current_user
                """))
                if not allowed:
                    raise ValueError("The retention login has unexpected privileges.")
            elif approval is not None:
                db.execute(text("BEGIN IMMEDIATE"))
            return process(db, policy, actor, approval)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Preview or apply a synthetic evidence retention policy.")
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--apply", metavar="PREVIEW_TOKEN")
    args = parser.parse_args()
    os.environ["FEEDBACK_LOOP_SCHEMA_ONLY"] = "1"
    try:
        url = os.environ["FEEDBACK_LOOP_RETENTION_DB_URL"]
        actor = os.environ["FEEDBACK_LOOP_RETENTION_ACTOR"]
        policy = RetentionPolicy.model_validate_json(args.policy.read_text(encoding="utf-8"))
        result = run(url, policy, actor, args.apply)
    except (KeyError, OSError, ValidationError):
        parser.error("Supply a readable policy and explicit retention database and operator settings.")
    except SQLAlchemyError:
        parser.error("Retention failed. Check database access and the audit permissions before trying again.")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
