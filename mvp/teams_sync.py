from __future__ import annotations

from datetime import datetime,timedelta,timezone

from fastapi import Depends,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import DateTime,ForeignKey,Integer,String,Text,UniqueConstraint,select,update
from sqlalchemy.orm import Mapped,Session,mapped_column

from .base import Base
from .teams import ClassBinding,GraphFailure,VerifiedSubmission,segment,submissions_path


def now():
    return datetime.now(timezone.utc)


class FeedbackPublication(Base):
    __tablename__="mvp_teams_feedback_publications"
    __table_args__=(UniqueConstraint("feedback_id","revision"),UniqueConstraint("class_id","assignment_id","submission_id","revision"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    feedback_id:Mapped[int]=mapped_column(ForeignKey("mvp_feedback.id"),index=True)
    revision:Mapped[int]=mapped_column(Integer)
    binding_id:Mapped[int]=mapped_column(Integer)
    class_id:Mapped[str]=mapped_column(String(100))
    assignment_id:Mapped[str]=mapped_column(String(100))
    submission_id:Mapped[str]=mapped_column(String(100))
    learner_oid:Mapped[str]=mapped_column(String(100))
    text:Mapped[str]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(24),default="pending")
    attempts:Mapped[int]=mapped_column(Integer,default=0)
    retry_at:Mapped[datetime]=mapped_column(DateTime,default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime,default=now)
    detail:Mapped[str]=mapped_column(String(120),default="")


def binding_for(db,thread,config):
    if config is None:
        return None
    item=db.scalar(select(VerifiedSubmission).where(VerifiedSubmission.cohort_id==thread.cohort_id,
        VerifiedSubmission.assignment_id==thread.assignment_id,VerifiedSubmission.learner_id==thread.learner_id))
    approved=config.assignments.get((thread.cohort_id,thread.assignment_id))
    if not item or not approved or (item.teams_class_id,item.teams_assignment_id,item.learner_object_id)!=(approved.class_id,approved.assignment_id,config.learners.get(thread.learner_id)):
        return None
    return item


def queue_publication(db,thread,config,TeamsHandoff):
    binding=binding_for(db,thread,config)
    if not binding:
        raise HTTPException(422,"Load and verify the matching Teams submission before requesting publication.")
    if db.scalar(select(TeamsHandoff.id).where(TeamsHandoff.teams_class_id==binding.teams_class_id,TeamsHandoff.teams_assignment_id==binding.teams_assignment_id,TeamsHandoff.teams_submission_id==binding.teams_submission_id)):
        raise HTTPException(409,"This Teams submission already has a manual feedback handoff.")
    if db.scalar(select(FeedbackPublication.id).where(FeedbackPublication.class_id==binding.teams_class_id,
        FeedbackPublication.assignment_id==binding.teams_assignment_id,FeedbackPublication.submission_id==binding.teams_submission_id)):
        raise HTTPException(409,"A publication already exists for this Teams submission.")
    db.add(FeedbackPublication(feedback_id=thread.id,revision=1,binding_id=binding.id,class_id=binding.teams_class_id,
        assignment_id=binding.teams_assignment_id,submission_id=binding.teams_submission_id,learner_oid=binding.learner_object_id,text=thread.feedback_text))


def feedback_text(outcome,field):
    return (outcome.get(field) or {}).get("text",{}).get("content")


class TeamsFeedbackAdapter:
    def __init__(self,graph):
        self.graph=graph

    def publish(self,job):
        path=submissions_path(ClassBinding(job.class_id,job.assignment_id))+"/"+segment(job.submission_id)
        submission=self.graph.request("GET",path)
        if (submission.get("recipient") or {}).get("userId")!=job.learner_oid:
            return "action_needed","Verified recipient no longer matches."
        outcomes=self.graph.list(path+"/outcomes")
        feedback=[o for o in outcomes if o.get("@odata.type")=="#microsoft.graph.educationFeedbackOutcome"]
        if len(feedback)!=1:
            return "action_needed","Exactly one existing feedback outcome required."
        outcome=feedback[0]
        if feedback_text(outcome,"publishedFeedback")==job.text:
            return "synced","Published feedback verified."
        if submission.get("status")!="submitted":
            return "action_needed","Submission status does not permit safe return."
        if len(outcomes)!=1:
            return "action_needed","Return may release grades or rubric outcomes; teacher review required."
        outcome_path=path+"/outcomes/"+segment(outcome["id"])
        if feedback_text(outcome,"feedback")!=job.text:
            self.graph.request("PATCH",outcome_path,{"@odata.type":"#microsoft.graph.educationFeedbackOutcome","feedback":{"text":{"content":job.text,"contentType":"text"}}})
        self.graph.request("POST",path+"/return")
        latest=self.graph.list(path+"/outcomes")
        if any(o.get("id")==outcome["id"] and feedback_text(o,"publishedFeedback")==job.text for o in latest):
            return "synced","Published feedback verified."
        return "retryable","Published outcome not yet verified."


def run_feedback_publications(engine,adapter,config,Feedback,Enrollment,limit=30):
    with Session(engine) as db:
        keys=db.scalars(select(FeedbackPublication.id).where(FeedbackPublication.status.in_(("pending","retryable")),
            FeedbackPublication.retry_at<=now()).order_by(FeedbackPublication.id).limit(limit)).all()
    processed=0
    for key in keys:
        with Session(engine,expire_on_commit=False) as db:
            row=db.get(FeedbackPublication,key)
            thread=db.get(Feedback,row.feedback_id)
            binding=binding_for(db,thread,config) if thread else None
            tutor_allowed=thread and db.scalar(select(Enrollment.id).where(Enrollment.user_id==thread.tutor_id,Enrollment.cohort_id==thread.cohort_id,Enrollment.member_role=="tutor"))
            learner_allowed=thread and db.scalar(select(Enrollment.id).where(Enrollment.user_id==thread.learner_id,Enrollment.cohort_id==thread.cohort_id,Enrollment.member_role=="learner"))
            latest=db.scalar(select(FeedbackPublication.id).where(FeedbackPublication.feedback_id==row.feedback_id).order_by(FeedbackPublication.revision.desc()).limit(1))
            if not binding or not tutor_allowed or not learner_allowed or latest!=row.id or thread.feedback_text!=row.text or (binding.id,binding.teams_submission_id,binding.learner_object_id)!=(row.binding_id,row.submission_id,row.learner_oid):
                row.status="action_needed";row.detail="Verified assignment or membership changed.";db.commit();continue
            claimed=db.execute(update(FeedbackPublication).where(FeedbackPublication.id==key,FeedbackPublication.status.in_(("pending","retryable"))).values(status="processing",attempts=FeedbackPublication.attempts+1,updated_at=now()))
            if claimed.rowcount!=1:
                db.rollback();continue
            db.commit();db.refresh(row)
            db.commit()
        retry=0
        try:
            status,detail=adapter.publish(row)
        except GraphFailure as exc:
            status="retryable" if exc.retryable else "action_needed"
            detail="Teams temporarily unavailable." if exc.retryable else "Teams permission or request requires attention."
            retry=exc.retry_after
        except (KeyError,TypeError,ValueError):
            status,detail="action_needed","Unexpected Teams response."
        with Session(engine) as db:
            current=db.get(FeedbackPublication,key)
            current.status=status;current.detail=detail;current.updated_at=now()
            current.retry_at=now()+timedelta(seconds=max(retry,min(3600,30*2**min(current.attempts,7))))
            db.commit()
        processed+=1
    return processed


class Republish(BaseModel):
    expected_version:int=Field(ge=1)
    feedback_text:str=Field(min_length=1,max_length=4000)


def register_sync_routes(app,database,actor,Feedback,Enrollment,config):
    @app.post("/api/teams/publications/{fid}/republish",status_code=201)
    def republish(fid:int,payload:Republish,person=Depends(actor),db:Session=Depends(database)):
        thread=db.get(Feedback,fid)
        if person.role!="tutor" or not thread or thread.tutor_id!=person.id or not db.scalar(select(Enrollment.id).where(Enrollment.user_id==person.id,Enrollment.cohort_id==thread.cohort_id,Enrollment.member_role=="tutor")):
            raise HTTPException(404,"Feedback not found.")
        last=db.scalar(select(FeedbackPublication).where(FeedbackPublication.feedback_id==fid).order_by(FeedbackPublication.revision.desc()).limit(1))
        binding=binding_for(db,thread,config)
        if not last or not binding or last.status not in ("synced","action_needed") or (last.binding_id,last.submission_id)!=(binding.id,binding.teams_submission_id):
            raise HTTPException(409,"Previous publication must be resolved and binding current before republishing.")
        text=payload.feedback_text.strip()
        if not text:
            raise HTTPException(422,"Teacher-written feedback required.")
        result=db.execute(update(Feedback).where(Feedback.id==fid,Feedback.version==payload.expected_version).values(feedback_text=text,version=Feedback.version+1,updated_at=now()))
        if result.rowcount!=1:
            raise HTTPException(409,"Feedback changed; refresh first.")
        db.add(FeedbackPublication(feedback_id=fid,revision=last.revision+1,binding_id=binding.id,class_id=binding.teams_class_id,
            assignment_id=binding.teams_assignment_id,submission_id=binding.teams_submission_id,learner_oid=binding.learner_object_id,text=text))
        db.commit()
        return {"status":"pending","revision":last.revision+1}

    @app.get("/api/teams/publications")
    def publications(person=Depends(actor),db:Session=Depends(database)):
        if person.role!="tutor":
            raise HTTPException(403,"Tutor required.")
        jobs=db.scalars(select(FeedbackPublication).join(Feedback,Feedback.id==FeedbackPublication.feedback_id).where(
            Feedback.tutor_id==person.id,Feedback.cohort_id.in_(select(Enrollment.cohort_id).where(Enrollment.user_id==person.id,Enrollment.member_role=="tutor")))).all()
        return [{"feedback_id":j.feedback_id,"revision":j.revision,"status":j.status,"detail":j.detail} for j in jobs]
