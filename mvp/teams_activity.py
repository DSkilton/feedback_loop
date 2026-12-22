from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from urllib.parse import urlsplit

from fastapi import Depends,HTTPException
from pydantic import BaseModel
from sqlalchemy import Boolean,DateTime,ForeignKey,Integer,String,UniqueConstraint,select,update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped,Session,mapped_column

from .base import Base
from .notifications import Notification,visible_notification_ids
from .teams import GraphFailure,segment


def now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ActivityConfiguration:
    recipients:dict[str,str]
    app_url:str
    activity_type:str

    def __post_init__(self):
        parsed=urlsplit(self.app_url)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("An approved authenticated HTTPS application URL is required.")
        if not self.activity_type or len(set(self.recipients.values()))!=len(self.recipients):
            raise ValueError("Explicit activity type and unique verified recipients required.")


class TeamsActivityPreference(Base):
    __tablename__="mvp_teams_activity_preferences"
    user_id:Mapped[str]=mapped_column(ForeignKey("mvp_users.id"),primary_key=True)
    enabled:Mapped[bool]=mapped_column(Boolean,default=False)


class ActivityDelivery(Base):
    __tablename__="mvp_teams_activity_delivery"
    __table_args__=(UniqueConstraint("notification_id","recipient_id"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    notification_id:Mapped[int]=mapped_column(ForeignKey("mvp_notifications.id"))
    recipient_id:Mapped[str]=mapped_column(ForeignKey("mvp_users.id"))
    recipient_oid:Mapped[str]=mapped_column(String(100))
    status:Mapped[str]=mapped_column(String(24),default="pending")
    attempts:Mapped[int]=mapped_column(Integer,default=0)
    retry_at:Mapped[datetime]=mapped_column(DateTime,default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime,default=now)


class ActivityPreference(BaseModel):
    enabled:bool


def register_activity_routes(app,database,actor,config):
    @app.get("/api/teams/activity-preference")
    def get_preference(person=Depends(actor),db:Session=Depends(database)):
        available=config is not None and person.id in config.recipients
        preference=db.get(TeamsActivityPreference,person.id)
        return {"available":available,"enabled":bool(available and preference and preference.enabled)}

    @app.put("/api/teams/activity-preference")
    def set_preference(payload:ActivityPreference,person=Depends(actor),db:Session=Depends(database)):
        if payload.enabled and (config is None or person.id not in config.recipients):
            raise HTTPException(403,"Teams activity delivery not approved for this account.")
        row=db.get(TeamsActivityPreference,person.id)
        if row is None:
            row=TeamsActivityPreference(user_id=person.id)
            db.add(row)
        row.enabled=payload.enabled
        db.commit()
        return {"enabled":row.enabled}


class TeamsActivityAdapter:
    def __init__(self,graph,config):
        self.graph=graph
        self.config=config

    def send(self,delivery):
        self.graph.request("POST","/users/"+segment(delivery.recipient_oid)+"/teamwork/sendActivityNotification",
            {"topic":{"source":"text","value":"Feedback Loop","webUrl":self.config.app_url},
             "activityType":self.config.activity_type,"chainId":delivery.id,
             "previewText":{"content":"You have a new notification. Sign in to Feedback Loop."},"templateParameters":[]})


def run_activity_delivery(engine,adapter,User,Feedback,Enrollment,limit=100):
    config=adapter.config
    with Session(engine) as db:
        for recipient,oid in config.recipients.items():
            person=db.get(User,recipient)
            pref=db.get(TeamsActivityPreference,recipient)
            if not person or not pref or not pref.enabled:
                continue
            visible=visible_notification_ids(person,Feedback,Enrollment)
            notifications=db.scalars(select(Notification.id).where(Notification.id.in_(visible),Notification.read_at.is_(None),
                ~select(ActivityDelivery.id).where(ActivityDelivery.notification_id==Notification.id,ActivityDelivery.recipient_id==recipient).exists()).limit(limit)).all()
            for nid in notifications:
                try:
                    with db.begin_nested():
                        db.add(ActivityDelivery(notification_id=nid,recipient_id=recipient,recipient_oid=oid))
                        db.flush()
                except IntegrityError:
                    pass
        db.commit()
        keys=db.scalars(select(ActivityDelivery.id).where(ActivityDelivery.status.in_(("pending","retryable")),ActivityDelivery.retry_at<=now()).limit(limit)).all()
    count=0
    for key in keys:
        with Session(engine,expire_on_commit=False) as db:
            row=db.get(ActivityDelivery,key)
            person=db.get(User,row.recipient_id)
            pref=db.get(TeamsActivityPreference,row.recipient_id)
            if not person or not pref or not pref.enabled or config.recipients.get(row.recipient_id)!=row.recipient_oid or not db.scalar(select(Notification.id).where(Notification.id==row.notification_id,Notification.id.in_(visible_notification_ids(person,Feedback,Enrollment)),Notification.read_at.is_(None))):
                row.status="cancelled";db.commit();continue
            claimed=db.execute(update(ActivityDelivery).where(ActivityDelivery.id==key,ActivityDelivery.status.in_(("pending","retryable"))).values(status="processing",attempts=ActivityDelivery.attempts+1,updated_at=now()))
            if claimed.rowcount!=1:
                db.rollback();continue
            db.commit();db.refresh(row);db.commit()
        retry=0
        try:
            adapter.send(row)
            status="sent"
        except GraphFailure as exc:
            status="retryable" if exc.retryable else "action_needed"
            retry=exc.retry_after
        with Session(engine) as db:
            current=db.get(ActivityDelivery,key)
            current.status=status;current.updated_at=now()
            current.retry_at=now()+timedelta(seconds=max(retry,min(3600,30*2**min(current.attempts,7))))
            db.commit()
        count+=1
    return count
