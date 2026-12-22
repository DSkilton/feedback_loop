from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote,urlsplit

import httpx
from fastapi import Depends, HTTPException
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped,Session,mapped_column

from .base import Base

GRAPH_ROOT="https://graph.microsoft.com/v1.0"


class GraphFailure(RuntimeError):
    def __init__(self,status,retry_after=0):
        super().__init__(f"Graph request failed ({status})")
        self.status=status
        self.retry_after=retry_after

    @property
    def retryable(self):
        return self.status in (408,429) or self.status>=500


class GraphClient:
    def __init__(self,client:httpx.Client,token_provider):
        self.client=client
        self.token_provider=token_provider

    def request(self,method,path,body=None):
        url=path if path.startswith("https://") else GRAPH_ROOT+path
        parsed=urlsplit(url)
        if parsed.scheme!="https" or parsed.netloc!="graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise GraphFailure(422)
        try:
            response=self.client.request(method,url,headers={"Authorization":"Bearer "+self.token_provider()},json=body,follow_redirects=False,timeout=15)
        except httpx.RequestError as exc:
            raise GraphFailure(503) from exc
        if not response.is_success:
            retry=response.headers.get("Retry-After","0")
            raise GraphFailure(response.status_code,min(int(retry),86400) if retry.isdigit() else 0)
        return response.json() if response.content else {}

    def list(self,path):
        values=[]
        seen=set()
        while path:
            if path in seen or len(seen)>=100:
                raise GraphFailure(422)
            seen.add(path)
            data=self.request("GET",path)
            values.extend(data.get("value",[]))
            path=data.get("@odata.nextLink")
        return values


@dataclass(frozen=True)
class ClassBinding:
    class_id:str
    assignment_id:str


@dataclass(frozen=True)
class TeamsConfiguration:
    assignments:dict[tuple[str,str],ClassBinding]
    learners:dict[str,str]


class VerifiedSubmission(Base):
    __tablename__="mvp_verified_teams_submissions"
    __table_args__=(UniqueConstraint("cohort_id","assignment_id","learner_id"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    cohort_id:Mapped[str]=mapped_column(ForeignKey("mvp_cohorts.id"))
    assignment_id:Mapped[str]=mapped_column(ForeignKey("mvp_assignments.id"))
    learner_id:Mapped[str]=mapped_column(ForeignKey("mvp_users.id"))
    learner_object_id:Mapped[str]=mapped_column(String(100))
    teams_class_id:Mapped[str]=mapped_column(String(100))
    teams_assignment_id:Mapped[str]=mapped_column(String(100))
    teams_submission_id:Mapped[str]=mapped_column(String(100))
    verified_at:Mapped[datetime]=mapped_column(DateTime,default=lambda:datetime.now(timezone.utc))


def segment(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_.!~+=@:-]{1,100}",value):
        raise GraphFailure(422)
    return quote(value,safe="")


def submissions_path(binding):
    return f"/education/classes/{segment(binding.class_id)}/assignments/{segment(binding.assignment_id)}/submissions"


def work_link(resource):
    item=resource.get("resource",{})
    for value in (item.get("webUrl"),item.get("link"),item.get("fileUrl")):
        if not isinstance(value,str) or len(value)>500:
            continue
        parsed=urlsplit(value)
        host=(parsed.hostname or "").lower()
        if parsed.scheme=="https" and not parsed.username and not parsed.password and (host in ("teams.microsoft.com","teams.cloud.microsoft","microsoft365.com") or host.endswith(".sharepoint.com")):
            return value
    return None


def register_teams_routes(app,database,actor,CohortAssignment,Enrollment,graph,config):
    @app.get("/api/teams/available")
    def available(person=Depends(actor)):
        return {"enabled":person.role=="tutor" and graph is not None and config is not None}

    @app.post("/api/teams/submissions")
    def submissions(cohort_id:str,assignment_id:str,person=Depends(actor),db:Session=Depends(database)):
        if person.role!="tutor" or not db.scalar(select(Enrollment.id).where(Enrollment.user_id==person.id,Enrollment.cohort_id==cohort_id,Enrollment.member_role=="tutor")) or not db.scalar(select(CohortAssignment.id).where(CohortAssignment.cohort_id==cohort_id,CohortAssignment.assignment_id==assignment_id)):
            raise HTTPException(403,"Assigned tutor required.")
        if graph is None or config is None:
            raise HTTPException(503,"Teams integration is not configured.")
        binding=config.assignments.get((cohort_id,assignment_id))
        if binding is None:
            raise HTTPException(404,"No approved Teams assignment mapping.")
        learners=set(db.scalars(select(Enrollment.user_id).where(Enrollment.cohort_id==cohort_id,Enrollment.member_role=="learner")))
        by_oid={config.learners[key]:key for key in learners if key in config.learners}
        if len(by_oid)!=sum(key in config.learners for key in learners):
            raise HTTPException(409,"Ambiguous approved learner mapping.")
        try:
            path=submissions_path(binding)
            pending={}
            for submission in graph.list(path):
                recipient=submission.get("recipient") or {}
                key=by_oid.get(recipient.get("userId"))
                if not key:
                    continue
                if key in pending:
                    raise GraphFailure(422)
                sid=submission.get("id")
                links=[]
                if submission.get("status") in ("submitted","returned","reassigned"):
                    links=[link for r in graph.list(path+"/"+segment(sid)+"/submittedResources") if (link:=work_link(r))]
                pending[key]=(sid,submission.get("status","unknown"),links)
        except GraphFailure as exc:
            raise HTTPException(503 if exc.retryable else 502,"Teams lookup failed; manual work links remain available.",
                headers={"Retry-After":str(exc.retry_after)} if exc.retry_after else None) from exc
        rows=[]
        for key in sorted(learners):
            prior=db.scalar(select(VerifiedSubmission).where(VerifiedSubmission.cohort_id==cohort_id,VerifiedSubmission.assignment_id==assignment_id,VerifiedSubmission.learner_id==key))
            if key not in pending:
                if prior:
                    db.delete(prior)
                rows.append({"learner_id":key,"status":"no_submission","links":[]})
                continue
            sid,status,links=pending[key]
            if not prior:
                prior=VerifiedSubmission(cohort_id=cohort_id,assignment_id=assignment_id,learner_id=key)
                db.add(prior)
            prior.learner_object_id=config.learners[key]
            prior.teams_class_id=binding.class_id
            prior.teams_assignment_id=binding.assignment_id
            prior.teams_submission_id=sid
            prior.verified_at=datetime.now(timezone.utc)
            rows.append({"learner_id":key,"status":status,"links":list(dict.fromkeys(links))})
        db.commit()
        return {"rows":rows}
