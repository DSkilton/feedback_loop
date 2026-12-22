from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .base import Base
from .organisation import CourseCoordinator
from .notifications import preferences

DRAFT = "draft"
AWAITING = "awaiting_iv"
AMENDMENTS = "amendments_required"
APPROVED = "approved"
RELEASED = "released"


def now():
    return datetime.now(timezone.utc)


class Verification(Base):
    __tablename__ = "mvp_assignment_verification"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    cohort_id: Mapped[str] = mapped_column(ForeignKey("mvp_cohorts.id"), index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"), index=True)
    verifier_id: Mapped[str | None] = mapped_column(ForeignKey("mvp_users.id"))
    status: Mapped[str] = mapped_column(String(24), default=DRAFT)
    version: Mapped[int] = mapped_column(Integer, default=1)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    approved_revision: Mapped[int | None] = mapped_column(Integer)
    review_due: Mapped[date | None] = mapped_column(Date)
    released_at: Mapped[datetime | None] = mapped_column(DateTime)


class AssignmentRevision(Base):
    __tablename__ = "mvp_assignment_revisions"
    verification_id: Mapped[str] = mapped_column(ForeignKey("mvp_assignment_verification.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    module: Mapped[str] = mapped_column(String(100))
    brief: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class VerificationEvent(Base):
    __tablename__ = "mvp_assignment_iv_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    verification_id: Mapped[str] = mapped_column(ForeignKey("mvp_assignment_verification.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"))
    action: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class VerificationNotice(Base):
    __tablename__ = "mvp_assignment_iv_notices"
    __table_args__ = (UniqueConstraint("recipient_id", "source_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    verification_id: Mapped[str] = mapped_column(ForeignKey("mvp_assignment_verification.id"), index=True)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"), index=True)
    source_key: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    module: str = Field(min_length=1, max_length=100)
    brief: str = Field(min_length=1, max_length=20000)

    @field_validator("title", "module", "brief")
    @classmethod
    def clean(cls, value):
        if not value.strip():
            raise ValueError("Assignment content is required.")
        return value.strip()


class NewDraft(Content):
    cohort_id: str


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class EditDraft(Content, Version):
    pass


class Submission(Version):
    verifier_id: str
    review_due: date


class Decision(Version):
    decision: Literal["approved", "amendments_required"]
    note: str = Field(min_length=5, max_length=4000)

    @field_validator("note")
    @classmethod
    def clean(cls, value):
        if len(value.strip()) < 5:
            raise ValueError("Record a meaningful review decision.")
        return value.strip()


class VerificationPolicy:
    def __init__(self, User, Cohort, Enrollment):
        self.User, self.Cohort, self.Enrollment = User, Cohort, Enrollment

    def member(self, db, person_id, cohort_id, role):
        return bool(db.scalar(select(self.Enrollment.id).where(self.Enrollment.user_id == person_id,
            self.Enrollment.cohort_id == cohort_id, self.Enrollment.member_role == role)))

    def author(self, db, row, person):
        return person.role == "tutor" and person.id == row.author_id and self.member(db, person.id, row.cohort_id, "tutor")

    def candidates(self, db, row):
        cohort = db.get(self.Cohort, row.cohort_id)
        if cohort is None:
            return []
        primary = db.get(CourseCoordinator, (cohort.course_id, cohort.academic_year))
        if primary is None:
            return []

        def independent(staff_id):
            user = db.get(self.User, staff_id)
            return user and user.role == "tutor" and staff_id != row.author_id and not self.member(db, staff_id, row.cohort_id, "tutor")

        if independent(primary.staff_id):
            return [primary.staff_id]
        staff = db.scalars(select(CourseCoordinator.staff_id).where(CourseCoordinator.academic_year == cohort.academic_year)).all()
        return sorted({staff_id for staff_id in staff if independent(staff_id)})

    def verifier(self, db, row, person):
        return person.role == "tutor" and row.verifier_id == person.id and person.id in self.candidates(db, row)

    def learner(self, db, row, person):
        return row.status == RELEASED and person.role == "learner" and self.member(db, person.id, row.cohort_id, "learner")


class VerificationWorkflow:
    @staticmethod
    def check(row, action):
        allowed = {
            "edit": {DRAFT, AWAITING, AMENDMENTS, APPROVED},
            "submit": {DRAFT, AMENDMENTS},
            "decide": {AWAITING},
            "release": {APPROVED},
        }
        if row.status not in allowed[action]:
            raise HTTPException(409, "This action is not valid in the current verification state.")


def record(db, row, actor_id, action, note=""):
    db.add(VerificationEvent(verification_id=row.id, revision=row.revision, actor_id=actor_id, action=action, note=note))


def notice(db, row, recipient, kind, key=None):
    db.add(VerificationNotice(verification_id=row.id, recipient_id=recipient, kind=kind,
        source_key=key or f"iv:{row.id}:{row.version}:{kind}"))


def change(db, row, version, **values):
    result = db.execute(update(Verification).where(Verification.id == row.id, Verification.version == version)
        .values(**values, version=Verification.version + 1))
    if result.rowcount != 1:
        raise HTTPException(409, "Assignment changed. Refresh before retrying.")
    db.refresh(row)


def commit(db):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Assignment changed. Refresh before retrying.") from exc


def register_verification_routes(app, database, actor, User, Cohort, Enrollment, Assignment, CohortAssignment):
    policy = VerificationPolicy(User, Cohort, Enrollment)

    def get_row(db, key):
        row = db.get(Verification, key)
        if row is None:
            raise HTTPException(404, "Assignment not found.")
        return row

    def require_author(db, row, person):
        if not policy.author(db, row, person):
            raise HTTPException(404, "Assignment not found.")

    def serialize(db, row, person):
        author = policy.author(db, row, person)
        reviewer = policy.verifier(db, row, person)
        learner = policy.learner(db, row, person)
        if not (author or reviewer or learner):
            raise HTTPException(404, "Assignment not found.")
        version = db.get(AssignmentRevision, (row.id, row.revision))
        result = {"id": row.id, "cohort_id": row.cohort_id, "title": version.title, "module": version.module,
            "brief": version.brief, "status": row.status, "revision": row.revision}
        if learner:
            return result
        events = db.scalars(select(VerificationEvent).where(VerificationEvent.verification_id == row.id).order_by(VerificationEvent.id)).all()
        result.update(version=row.version, author_id=row.author_id, verifier_id=row.verifier_id,
            approved_revision=row.approved_revision, review_due=row.review_due, can_author=author, can_review=reviewer,
            candidates=[{"id": key, "name": db.get(User, key).name} for key in policy.candidates(db, row)] if author else [],
            history=[{"revision": e.revision, "actor_id": e.actor_id, "action": e.action, "note": e.note, "created_at": e.created_at} for e in events],
            revisions=[{"revision": r.revision, "title": r.title, "module": r.module, "brief": r.brief, "created_at": r.created_at}
                       for r in db.scalars(select(AssignmentRevision).where(AssignmentRevision.verification_id == row.id).order_by(AssignmentRevision.revision))])
        return result

    @app.get("/api/verification")
    def list_rows(person=Depends(actor), db: Session = Depends(database)):
        candidate_rows = select(Verification)
        if person.role == "tutor":
            candidate_rows = candidate_rows.where(or_(Verification.author_id == person.id, Verification.verifier_id == person.id))
        elif person.role == "learner":
            candidate_rows = candidate_rows.where(Verification.status == RELEASED, Verification.cohort_id.in_(select(Enrollment.cohort_id).where(Enrollment.user_id == person.id, Enrollment.member_role == "learner")))
        else:
            return {"assignments": [], "notices": []}
        rows = db.scalars(candidate_rows.order_by(Verification.id)).all()
        visible = [row for row in rows if policy.author(db, row, person) or policy.verifier(db, row, person) or policy.learner(db, row, person)]
        by_id = {row.id: row for row in visible}
        notices = db.scalars(select(VerificationNotice).where(VerificationNotice.recipient_id == person.id).order_by(VerificationNotice.id.desc())).all()
        return {"assignments": [serialize(db, row, person) for row in visible],
            "notices": [{"id": n.id, "assignment_id": n.verification_id, "kind": n.kind, "read": n.read_at is not None}
                        for n in notices if n.verification_id in by_id]}

    @app.post("/api/verification", status_code=201)
    def create(payload: NewDraft, person=Depends(actor), db: Session = Depends(database)):
        if person.role != "tutor" or not policy.member(db, person.id, payload.cohort_id, "tutor"):
            raise HTTPException(403, "Assigned tutor required.")
        row = Verification(id=uuid4().hex, cohort_id=payload.cohort_id, author_id=person.id)
        db.add(row)
        db.flush()
        db.add(AssignmentRevision(verification_id=row.id, revision=1, **payload.model_dump(exclude={"cohort_id"})))
        record(db, row, person.id, "draft_created")
        commit(db)
        return serialize(db, row, person)

    @app.put("/api/verification/{key}")
    def edit(key: str, payload: EditDraft, person=Depends(actor), db: Session = Depends(database)):
        row = get_row(db, key)
        require_author(db, row, person)
        VerificationWorkflow.check(row, "edit")
        change(db, row, payload.expected_version, revision=row.revision + 1, status=DRAFT,
               verifier_id=None, approved_revision=None, review_due=None)
        db.add(AssignmentRevision(verification_id=row.id, revision=row.revision, **payload.model_dump(exclude={"expected_version"})))
        record(db, row, person.id, "draft_revised")
        commit(db)
        return serialize(db, row, person)

    @app.post("/api/verification/{key}/submit")
    def submit(key: str, payload: Submission, person=Depends(actor), db: Session = Depends(database)):
        row = get_row(db, key)
        require_author(db, row, person)
        VerificationWorkflow.check(row, "submit")
        if payload.verifier_id not in policy.candidates(db, row):
            raise HTTPException(422, "Select an eligible independent coordinator.")
        if payload.review_due < now().date():
            raise HTTPException(422, "Review deadline cannot be in the past.")
        change(db, row, payload.expected_version, status=AWAITING, verifier_id=payload.verifier_id, review_due=payload.review_due)
        record(db, row, person.id, "submitted", payload.verifier_id)
        notice(db, row, payload.verifier_id, "iv_requested")
        commit(db)
        return serialize(db, row, person)

    @app.post("/api/verification/{key}/decision")
    def decide(key: str, payload: Decision, person=Depends(actor), db: Session = Depends(database)):
        row = get_row(db, key)
        if not policy.verifier(db, row, person):
            raise HTTPException(403, "Current independent verifier required.")
        VerificationWorkflow.check(row, "decide")
        change(db, row, payload.expected_version, status=payload.decision,
               approved_revision=row.revision if payload.decision == APPROVED else None)
        record(db, row, person.id, payload.decision, payload.note)
        notice(db, row, row.author_id, "iv_" + payload.decision)
        commit(db)
        return serialize(db, row, person)

    @app.post("/api/verification/{key}/release")
    def release(key: str, payload: Version, person=Depends(actor), db: Session = Depends(database)):
        row = get_row(db, key)
        require_author(db, row, person)
        VerificationWorkflow.check(row, "release")
        if row.approved_revision != row.revision or row.verifier_id not in policy.candidates(db, row):
            raise HTTPException(409, "Current revision needs valid independent approval.")
        content = db.get(AssignmentRevision, (row.id, row.revision))
        change(db, row, payload.expected_version, status=RELEASED, released_at=now())
        db.add(Assignment(id=row.id, title=content.title, module=content.module))
        db.flush()
        db.add(CohortAssignment(cohort_id=row.cohort_id, assignment_id=row.id))
        record(db, row, person.id, "released")
        commit(db)
        return serialize(db, row, person)

    @app.post("/api/verification/notices/{notice_id}/read")
    def read_notice(notice_id: int, person=Depends(actor), db: Session = Depends(database)):
        entry = db.get(VerificationNotice, notice_id)
        if entry is None or entry.recipient_id != person.id:
            raise HTTPException(404, "Notification not found.")
        row = get_row(db, entry.verification_id)
        if not (policy.author(db, row, person) or policy.verifier(db, row, person)):
            raise HTTPException(404, "Notification not found.")
        entry.read_at = now()
        commit(db)
        return {"success": True}


def due_iv_reminders(db, User, Cohort, Enrollment, *, today):
    policy = VerificationPolicy(User, Cohort, Enrollment)
    rows = db.scalars(select(Verification).where(Verification.status == AWAITING, Verification.review_due <= today)).all()
    count = 0
    for row in rows:
        if row.verifier_id not in policy.candidates(db, row) or not preferences(db, row.verifier_id).review_reminders:
            continue
        key = f"iv:{row.id}:{row.version}:reminder:{today.isoformat()}"
        if db.scalar(select(VerificationNotice.id).where(VerificationNotice.recipient_id == row.verifier_id, VerificationNotice.source_key == key)):
            continue
        try:
            with db.begin_nested():
                notice(db, row, row.verifier_id, "iv_deadline", key)
                db.flush()
            count += 1
        except IntegrityError:
            if not db.scalar(select(VerificationNotice.id).where(VerificationNotice.recipient_id == row.verifier_id, VerificationNotice.source_key == key)):
                raise
    return count
