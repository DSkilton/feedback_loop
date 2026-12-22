import httpx
from fastapi.testclient import TestClient

from mvp.api import create_app
from mvp.teams import ClassBinding,GraphClient,TeamsConfiguration


def test_graph_reads_verified_recipient_and_safe_links(tmp_path):
    requests=[]
    def mock(request):
        requests.append(request)
        if request.url.path.endswith("/submittedResources"):
            return httpx.Response(200,json={"value":[{"resource":{"webUrl":"https://test.sharepoint.com/work"}},{"resource":{"webUrl":"https://evil.example/work"}}]})
        if "next" in request.url.params:
            return httpx.Response(200,json={"value":[{"id":"other","recipient":{"userId":"outsider"},"status":"submitted"}]})
        return httpx.Response(200,json={"value":[{"id":"submission","recipient":{"userId":"object-1"},"status":"submitted"}],"@odata.nextLink":"https://graph.microsoft.com/v1.0/education/classes/class/assignments/assignment/submissions?next=1"})
    graph=GraphClient(httpx.Client(transport=httpx.MockTransport(mock)),lambda:"synthetic-token")
    config=TeamsConfiguration({("computing-26","java"):ClassBinding("class","assignment")},{"learner-1":"object-1"})
    client=TestClient(create_app(db_url=f"sqlite:///{tmp_path/'graph.db'}",demo_mode=True,teams_graph=graph,teams_config=config))
    endpoint="/api/teams/submissions?cohort_id=computing-26&assignment_id=java"
    assert client.post(endpoint,headers={"X-Demo-User":"tutor-2"}).status_code==403
    assert not requests
    assert client.post(endpoint,headers={"X-Demo-User":"tutor-1"}).json()["rows"]==[
        {"learner_id":"learner-1","status":"submitted","links":["https://test.sharepoint.com/work"]},
        {"learner_id":"learner-2","status":"no_submission","links":[]}]
    assert len(requests)==3
    assert all(r.headers["Authorization"]=="Bearer synthetic-token" for r in requests)


def test_disabled_and_throttled(tmp_path):
    endpoint="/api/teams/submissions?cohort_id=computing-26&assignment_id=java"
    headers={"X-Demo-User":"tutor-1"}
    client=TestClient(create_app(db_url=f"sqlite:///{tmp_path/'disabled.db'}",demo_mode=True))
    assert client.post(endpoint,headers=headers).status_code==503
    graph=GraphClient(httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(429,headers={"Retry-After":"30"}))),lambda:"test")
    config=TeamsConfiguration({("computing-26","java"):ClassBinding("class","assignment")},{})
    client=TestClient(create_app(db_url=f"sqlite:///{tmp_path/'throttled.db'}",demo_mode=True,teams_graph=graph,teams_config=config))
    response=client.post(endpoint,headers=headers)
    assert response.status_code==503 and response.headers["Retry-After"]=="30"
