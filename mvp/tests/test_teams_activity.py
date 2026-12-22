import json
from datetime import datetime,timezone
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,select,delete
from sqlalchemy.orm import Session

from mvp.api import create_app,User,Feedback,Enrollment
from mvp.notifications import Notification
from mvp.teams import GraphClient
from mvp.teams_activity import ActivityConfiguration,ActivityDelivery,TeamsActivityAdapter,run_activity_delivery


def test_generic_opt_in_activity_delivery_retries_and_revocation(tmp_path):
    calls=[]
    def mock(request):
        calls.append(json.loads(request.content))
        return httpx.Response(429,headers={"Retry-After":"10"}) if len(calls)==1 else httpx.Response(204)
    graph=GraphClient(httpx.Client(transport=httpx.MockTransport(mock)),lambda:"fake")
    config=ActivityConfiguration({"learner-1":"object-1"},"https://feedback.example.edu/","feedbackNotice")
    url=f"sqlite:///{tmp_path/'activity.db'}"
    engine=create_engine(url)
    client=TestClient(create_app(db_url=url,demo_mode=True,teams_graph=graph,activity_config=config))
    with Session(engine) as db:
        db.add(Notification(recipient_id="learner-1",feedback_id=1,source_key="test:1",kind="feedback_published"))
        db.commit()
    adapter=TeamsActivityAdapter(graph,config)
    assert run_activity_delivery(engine,adapter,User,Feedback,Enrollment)==0
    assert client.put("/api/teams/activity-preference",headers={"X-Demo-User":"learner-1"},json={"enabled":True}).status_code==200
    assert run_activity_delivery(engine,adapter,User,Feedback,Enrollment)==1
    with Session(engine) as db:
        job=db.scalar(select(ActivityDelivery));assert job.status=="retryable"
        job.retry_at=datetime.now(timezone.utc);db.commit()
    assert run_activity_delivery(engine,adapter,User,Feedback,Enrollment)==1
    assert calls[0]["chainId"]==calls[1]["chainId"]
    assert "learner" not in json.dumps(calls[0]).lower()
    assert run_activity_delivery(engine,adapter,User,Feedback,Enrollment)==0
    with Session(engine) as db:
        db.add(Notification(recipient_id="learner-1",feedback_id=1,source_key="test:2",kind="feedback_published"))
        db.execute(delete(Enrollment).where(Enrollment.user_id=="learner-1"))
        db.commit()
    assert run_activity_delivery(engine,adapter,User,Feedback,Enrollment)==0
