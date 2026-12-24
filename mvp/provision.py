"""Reconcile explicitly approved pilot accounts against established teaching cohorts."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .entra import PROFILE_FIELDS, effective, fingerprint, read_mapping
from .organisation import OrganisationChange, audit, can_manage_organisation

ACTION = "entra_provision"


def approved_profile(db, person, identity, cohorts):
    binding = fingerprint([identity["tenant_id"], identity["oid"]])
    history = select(OrganisationChange.after_json).where(OrganisationChange.action == ACTION)
    record = db.scalar(history.where(OrganisationChange.subject == person.id).order_by(OrganisationChange.id.desc()).limit(1))
    if "cohorts" not in identity:
        return not record and not db.scalar(history.where(OrganisationChange.after_json.contains(binding)).limit(1))
    if not record or person.name != identity["name"] or set(identity["cohorts"]) != cohorts:
        return False
    profile = {key: identity[key] for key in PROFILE_FIELDS}
    return json.loads(record) == approved_state(binding, profile, True)


def approved_state(binding, profile, active):
    return {"binding": binding, "profile": fingerprint(profile), "active": active}


def reconcile(db: Session, entries, tenant, operator, approval):
    from .api import Cohort, Enrollment, User

    manager = db.get(User, operator)
    if not manager or not can_manage_organisation(manager, False):
        raise ValueError("An explicitly authorised organisation operator is required.")
    today = datetime.now(timezone.utc).date()
    managed = {oid: p for oid, p in entries.items() if "cohorts" in p}
    if not managed:
        raise ValueError("Supply at least one managed learner or tutor profile.")
    ids = [p["user_id"] for p in managed.values()]
    users = {u.id: (u.name, u.role) for u in db.scalars(select(User).where(User.id.in_(ids)))}
    cohorts = {c.id: (c.course_id, c.academic_year, c.name) for c in db.scalars(select(Cohort))}
    current = {key: set() for key in ids}
    roles = {p["user_id"]: p["role"] for p in managed.values()}
    for row in db.scalars(select(Enrollment).where(Enrollment.user_id.in_(ids))):
        if row.member_role != roles[row.user_id]:
            raise ValueError("Existing enrolment role conflict.")
        current[row.user_id].add(row.cohort_id)
    history = select(OrganisationChange).where(OrganisationChange.action == ACTION).order_by(OrganisationChange.id)
    previous, bindings = {}, {}
    for row in db.scalars(history):
        state = json.loads(row.after_json)
        previous[row.subject] = state
        bindings[state["binding"]] = row.subject

    scope = db.get_bind().url
    manifest = [scope.drivername, scope.host, scope.port, scope.database, tenant, operator, today.isoformat(), entries,
                users, cohorts, {key: sorted(values) for key, values in current.items()}, previous]
    token = fingerprint(manifest)
    if approval is not None and approval != token:
        raise ValueError("The approval or database changed. Review a new preview.")
    result = {"new_accounts": 0, "memberships_added": 0, "memberships_removed": 0, "inactive": 0, "changed_profiles": 0}
    for oid, profile in managed.items():
        uid, role, name = profile["user_id"], profile["role"], profile["name"]
        binding = fingerprint([tenant, oid])
        prior = previous.get(uid)
        if (prior and prior["binding"] != binding) or bindings.get(binding, uid) != uid:
            raise ValueError("Existing identity cannot be reassigned.")
        if uid in users and users[uid] != (name, role):
            raise ValueError("Account name or role conflict. Review independently.")
        active = effective(profile, today)
        required = set(profile["cohorts"]) if active else set()
        if required - cohorts.keys():
            raise ValueError("Unknown teaching cohort.")
        added, removed = required - current[uid], current[uid] - required
        create = active and uid not in users
        target = approved_state(binding, profile, active)
        result["inactive"] += int(not active)
        if not create and not added and not removed and prior == target:
            continue
        result["new_accounts"] += int(create)
        result["memberships_added"] += len(added)
        result["memberships_removed"] += len(removed)
        result["changed_profiles"] += 1
        if approval is None:
            continue
        if create:
            db.add(User(id=uid, name=name, role=role))
            db.flush()
        if removed:
            db.execute(delete(Enrollment).where(Enrollment.user_id == uid, Enrollment.cohort_id.in_(removed)))
        db.add_all(Enrollment(user_id=uid, cohort_id=cid, member_role=role) for cid in sorted(added))
        audit(db, operator, ACTION, uid, None, {"previous": prior, "added": len(added), "removed": len(removed)}, target)
    if approval is None:
        result["preview"] = token
    return result


def require_provision_role(db):
    allowed = db.scalar(text("""
        SELECT current_user = 'feedback_provision' AND session_user = current_user
          AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
          AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
          AND NOT has_database_privilege(current_database(), 'CREATE, TEMPORARY')
          AND NOT has_schema_privilege('public', 'CREATE')
          AND NOT EXISTS (
            SELECT 1 FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND (
              has_table_privilege(c.oid, 'TRUNCATE, TRIGGER')
              OR has_any_column_privilege(c.oid, 'UPDATE, REFERENCES')
              OR (c.relname <> 'mvp_enrolments' AND has_table_privilege(c.oid, 'DELETE'))
              OR (c.relname NOT IN ('mvp_users', 'mvp_enrolments', 'mvp_organisation_changes')
                  AND has_any_column_privilege(c.oid, 'INSERT'))
              OR (c.relname NOT IN ('mvp_users', 'mvp_enrolments', 'mvp_organisation_changes', 'mvp_cohorts')
                  AND has_any_column_privilege(c.oid, 'SELECT'))
            )
          )
        FROM pg_roles AS r WHERE rolname = current_user
    """))
    if not allowed:
        raise ValueError("The provisioning login has unexpected privileges.")


def run(url: str, path: Path, tenant: str, operator: str, approval=None):
    mode = os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local")
    if mode not in ("local", "staging"):
        raise ValueError("Provisioning is limited to synthetic pilot environments.")
    target = make_url(url)
    if target.drivername == "sqlite":
        if mode != "local" or not target.database or target.query or not Path(target.database).is_file():
            raise ValueError("An existing SQLite pilot database is required.")
    elif target.drivername != "postgresql+psycopg" or target.username != "feedback_provision" or target.query:
        raise ValueError("Use a dedicated PostgreSQL provisioning account.")
    tenant = str(UUID(tenant))
    engine = create_engine(target, hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            if target.drivername == "sqlite" and approval is not None:
                db.execute(text("BEGIN IMMEDIATE"))
            if target.drivername == "postgresql+psycopg":
                db.execute(text("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"))
                db.execute(text("SET LOCAL search_path TO public"))
                require_provision_role(db)
                if approval is not None:
                    db.execute(text("SELECT pg_advisory_xact_lock(170024)"))
            entries = read_mapping(path)
            result = reconcile(db, entries, tenant, operator, approval)
            if read_mapping(path) != entries:
                raise ValueError("Identity file changed. Review a new preview.")
            return result
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Preview or reconcile a synthetic Entra pilot roster.")
    parser.add_argument("--apply", metavar="PREVIEW_TOKEN")
    args = parser.parse_args()
    os.environ["FEEDBACK_LOOP_SCHEMA_ONLY"] = "1"
    try:
        result = run(os.environ["FEEDBACK_LOOP_PROVISION_DB_URL"], Path(os.environ["FEEDBACK_LOOP_ENTRA_ALLOWLIST_PATH"]),
                     os.environ["FEEDBACK_LOOP_ENTRA_TENANT_ID"], os.environ["FEEDBACK_LOOP_PROVISION_OPERATOR"], args.apply)
    except KeyError:
        parser.error("Missing provisioning settings.")
    except SQLAlchemyError:
        parser.error("Database or transaction error. Check the provisioning account and obtain a fresh preview.")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
