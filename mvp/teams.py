from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote,urlsplit

import httpx
from fastapi import Depends, HTTPException, Response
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
        try:
            parsed=urlsplit(url)
        except ValueError:
            raise GraphFailure(422) from None
        if parsed.scheme!="https" or parsed.netloc!="graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise GraphFailure(422)
        try:
            response=self.client.request(method,url,headers={"Authorization":"Bearer "+self.token_provider()},json=body,follow_redirects=False,timeout=15)
        except (httpx.RequestError,httpx.InvalidURL):
            raise GraphFailure(503) from None
        return graph_response(response)

    def list(self,path):
        endpoint=path if path.startswith("https://") else GRAPH_ROOT+path
        endpoint=endpoint.partition("?")[0]
        values=[]
        seen=set()
        while path:
            if path in seen or len(seen)>=100:
                raise GraphFailure(422)
            seen.add(path)
            data=self.request("GET",path)
            page=data.get("value")
            if not isinstance(page,list) or not all(isinstance(entry,dict) for entry in page):
                raise GraphFailure(422)
            values.extend(page)
            path=data.get("@odata.nextLink")
            if path is not None and (not isinstance(path,str) or not path.startswith(endpoint+"?") or "#" in path):
                raise GraphFailure(422)
        return values


def graph_response(response):
    if not response.is_success:
        retry=response.headers.get("Retry-After","0")
        raise GraphFailure(response.status_code,min(int(retry),86400) if re.fullmatch(r"[0-9]{1,9}",retry) else 0)
    try:
        data=response.json() if response.content else {}
    except (ValueError,RecursionError):
        raise GraphFailure(422) from None
    if not isinstance(data,dict):
        raise GraphFailure(422)
    return data


@dataclass(frozen=True)
class ClassBinding:
    class_id:str
    assignment_id:str
    tutors:frozenset[str]=frozenset()
    learners:frozenset[str]=frozenset()


@dataclass(frozen=True)
class TeamsConfiguration:
    assignments:dict[tuple[str,str],ClassBinding]
    learners:dict[str,str]
    read_only=False
    allowed_hosts=None

    def permits(self,user_id,key):
        return key in self.assignments

    def enabled_for(self,user_id):
        return any(self.permits(user_id,key) for key in self.assignments)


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
    if not isinstance(value,str) or value in (".","..") or not re.fullmatch(r"[A-Za-z0-9_.!~+=@:-]{1,100}",value):
        raise GraphFailure(422)
    return quote(value,safe="")


def submissions_path(binding):
    return f"/education/classes/{segment(binding.class_id)}/assignments/{segment(binding.assignment_id)}/submissions"


def work_link(resource,allowed_hosts=None):
    item=resource.get("resource")
    if not isinstance(item,dict):
        return None
    for value in (item.get("webUrl"),item.get("link"),item.get("fileUrl")):
        if not isinstance(value,str) or len(value)>500 or not value.isprintable() or "\\" in value or any(c.isspace() for c in value):
            continue
        try:
            parsed=urlsplit(value)
            host=(parsed.hostname or "").lower()
        except ValueError:
            continue
        if parsed.scheme!="https" or parsed.netloc.lower()!=host or not host:
            continue
        if allowed_hosts is not None:
            if host in allowed_hosts:
                return value
        elif host in ("teams.microsoft.com","teams.cloud.microsoft","microsoft365.com") or host.endswith(".sharepoint.com"):
            return value
    return None


def submission_rows(graph,config,binding,by_oid):
    path=submissions_path(binding)
    pending={}
    seen=set()
    for submission in graph.list(path):
        sid=submission.get("id")
        if not isinstance(sid,str) or sid in seen:
            raise GraphFailure(422)
        seen.add(sid)
        recipient=submission.get("recipient")
        if not isinstance(recipient,dict) or recipient.get("@odata.type") not in (None,"#microsoft.graph.educationSubmissionIndividualRecipient"):
            continue
        oid=recipient.get("userId")
        if not isinstance(oid,str):
            continue
        key=by_oid.get(oid.lower() if config.read_only else oid)
        if not key:
            continue
        if key in pending:
            raise GraphFailure(422)
        status=submission.get("status")
        if status not in ("working","submitted","returned","reassigned","unsubmitted","excused"):
            status="unknown"
        pending[key]=(sid,status,[])
    for sid,status,links in pending.values():
        encoded=segment(sid)
        if status in ("submitted","returned","reassigned"):
            resources=graph.list(path+"/"+encoded+"/submittedResources")
            links.extend(dict.fromkeys(link for r in resources if (link:=work_link(r,config.allowed_hosts))))
    return pending


def register_teams_routes(app,database,actor,CohortAssignment,Enrollment,graph,config):
    def assigned(db,user_id,cohort_id,assignment_id):
        return db.scalar(select(Enrollment.id).join(CohortAssignment,CohortAssignment.cohort_id==Enrollment.cohort_id).where(
            Enrollment.user_id==user_id,Enrollment.cohort_id==cohort_id,Enrollment.member_role=="tutor",
            CohortAssignment.assignment_id==assignment_id)) is not None

    def roster(db,user_id,key):
        if not assigned(db,user_id,*key):
            raise HTTPException(403,"Assigned tutor required.")
        if graph is None or config is None:
            raise HTTPException(503,"Teams integration is not configured.")
        binding=config.assignments.get(key)
        if binding is None:
            raise HTTPException(404,"No approved Teams assignment mapping.")
        if not config.permits(user_id,key):
            raise HTTPException(403,"Teams assignment access denied.")
        learners=set(db.scalars(select(Enrollment.user_id).where(Enrollment.cohort_id==key[0],Enrollment.member_role=="learner")))
        if config.read_only:
            if not binding.learners.issubset(learners):
                raise HTTPException(403,"Teams learner enrolment is incomplete.")
            learners=binding.learners
        return learners

    @app.get("/api/teams/available")
    def available(response:Response,person=Depends(actor),db:Session=Depends(database)):
        response.headers["Cache-Control"]="private, no-store"
        assignments=[]
        if person.role=="tutor" and graph is not None and config is not None:
            for key in config.assignments:
                try:
                    roster(db,person.id,key)
                except HTTPException as exc:
                    if exc.status_code!=403:
                        raise
                    continue
                assignments.append({"cohort_id":key[0],"assignment_id":key[1]})
        return {"enabled":bool(assignments),"read_only":bool(config and config.read_only),"assignments":assignments}

    @app.post("/api/teams/submissions")
    def submissions(cohort_id:str,assignment_id:str,response:Response,person=Depends(actor),db:Session=Depends(database),learner_id:str|None=None):
        response.headers["Cache-Control"]="private, no-store"
        if person.role!="tutor":
            raise HTTPException(403,"Assigned tutor required.")
        user_id=person.id
        assignment=(cohort_id,assignment_id)
        learners=roster(db,user_id,assignment)
        if learner_id is not None:
            if not config.read_only or learner_id not in learners:
                raise HTTPException(403,"No approved individual lookup.")
            learners={learner_id}
        binding=config.assignments[assignment]
        by_oid={config.learners[key]:key for key in learners if key in config.learners}
        if len(by_oid)!=sum(key in config.learners for key in learners):
            raise HTTPException(409,"Ambiguous approved learner mapping.")
        if config.read_only:
            db.rollback()
        try:
            pending=submission_rows(graph,config,binding,by_oid)
        except GraphFailure as exc:
            raise HTTPException(503 if exc.retryable else 502,"Teams lookup failed. Manual work links remain available.",
                headers={"Retry-After":str(exc.retry_after)} if exc.retry_after else None) from None
        rows=[]
        if config.read_only:
            roster(db,user_id,assignment)
            for key in sorted(learners):
                _,status,links=pending.get(key,(None,"no_submission",[]))
                rows.append({"learner_id":key,"status":status,"links":links})
            return {"rows":rows}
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
            rows.append({"learner_id":key,"status":status,"links":links})
        db.commit()
        return {"rows":rows}
