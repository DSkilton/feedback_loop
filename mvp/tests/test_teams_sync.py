from datetime import datetime,timezone
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session

from mvp.api import create_app,Feedback,Enrollment
from mvp.teams import ClassBinding,GraphClient,TeamsConfiguration
from mvp.teams_sync import FeedbackPublication,TeamsFeedbackAdapter,run_feedback_publications


def test_local_save_then_publication_and_grade_guard(tmp_path):
    remote={"feedback":"","published":"","grade":False,"calls":[]}
    def mock(request):
        path=request.url.path
        remote["calls"].append((request.method,path))
        if path.endswith("/submissions"):
            return httpx.Response(200,json={"value":[{"id":"s","recipient":{"userId":"oid"},"status":"submitted"}]})
        if path.endswith("/submittedResources"):
            return httpx.Response(200,json={"value":[]})
        if path.endswith("/outcomes"):
            items=[{"id":"f","@odata.type":"#microsoft.graph.educationFeedbackOutcome","feedback":{"text":{"content":remote["feedback"]}},"publishedFeedback":{"text":{"content":remote["published"]}}}]
            if remote["grade"]:
                items.append({"id":"grade","@odata.type":"#microsoft.graph.educationPointsOutcome"})
            return httpx.Response(200,json={"value":items})
        if request.method=="PATCH":
            import json
            remote["feedback"]=json.loads(request.content)["feedback"]["text"]["content"]
            return httpx.Response(200,json={})
        if path.endswith("/return"):
            remote["published"]=remote["feedback"]
            return httpx.Response(200,json={})
        return httpx.Response(200,json={"status":"submitted","recipient":{"userId":"oid"}})
    graph=GraphClient(httpx.Client(transport=httpx.MockTransport(mock)),lambda:"fake")
    config=TeamsConfiguration({("computing-26","java"):ClassBinding("c","a")},{"learner-1":"oid"})
    url=f"sqlite:///{tmp_path/'sync.db'}"
    engine=create_engine(url)
    client=TestClient(create_app(db_url=url,demo_mode=True,teams_graph=graph,teams_config=config))
    headers={"X-Demo-User":"tutor-1"}
    assert client.post("/api/teams/submissions?cohort_id=computing-26&assignment_id=java",headers=headers).status_code==200
    calls=len(remote["calls"])
    payload={"assignment_id":"java","cohort_id":"computing-26","learner_id":"learner-1","feedback_text":"Exact teacher text","feedback_required":False,"teams_reference":"Teams assignment","teams_publish_requested":True}
    response=client.post("/api/threads",headers=headers,json=payload)
    assert response.status_code==201,response.text
    assert len(remote["calls"])==calls
    assert client.get("/api/teams/publications",headers=headers).json()[0]["status"]=="pending"
    remote["grade"]=True
    assert run_feedback_publications(engine,TeamsFeedbackAdapter(graph),config,Feedback,Enrollment)==1
    assert not any(method=="PATCH" for method,_ in remote["calls"])
    with Session(engine) as db:
        job=db.scalar(select(FeedbackPublication))
        assert job.status=="action_needed"
        job.status="pending";job.retry_at=datetime.now(timezone.utc)
        db.commit()
    remote["grade"]=False
    assert run_feedback_publications(engine,TeamsFeedbackAdapter(graph),config,Feedback,Enrollment)==1
    assert remote["published"]=="Exact teacher text"
    assert client.get("/api/teams/publications",headers=headers).json()[0]["status"]=="synced"
    assert run_feedback_publications(engine,TeamsFeedbackAdapter(graph),config,Feedback,Enrollment)==0
