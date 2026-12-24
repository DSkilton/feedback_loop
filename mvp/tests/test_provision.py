import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from authlib.integrations.starlette_client import StarletteOAuth2App
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from mvp.api import Base, create_app
from mvp.entra import EntraConfig, approved_identity, read_mapping, session_identity
from mvp.provision import main, run
from mvp.tests.test_entra import CLIENT, OID, TENANT, claims

OTHER = "aaaaaaab-1111-4444-bbbb-123456789abc"


def profile(**changes):
    result = {"name": "Synthetic Tutor", "role": "tutor", "user_id": "staff-1", "cohorts": ["computing-26"],
              "enabled": True, "valid_from": "2020-01-01", "valid_until": "2099-12-31"}
    return {**result, **changes}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({OID: profile()}))
    database = tmp_path / "pilot.db"
    url = f"sqlite:///{database}"
    create_app(db_url=url, demo_mode=True)
    for key, value in {
        "ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": CLIENT, "ENTRA_CLIENT_SECRET": "synthetic-client-only",
        "SESSION_SECRET": "synthetic-session-key-at-least-32-characters", "ENTRA_ALLOWLIST_PATH": str(path),
        "ENTRA_REDIRECT_URI": "https://test.invalid/auth/callback", "ORGANISATION_ADMIN_USERS": "admin-1",
    }.items():
        monkeypatch.setenv("FEEDBACK_LOOP_" + key, value)

    def command(approval=None):
        return run(url, path, TENANT, "admin-1", approval)
    return path, database, command


@pytest.mark.parametrize("bad", [
    profile(cohorts=[]), profile(enabled=1), profile(valid_until="2019-01-01"),
    profile(role="admin"), profile(cohorts=["a", "a"]), profile(user_id=""), profile(unexpected=True),
])
def test_invalid_profiles_are_denied(setup, bad):
    path, _, provision = setup
    path.write_text(json.dumps({OID: bad}))
    with pytest.raises(ValueError, match="mapping"):
        provision()


def test_duplicate_mappings_and_ambiguous_claims_are_denied(setup):
    path, _, _ = setup
    config = EntraConfig.from_env()
    with pytest.raises(ValueError):
        approved_identity(claims(roles=["Feedback.Tutor", "Feedback.Learner"]), config)
    for raw in [json.dumps({OID: profile(), OTHER: profile()}),
                json.dumps({OTHER.upper(): profile(), OTHER: profile(user_id="other")}),
                '{"' + OID + '":{}, "' + OID + '":' + json.dumps(profile()) + '}']:
        path.write_text(raw)
        with pytest.raises(ValueError):
            read_mapping(path)
    yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    path.write_text(json.dumps({OID: profile(valid_until=yesterday.isoformat())}))
    assert config.active_mapping() == {}
    with pytest.raises(ValueError):
        approved_identity(claims(), config)


def test_preview_reconcile_and_offboard(setup):
    path, database, provision = setup
    initial = provision()
    assert initial["new_accounts"] == initial["memberships_added"] == 1
    assert "Synthetic" not in str(initial) and OID not in str(initial)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT id FROM mvp_users WHERE id='staff-1'").fetchone() is None
    provision(initial["preview"])
    assert provision()["changed_profiles"] == 0
    with pytest.raises(ValueError, match="new preview"):
        provision(initial["preview"])
    path.write_text(json.dumps({OID: profile(cohorts=["web-26"])}))
    second = provision()
    assert second["memberships_removed"] == second["memberships_added"] == 1
    provision(second["preview"])
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT cohort_id FROM mvp_enrolments WHERE user_id='staff-1'").fetchall() == [("web-26",)]
    path.write_text(json.dumps({OID: profile(enabled=False)}))
    assert provision(provision()["preview"])["memberships_removed"] == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT count(*) FROM mvp_enrolments WHERE user_id='staff-1'").fetchone()[0] == 0
        history = db.execute("SELECT after_json FROM mvp_organisation_changes WHERE action='entra_provision'").fetchall()
        assert len(history) == 3 and OID not in str(history) and "Synthetic Tutor" not in str(history)


def test_operator_restrictions_stale_file_and_no_reassignment(setup, monkeypatch):
    path, _, provision = setup
    first = provision()["preview"]
    path.write_text(json.dumps({OID: profile(cohorts=["web-26"])}))
    with pytest.raises(ValueError, match="new preview"):
        provision(first)
    provision(provision()["preview"])
    for data in ({OID: profile(role="learner")}, {OID: profile(user_id="new-1")}, {OTHER: profile()},
                 {OID: profile(cohorts=["missing"])}):
        path.write_text(json.dumps(data))
        with pytest.raises(ValueError):
            provision()
    monkeypatch.delenv("FEEDBACK_LOOP_ORGANISATION_ADMIN_USERS")
    with pytest.raises(ValueError, match="operator"):
        provision()


def test_old_or_expired_sessions_and_missing_mapping_fail_closed(setup):
    path, _, _ = setup
    config = EntraConfig.from_env()
    identity = approved_identity(claims(), config)
    request = SimpleNamespace(session=identity)
    assert session_identity(request, config) is None
    identity.update(revision=config.revision(config.current_mapping()), expires=int(time.time()) - 1)
    assert session_identity(request, config) is None
    identity["expires"] = int(time.time()) + 120
    assert session_identity(request, config)["oid"] == OID
    path.unlink()
    assert session_identity(request, config) is None


def test_simulated_oidc_requires_current_binding_even_after_new_sign_in(setup, monkeypatch):
    path, database, provision = setup
    provision(provision()["preview"])
    token = {"userinfo": claims(exp=int(time.time()) + 600)}
    monkeypatch.setattr(StarletteOAuth2App, "authorize_access_token", AsyncMock(return_value=token))
    app = create_app(db_url=f"sqlite:///{database}", demo_mode=False, auth_mode="entra")
    with TestClient(app, base_url="https://test.invalid", follow_redirects=False) as client:
        signed_in = client.get("/auth/callback")
        assert signed_in.status_code == 303
        assert "httponly" in signed_in.headers["set-cookie"].lower() and "secure" in signed_in.headers["set-cookie"].lower()
        info = client.get("/api/bootstrap").json()
        assert info["user"]["id"] == "staff-1"
        assert [row["id"] for row in info["cohorts"]] == ["computing-26"]
        assert client.post("/auth/logout").status_code == 403
        path.write_text(json.dumps({OID: profile(enabled=False)}))
        assert client.get("/api/bootstrap").status_code == 401
        assert client.get("/auth/callback").status_code == 403
        path.write_text(json.dumps({OID: profile(cohorts=["web-26"])}))
        assert client.get("/auth/callback").status_code == 303
        assert client.get("/api/bootstrap").status_code == 403
        provision(provision()["preview"])
        info = client.get("/api/bootstrap").json()
        assert [row["id"] for row in info["cohorts"]] == ["web-26"]
        path.write_text(json.dumps({OID: {"user_id": "staff-1", "role": "tutor"}}))
        assert client.get("/auth/callback").status_code == 303
        assert client.get("/api/bootstrap").status_code == 403
        path.write_text(json.dumps({OID: profile(cohorts=["web-26"])}))
        assert client.get("/auth/callback").status_code == 303
        info = client.get("/api/bootstrap").json()
        assert client.post("/auth/logout", headers={"X-CSRF-Token": info["csrf_token"]}).is_success
        assert client.get("/api/bootstrap").status_code == 401


def test_cli_requires_explicit_database_and_preview(setup, monkeypatch, capsys):
    _, database, _ = setup
    monkeypatch.setenv("FEEDBACK_LOOP_PROVISION_OPERATOR", "admin-1")
    monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", f"sqlite:///{database}")
    monkeypatch.delenv("FEEDBACK_LOOP_PROVISION_DB_URL", raising=False)
    monkeypatch.setattr("sys.argv", ["provision"])
    monkeypatch.setenv("FEEDBACK_LOOP_SCHEMA_ONLY", "1")
    with pytest.raises(SystemExit):
        main()
    monkeypatch.setenv("FEEDBACK_LOOP_PROVISION_DB_URL", f"sqlite:///{database}")
    main()
    preview = json.loads(capsys.readouterr().out)["preview"]
    monkeypatch.setattr("sys.argv", ["provision", "--apply", preview])
    main()
    assert json.loads(capsys.readouterr().out)["new_accounts"] == 1
    for mode in ("staging", "production"):
        monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", mode)
        with pytest.raises(SystemExit):
            main()


@pytest.mark.parametrize("target", [
    "postgresql+psycopg://feedback_runtime@localhost/feedback",
    "postgresql+psycopg://feedback_provision@localhost/feedback?options=override",
])
def test_unapproved_connections_are_rejected_before_connecting(tmp_path, target):
    with pytest.raises(ValueError, match="dedicated"):
        run(target, tmp_path / "unused.json", TENANT, "admin-1")


@pytest.mark.skipif(os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("FEEDBACK_LOOP_TEST_PORT"),
                    reason="Requires the disposable PostgreSQL CI service")
def test_staging_rejects_excessive_provisioning_grants(setup, monkeypatch):
    path, _, _ = setup
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "staging")
    port = int(os.environ["FEEDBACK_LOOP_TEST_PORT"])
    service = make_url(f"postgresql+psycopg://postgres:synthetic-ci-only@127.0.0.1:{port}/feedback_conflict_test")
    database = service.set(database="feedback_provision_test")
    login = database.set(username="feedback_provision", password="synthetic-ci-only")
    admin = create_engine(service, isolation_level="AUTOCOMMIT")
    owner = create_engine(database)
    created_login = False
    with admin.connect() as conn:
        conn.execute(text("CREATE DATABASE feedback_provision_test"))
    try:
        Base.metadata.create_all(owner)
        with owner.begin() as conn:
            for statement in (
                "CREATE ROLE feedback_provision LOGIN PASSWORD 'synthetic-ci-only'",
                "REVOKE ALL ON DATABASE feedback_provision_test FROM PUBLIC",
                "REVOKE ALL ON SCHEMA public FROM PUBLIC",
                "GRANT CONNECT ON DATABASE feedback_provision_test TO feedback_provision",
                "GRANT USAGE ON SCHEMA public TO feedback_provision",
                "GRANT SELECT ON mvp_cohorts TO feedback_provision",
                "GRANT SELECT, INSERT ON mvp_users, mvp_enrolments, mvp_organisation_changes TO feedback_provision",
                "GRANT DELETE ON mvp_enrolments TO feedback_provision",
                "GRANT USAGE ON SEQUENCE mvp_enrolments_id_seq, mvp_organisation_changes_id_seq TO feedback_provision",
                "INSERT INTO mvp_users (id, name, role) VALUES ('admin-1', 'Synthetic operator', 'admin')",
                "INSERT INTO mvp_courses (id, title) VALUES ('course', 'Synthetic')",
                "INSERT INTO mvp_cohorts (id, course_id, name, academic_year) VALUES ('computing-26', 'course', 'Synthetic', '2026/27')",
            ):
                conn.execute(text(statement))
        created_login = True
        learner = profile(user_id="student-1", role="learner", name="Synthetic learner")
        for enabled, expected in [(True, "memberships_added"), (False, "memberships_removed")]:
            path.write_text(json.dumps({OID: {**learner, "enabled": enabled}}))
            preview = run(login, path, TENANT, "admin-1")
            assert run(login, path, TENANT, "admin-1", preview["preview"])[expected] == 1
        with owner.begin() as conn:
            conn.execute(text("GRANT UPDATE (role) ON mvp_users TO feedback_provision"))
        with pytest.raises(ValueError, match="unexpected privileges"):
            run(login, path, TENANT, "admin-1")
    finally:
        owner.dispose()
        with admin.connect() as conn:
            conn.execute(text("DROP DATABASE feedback_provision_test"))
            if created_login:
                conn.execute(text("DROP ROLE feedback_provision"))
        admin.dispose()
