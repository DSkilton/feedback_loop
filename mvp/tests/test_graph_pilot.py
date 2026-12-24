import json
import time
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import httpx
import pytest
from authlib.integrations.starlette_client import StarletteOAuth2App
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from mvp.api import Base, CohortAssignment, Enrollment, User, create_app, seed_demo
from mvp.entra import EntraConfig
from mvp.graph_pilot import load_graph_pilot, main
from mvp.teams import GRAPH_ROOT, GraphFailure, VerifiedSubmission, register_teams_routes

TENANT, SIGN_IN, READER, CLASS, ASSIGNMENT, TUTOR, LEARNER, OTHER = [
    f"aaaaaaaa-1111-2222-3333-{number:012}" for number in range(8)
]
ENDPOINT = "/api/teams/submissions?cohort_id=computing-26&assignment_id=java"
AVAILABLE = "/api/teams/available"
PATH = f"/education/classes/{CLASS}/assignments/{ASSIGNMENT}/submissions"
TOKEN = {"access_token": "synthetic-token", "token_type": "Bearer", "expires_in": 3600}
SUBMITTED = {"id": "work", "recipient": {"userId": LEARNER}, "status": "submitted"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    settings = {"tenant_id": TENANT, "client_id": READER, "approval": "TEST-26", "synthetic_only": True,
                "sharepoint_hosts": ["school.sharepoint.com"],
                "assignments": [{"cohort_id": "computing-26", "assignment_id": "java", "class_id": CLASS,
                                 "graph_assignment_id": ASSIGNMENT, "tutors": ["tutor-1"], "learners": ["learner-1"]}]}
    mapping = {TUTOR: {"user_id": "tutor-1", "role": "tutor"}, LEARNER: {"user_id": "learner-1", "role": "learner"},
               OTHER: {"user_id": "learner-2", "role": "learner"}}
    entra = EntraConfig(TENANT, SIGN_IN, "synthetic-oidc", "https://example.org/auth/callback", "a" * 32, mapping)
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(settings), encoding="utf-8")
    secret = tmp_path / "secret"
    secret.write_text("synthetic-reader\n", encoding="utf-8")
    monkeypatch.setenv("FEEDBACK_LOOP_GRAPH_PILOT_PATH", str(path))
    monkeypatch.setenv("FEEDBACK_LOOP_GRAPH_SECRET_FILE", str(secret))
    monkeypatch.setenv("FEEDBACK_LOOP_AUTH_MODE", "entra")
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local")
    monkeypatch.delenv("FEEDBACK_LOOP_DEMO_MODE", raising=False)
    return entra, settings, path


@pytest.fixture
def pilot(setup, tmp_path):
    entra, _, _ = setup
    calls, replies = [], []

    def mock(request):
        calls.append(request)
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json=TOKEN)
        return replies.pop(0)

    graph, config = load_graph_pilot(entra, transport=httpx.MockTransport(mock))
    engine = create_engine(f"sqlite:///{tmp_path/'pilot.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed_demo(db)
        db.commit()

    def database():
        with Session(engine) as db:
            yield db

    def actor(user_id: str = "tutor-1", db=Depends(database)):
        return db.get(User, user_id)

    app = FastAPI()
    register_teams_routes(app, database, actor, CohortAssignment, Enrollment, graph, config)
    with TestClient(app) as client, graph.client:
        yield client, graph, engine, calls, replies
    engine.dispose()


def page(*items, **extra):
    return httpx.Response(200, json={"value": items, **extra})


def test_reader_scopes_links_and_never_stores_verified_submission(pilot):
    client, graph, engine, calls, replies = pilot
    assert client.get(AVAILABLE).json() == {"enabled": True, "read_only": True,
                                            "assignments": [{"cohort_id": "computing-26", "assignment_id": "java"}]}
    assert not calls
    good = "https://school.sharepoint.com/work"
    urls = [good, good, "https://other.sharepoint.com/work", "https://school.sharepoint.com.evil.example/work",
            "http://school.sharepoint.com/work", "https://name@school.sharepoint.com", "https://school.sharepoint.com:9443",
            "https://[", "https://evil.example\\@school.sharepoint.com", "https://school.sharepoint.com/\nlink"]
    replies.extend([
        page({"id": "unapproved", "recipient": {"userId": OTHER}, "status": "submitted"},
             {"id": "group", "recipient": {"@odata.type": "#microsoft.graph.educationSubmissionGroupRecipient", "userId": LEARNER}},
             **{"@odata.nextLink": GRAPH_ROOT + PATH + "?$skiptoken=opaque"}),
        page(SUBMITTED), page(*[{"resource": {"webUrl": link}} for link in urls]), page()
    ])
    response = client.post(ENDPOINT)
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.json() == {"rows": [{"learner_id": "learner-1", "status": "submitted", "links": [good]}]}
    assert client.post(ENDPOINT).json() == {"rows": [{"learner_id": "learner-1", "status": "no_submission", "links": []}]}
    assert len(calls) == 5
    assert str(calls[0].url) == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
    assert calls[0].method == "POST" and "Authorization" not in calls[0].headers
    assert parse_qs(calls[0].content.decode()) == {"client_id": [READER], "client_secret": ["synthetic-reader"],
                                                   "scope": ["https://graph.microsoft.com/.default"], "grant_type": ["client_credentials"]}
    assert all(r.method == "GET" and r.url.host == "graph.microsoft.com" and not r.content
               and r.headers["Authorization"] == "Bearer synthetic-token" for r in calls[1:])
    assert calls[1].url.params["$select"] == "id,recipient,status"
    assert str(calls[3].url) == GRAPH_ROOT + PATH + "/work/submittedResources?$select=resource"
    with Session(engine) as db:
        assert db.scalar(select(VerifiedSubmission)) is None


def test_wrong_roles_and_memberships_never_reach_graph(pilot, setup):
    client, graph, engine, calls, _ = pilot
    for user in ("tutor-2", "learner-1"):
        assert client.get(AVAILABLE, params={"user_id": user}).json()["assignments"] == []
        assert client.post(ENDPOINT + "&user_id=" + user).status_code == 403
    assert client.post(ENDPOINT.replace("java", "unknown")).status_code == 403
    mapping = setup[0].allowlist
    mapping[TUTOR]["cohorts"] = ["other"]
    assert client.post(ENDPOINT).status_code == 403
    mapping[TUTOR].pop("cohorts")
    mapping[LEARNER]["role"] = "tutor"
    assert client.post(ENDPOINT).status_code == 403
    mapping[LEARNER]["role"] = "learner"
    mapping[LEARNER]["cohorts"] = ["other"]
    assert client.post(ENDPOINT).status_code == 403
    mapping[LEARNER].pop("cohorts")
    mapping[LEARNER] = mapping.pop(OTHER)
    assert client.post(ENDPOINT).status_code == 403
    mapping[LEARNER]["user_id"] = "learner-1"
    with Session(engine) as db:
        db.execute(delete(Enrollment).where(Enrollment.user_id == "learner-1"))
        db.commit()
    assert client.post(ENDPOINT).status_code == 403
    assert not calls


def test_revocation_during_request_discards_results(pilot, setup, monkeypatch):
    client, graph, _, _, _ = pilot

    def revoke(path):
        setup[0].allowlist.pop(LEARNER)
        return [dict(SUBMITTED, status="working")]

    monkeypatch.setattr(graph, "list", revoke)
    assert client.post(ENDPOINT).status_code == 403


@pytest.mark.parametrize("method,path", [
    ("POST", PATH), ("PATCH", PATH), ("GET", PATH + "/work/outcomes"), ("GET", PATH.replace(CLASS, OTHER)),
    ("GET", PATH + "?$select=outcomes"), ("GET", PATH + "?$expand=outcomes"), ("GET", PATH + "/../submittedResources"),
    ("GET", "https://example.org" + PATH), ("GET", PATH + "/%2e%2e/submittedResources")
])
def test_reader_refuses_unapproved_operations(setup, method, path):
    graph, _ = load_graph_pilot(setup[0], transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request")))
    with graph.client, pytest.raises(GraphFailure):
        graph.request(method, path)


@pytest.mark.parametrize("link", ["https://example.org/?next", GRAPH_ROOT + PATH.replace(CLASS, OTHER) + "?$skip=1",
                                  GRAPH_ROOT + PATH + "?$expand=outcomes", 42])
def test_pagination_cannot_change_scope(pilot, link):
    client, _, _, calls, replies = pilot
    replies.append(page(**{"@odata.nextLink": link}))
    assert client.post(ENDPOINT).status_code == 502
    assert len(calls) == 2


def test_throttling_malformed_results_and_redirects(pilot):
    client, _, _, _, replies = pilot
    replies.extend([httpx.Response(429, text="private", headers={"Retry-After": "30"}), httpx.Response(200, text="private"),
                    httpx.Response(302, headers={"Location": "https://example.org/"}), page(dict(SUBMITTED, id="..")),
                    page(SUBMITTED, SUBMITTED), page(SUBMITTED, dict(SUBMITTED, recipient={"userId": OTHER})),
                    httpx.Response(200, json={"value": {}})])
    response = client.post(ENDPOINT)
    assert response.status_code == 503 and response.headers["Retry-After"] == "30" and "private" not in response.text
    for _ in range(6):
        response = client.post(ENDPOINT)
        assert response.status_code == 502 and "private" not in response.text


@pytest.mark.parametrize("change", [
    {"tenant_id": OTHER}, {"client_id": SIGN_IN}, {"synthetic_only": False}, {"synthetic_only": 1}, {"approval": ""},
    {"sharepoint_hosts": ["*.sharepoint.com"]}, {"graph_host": "example.org"}, {"assignments": []}
])
def test_rejects_unapproved_configuration(setup, change):
    entra, settings, path = setup
    path.write_text(json.dumps({**settings, **change}), encoding="utf-8")
    with pytest.raises(ValueError, match="unapproved"):
        load_graph_pilot(entra)


@pytest.mark.parametrize("change", [
    {"class_id": ".."}, {"graph_assignment_id": "../other"}, {"learners": ["tutor-1"]},
    {"learners": ["learner-1", "learner-1"]}, {"tutors": ["learner-1"]}, {"tutors": ["missing"]}
])
def test_rejects_untrusted_assignment_or_role(setup, change):
    entra, settings, path = setup
    settings["assignments"][0].update(change)
    path.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ValueError, match="unapproved"):
        load_graph_pilot(entra)


def test_cannot_reuse_assignment_or_class_across_cohorts(setup):
    entra, settings, path = setup
    original = settings["assignments"][0]
    for change in ({"assignment_id": "other"}, {"cohort_id": "other", "graph_assignment_id": OTHER}):
        settings["assignments"] = [original, dict(original, **change)]
        path.write_text(json.dumps(settings), encoding="utf-8")
        with pytest.raises(ValueError):
            load_graph_pilot(entra)


def test_pilot_is_opt_in_and_needs_both_files_and_entra(setup, monkeypatch):
    with pytest.raises(ValueError):
        load_graph_pilot(None)
    monkeypatch.setenv("FEEDBACK_LOOP_DEMO_MODE", "1")
    with pytest.raises(ValueError):
        load_graph_pilot(setup[0])
    monkeypatch.delenv("FEEDBACK_LOOP_DEMO_MODE")
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "staging")
    with pytest.raises(ValueError):
        load_graph_pilot(setup[0])
    monkeypatch.delenv("FEEDBACK_LOOP_DEPLOYMENT_MODE")
    monkeypatch.delenv("FEEDBACK_LOOP_GRAPH_SECRET_FILE")
    with pytest.raises(ValueError):
        load_graph_pilot(setup[0])
    monkeypatch.delenv("FEEDBACK_LOOP_GRAPH_PILOT_PATH")
    assert load_graph_pilot(None) == (None, None)


def test_offline_check_and_explicit_probe(setup, monkeypatch, capsys):
    calls = []

    def mock(request):
        calls.append(request)
        return httpx.Response(200, json=TOKEN) if request.method == "POST" else page({"id": "private"})

    monkeypatch.setattr(EntraConfig, "from_env", lambda: setup[0])
    monkeypatch.setattr("mvp.graph_pilot.load_graph_pilot", lambda entra: load_graph_pilot(entra, transport=httpx.MockTransport(mock)))
    main([])
    with pytest.raises(SystemExit):
        main(["--probe", "--cohort-id", "other", "--assignment-id", "java"])
    assert not calls
    main(["--probe", "--cohort-id", "computing-26", "--assignment-id", "java"])
    assert len(calls) == 2 and calls[-1].method == "GET"
    assert str(calls[-1].url) == GRAPH_ROOT + PATH + "?$select=id&$top=1"
    output = capsys.readouterr()
    assert "succeeded" in output.out and "private" not in output.out + output.err


def test_env_startup_with_simulated_entra_sign_in_and_read_only_shutdown(setup, tmp_path, monkeypatch):
    entra, _, _ = setup
    identities = tmp_path / "identities.json"
    identities.write_text(json.dumps(entra.allowlist), encoding="utf-8")
    for name, value in {
        "ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": SIGN_IN, "ENTRA_ALLOWLIST_PATH": str(identities),
        "ENTRA_REDIRECT_URI": entra.redirect_uri, "ENTRA_CLIENT_SECRET": entra.client_secret,
        "SESSION_SECRET": entra.session_secret,
    }.items():
        monkeypatch.setenv("FEEDBACK_LOOP_" + name, value)
    claims = {"aud": SIGN_IN, "tid": TENANT, "oid": TUTOR, "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
              "roles": ["Feedback.Tutor"], "exp": int(time.time()) + 300}
    monkeypatch.setattr(StarletteOAuth2App, "authorize_access_token", AsyncMock(return_value={"userinfo": claims}))
    calls, clients = [], []

    def mock(request):
        calls.append(request)
        return httpx.Response(200, json=TOKEN) if request.method == "POST" else page(dict(SUBMITTED, status="working"))

    def load(config):
        graph, approved = load_graph_pilot(config, transport=httpx.MockTransport(mock))
        clients.append(graph.client)
        return graph, approved

    monkeypatch.setattr("mvp.api.load_graph_pilot", load)
    url = f"sqlite:///{tmp_path/'application.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed_demo(db)
        db.commit()
    engine.dispose()
    app = create_app(db_url=url, demo_mode=False)
    with TestClient(app, base_url="https://example.org", follow_redirects=False) as client:
        assert client.get(AVAILABLE, headers={"X-Demo-User": "tutor-1"}).status_code == 401
        assert client.get("/auth/callback").status_code == 303
        info = client.get("/api/bootstrap").json()
        assert info["teams_enabled"] and info["teams_read_only"]
        headers = {"X-CSRF-Token": info["csrf_token"]}
        assert client.post(ENDPOINT).status_code == 403
        assert not calls
        assert client.post(ENDPOINT, headers=headers).json()["rows"][0]["status"] == "working"
        payload = {"cohort_id": "computing-26", "assignment_id": "java", "learner_id": "learner-1",
                   "feedback_text": "Teacher text", "teams_reference": "Sample assignment",
                   "teams_publish_requested": True, "feedback_required": False}
        assert client.post("/api/threads", headers=headers, json=payload).status_code == 503
        assert client.get("/api/teams/publications").json() == []
        assert not client.get("/api/teams/activity-preference").json()["available"]
        assert len(calls) == 2 and not clients[0].is_closed
    assert clients[0].is_closed


@pytest.mark.parametrize("options", [
    {"demo_mode": True}, {"auth_mode": "disabled"},
    {"auth_mode": "entra", "teams_config": object()}, {"auth_mode": "entra", "teams_graph": object()},
    {"auth_mode": "entra", "activity_config": object()},
])
def test_mixed_configuration_cannot_enable_the_pilot(monkeypatch, options):
    monkeypatch.setenv("FEEDBACK_LOOP_GRAPH_SECRET_FILE", "")
    monkeypatch.delenv("FEEDBACK_LOOP_AUTH_MODE", raising=False)
    monkeypatch.delenv("FEEDBACK_LOOP_DEMO_MODE", raising=False)
    with pytest.raises(ValueError, match="requires Entra sign-in"):
        create_app(**options)


def test_individual_lookup_rejects_unmapped_learner_before_graph(pilot):
    client, graph, engine, calls, replies = pilot
    assert client.post(ENDPOINT + "&learner_id=learner-2").status_code == 403
    assert not calls
    replies.extend([page(SUBMITTED, {"id": "other", "recipient": {"userId": OTHER}, "status": "submitted"}), page()])
    response = client.post(ENDPOINT + "&learner_id=learner-1")
    assert response.json() == {"rows": [{"learner_id": "learner-1", "status": "submitted", "links": []}]}
    assert len(calls) == 3
    assert calls[-1].url.path.endswith("/work/submittedResources")
