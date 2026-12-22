from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from .base import Base
from .documents import TemplateCatalogue, generate_document
from .verification import VerificationPolicy

KINDS = ("internal_sampling", "double_marking", "checking")


class Moderation(Base):
    __tablename__ = "mvp_moderation"
    __table_args__ = (UniqueConstraint("feedback_id", "feedback_version", "kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("mvp_feedback.id"), index=True)
    feedback_version: Mapped[int] = mapped_column(Integer)
    cohort_id: Mapped[str] = mapped_column(ForeignKey("mvp_cohorts.id"))
    author_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"))
    verifier_id: Mapped[str] = mapped_column(ForeignKey("mvp_users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    feedback_snapshot: Mapped[str] = mapped_column(Text)
    criterion_snapshot: Mapped[str] = mapped_column(String(160))
    sampling_reason: Mapped[str] = mapped_column(Text)
    original_mark: Mapped[int | None] = mapped_column(Integer)
    maximum_mark: Mapped[int | None] = mapped_column(Integer)
    second_mark: Mapped[int | None] = mapped_column(Integer)
    decision: Mapped[str | None] = mapped_column(String(32))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda:datetime.now(timezone.utc))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)


class RequestReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback_id: int
    expected_version: int = Field(ge=1)
    kind: Literal["internal_sampling","double_marking","checking"]
    verifier_id: str
    sampling_reason: str = Field(min_length=5,max_length=4000)
    original_mark: int | None = Field(default=None,ge=0)
    maximum_mark: int | None = Field(default=None,gt=0)

    @model_validator(mode="after")
    def validate_marks(self):
        self.sampling_reason = self.sampling_reason.strip()
        if len(self.sampling_reason) < 5:
            raise ValueError("Record a sampling reason.")
        if (self.original_mark is None) != (self.maximum_mark is None) or (self.original_mark is not None and self.original_mark > self.maximum_mark):
            raise ValueError("Enter actual mark and maximum together; mark must not exceed maximum.")
        return self


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["agreed","amendments_required"]
    note: str = Field(min_length=5,max_length=4000)
    second_mark: int | None = Field(default=None,ge=0)


class ReviewSubject:
    def __init__(self, feedback):
        self.author_id = feedback.tutor_id
        self.cohort_id = feedback.cohort_id


def register_moderation_routes(app, database, actor, User, Cohort, Course, Enrollment, Assignment, Feedback):
    policy = VerificationPolicy(User, Cohort, Enrollment)
    catalogue = TemplateCatalogue(os.getenv("FEEDBACK_LOOP_TEMPLATE_CATALOGUE"))

    def current(db, row):
        feedback = db.get(Feedback,row.feedback_id)
        return feedback and feedback.version == row.feedback_version and feedback.tutor_id == row.author_id and feedback.cohort_id == row.cohort_id

    def visible(db,row,person):
        return policy.author(db,row,person) or policy.verifier(db,row,person)

    def view(db,row,person):
        return {"id":row.id,"feedback_id":row.feedback_id,"feedback_version":row.feedback_version,"kind":row.kind,
            "author":db.get(User,row.author_id).name,"verifier":db.get(User,row.verifier_id).name,
            "feedback":row.feedback_snapshot,"criterion":row.criterion_snapshot,"sampling_reason":row.sampling_reason,
            "original_mark":row.original_mark,"maximum_mark":row.maximum_mark,"second_mark":row.second_mark,
            "decision":row.decision,"decision_note":row.decision_note,"created_at":row.created_at,"reviewed_at":row.reviewed_at,
            "stale":not current(db,row),"can_review":policy.verifier(db,row,person) and not row.decision and bool(current(db,row))}

    @app.get("/api/moderation")
    def list_reviews(person=Depends(actor),db:Session=Depends(database)):
        if person.role != "tutor":
            raise HTTPException(403,"Staff only.")
        rows = db.scalars(select(Moderation).where(or_(Moderation.author_id==person.id, Moderation.verifier_id==person.id)).order_by(Moderation.id.desc())).all()
        choices = []
        for f in db.scalars(select(Feedback).where(Feedback.tutor_id==person.id)):
            subject = ReviewSubject(f)
            if not policy.author(db,subject,person):
                continue
            choices.append({"id":f.id,"version":f.version,"assignment":db.get(Assignment,f.assignment_id).title,
                "learner":db.get(User,f.learner_id).name,"candidates":[{"id":key,"name":db.get(User,key).name} for key in policy.candidates(db,subject)]})
        return {"reviews":[view(db,r,person) for r in rows if visible(db,r,person)],"choices":choices}

    @app.post("/api/moderation",status_code=201)
    def request_review(payload:RequestReview,person=Depends(actor),db:Session=Depends(database)):
        f=db.get(Feedback,payload.feedback_id)
        if not f or not policy.author(db,ReviewSubject(f),person):
            raise HTTPException(404,"Feedback not found.")
        if f.version!=payload.expected_version:
            raise HTTPException(409,"Feedback changed. Reload before sampling.")
        if payload.verifier_id not in policy.candidates(db,ReviewSubject(f)):
            raise HTTPException(422,"Select an eligible independent coordinator.")
        row=Moderation(feedback_id=f.id,feedback_version=f.version,cohort_id=f.cohort_id,author_id=person.id,
            verifier_id=payload.verifier_id,kind=payload.kind,feedback_snapshot=f.feedback_text,criterion_snapshot=f.criterion,
            sampling_reason=payload.sampling_reason,original_mark=payload.original_mark,maximum_mark=payload.maximum_mark)
        db.add(row)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409,"This feedback revision and review type already have a record.") from exc
        return view(db,row,person)

    @app.post("/api/moderation/{key}/decision")
    def decide(key:int,payload:ReviewDecision,person=Depends(actor),db:Session=Depends(database)):
        row=db.get(Moderation,key)
        if not row or not policy.verifier(db,row,person):
            raise HTTPException(404,"Review not found.")
        if row.decision or not current(db,row):
            raise HTTPException(409,"Review already decided or feedback revision changed.")
        note=payload.note.strip()
        if len(note)<5:
            raise HTTPException(422,"Record a meaningful professional decision.")
        if payload.second_mark is not None and (row.kind!="double_marking" or row.maximum_mark is None or payload.second_mark>row.maximum_mark):
            raise HTTPException(422,"Second mark requires double marking and a valid maximum.")
        result=db.execute(update(Moderation).where(Moderation.id==key,Moderation.decision.is_(None)).values(
            decision=payload.decision,decision_note=note,second_mark=payload.second_mark,reviewed_at=datetime.now(timezone.utc)))
        if result.rowcount!=1:
            raise HTTPException(409,"Review already decided.")
        db.commit()
        db.refresh(row)
        return view(db,row,person)

    @app.post("/api/documents/moderation/{key}/{kind}")
    def document(key:int,kind:Literal["assessment_report","internal_sampling","double_marking","checking"],person=Depends(actor),db:Session=Depends(database)):
        row=db.get(Moderation,key)
        if not row or not visible(db,row,person):
            raise HTTPException(404,"Review not found.")
        if not row.decision or not current(db,row):
            raise HTTPException(409,"Current completed review required.")
        if kind not in (row.kind,"assessment_report"):
            raise HTTPException(422,"Template does not match recorded review type.")
        feedback=db.get(Feedback,row.feedback_id)
        cohort=db.get(Cohort,row.cohort_id)
        assignment=db.get(Assignment,feedback.assignment_id)
        fields={"course":db.get(Course,cohort.course_id).title,"cohort":cohort.name,"academic_year":cohort.academic_year,
            "assignment":assignment.title,"module":assignment.module,"learner":db.get(User,feedback.learner_id).name,
            "tutor":db.get(User,row.author_id).name,"verifier":db.get(User,row.verifier_id).name,"criterion":row.criterion_snapshot,
            "feedback":row.feedback_snapshot,"sampling_reason":row.sampling_reason,"decision":row.decision,"review_note":row.decision_note,
            "original_mark":row.original_mark,"maximum_mark":row.maximum_mark,"second_mark":row.second_mark,
            "revision":row.feedback_version,"recorded_date":row.reviewed_at.date().isoformat()}
        return generate_document(db,catalogue,person,kind,key,fields)
