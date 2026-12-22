from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from mvp.api import Assignment, Cohort, Course, Enrollment, User, create_app
from mvp.organisation import CourseCoordinator, CourseDepartment, Department, Faculty
from mvp.verification import AssignmentRevision, VerificationEvent, due_iv_reminders


@pytest.fixture
def workspace(tmp_path):
    url = f"sqlite:///{tmp_path / 'iv.db'}"
    client = TestClient(create_app(db_url=url, demo_mode=True))
    engine = create_engine(url)
    with Session(engine) as db:
        db.add_all([User(id="alt", name="Alternative IV", role="tutor"),
                    User(id="outsider", name="Unallocated Tutor", role="tutor"),
                    Course(id="another", title="Another Course"),
                    Faculty(id="digital", title="Digital")])
        db.flush()
        db.add_all([Department(id="games", faculty_id="digital", title="Games"),
                    Department(id="media", faculty_id="digital", title="Media")])
        db.flush()
        db.add_all([CourseDepartment(course_id="computing", department_id=d, academic_year="2026/27") for d in ("games", "media")])
        db.add_all([CourseCoordinator(course_id="computing", academic_year="2026/27", staff_id="tutor-2"),
                    CourseCoordinator(course_id="another", academic_year="2026/27", staff_id="alt")])
        db.commit()
    return client, engine


def identity(client, key):
    client.headers["X-Demo-User"] = key


def create(client):
    identity(client, "tutor-1")
    response = client.post("/api/verification", json={"cohort_id":"computing-26", "title":"Verified assignment", "module":"Computing", "brief":"Build an application."})
    assert response.status_code == 201, response.text
    return response.json()


def action(client, row, name, **fields):
    return client.post(f"/api/verification/{row['id']}/{name}", json={"expected_version":row["version"], **fields})


def submit(client, row, verifier="tutor-2"):
    return action(client, row, "submit", verifier_id=verifier, review_due=date.today().isoformat())


def test_full_workflow_and_exact_revision_release(workspace):
    client, engine = workspace
    row = create(client)
    assert [c["id"] for c in row["candidates"]] == ["tutor-2"]
    assert action(client, row, "release").status_code == 409
    assert submit(client, row, "alt").status_code == 422
    assert submit(client, row, "tutor-1").status_code == 422
    awaiting = submit(client, row).json()
    identity(client, "learner-1")
    assert not client.get("/api/verification").json()["assignments"]
    assert action(client, awaiting, "decision", decision="approved", note="Good work").status_code == 403
    identity(client, "tutor-1")
    assert action(client, awaiting, "decision", decision="approved", note="Good work").status_code == 403
    identity(client, "tutor-2")
    assert client.get("/api/verification").json()["notices"][0]["kind"] == "iv_requested"
    assert action(client, awaiting, "decision", decision="approved", note="   ").status_code == 422
    approved = action(client, awaiting, "decision", decision="approved", note="Independent review complete.").json()
    assert approved["approved_revision"] == 1
    identity(client, "tutor-1")
    edit = client.put(f"/api/verification/{row['id']}", json={"expected_version":approved["version"], "title":"Changed assignment", "module":"Computing", "brief":"New content."}).json()
    assert edit["revision"] == 2 and edit["approved_revision"] is None
    assert action(client, approved, "release").status_code == 409
    awaiting = submit(client, edit).json()
    identity(client, "tutor-2")
    assert action(client, awaiting, "decision", decision="approved", note="Reviewed revised assignment.").status_code == 200
    approved = client.get("/api/verification").json()["assignments"][0]
    identity(client, "tutor-1")
    released = action(client, approved, "release")
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "released"
    assert action(client, approved, "release").status_code == 409
    assert row["id"] in {a["id"] for a in client.get("/api/bootstrap").json()["assignments"]}
    identity(client, "learner-1")
    visible = client.get("/api/verification").json()["assignments"]
    assert len(visible) == 1 and visible[0]["brief"] == "New content."
    assert "history" not in visible[0]
    identity(client, "learner-3")
    assert not client.get("/api/verification").json()["assignments"]
    with Session(engine) as db:
        assert db.get(Assignment, row["id"]).title == "Changed assignment"
        assert len(db.scalars(select(AssignmentRevision)).all()) == 2
        assert db.scalars(select(VerificationEvent).where(VerificationEvent.action == "released")).one().revision == 2


def test_conflict_alternative_revocation_and_amendments(workspace):
    client, engine = workspace
    row = create(client)
    with Session(engine) as db:
        db.add(Enrollment(cohort_id="computing-26", user_id="tutor-2", member_role="tutor"))
        db.commit()
    assert submit(client, row, "tutor-2").status_code == 422
    assert submit(client, row, "outsider").status_code == 422
    awaiting = submit(client, row, "alt").json()
    identity(client, "alt")
    outcome = action(client, awaiting, "decision", decision="amendments_required", note="Clarify the submission criteria.").json()
    assert outcome["status"] == "amendments_required"
    identity(client, "tutor-1")
    assert action(client, outcome, "release").status_code == 409
    edit = client.put(f"/api/verification/{row['id']}", json={"expected_version":outcome["version"], "title":"Revised", "module":"Computing", "brief":"Clarified criteria."}).json()
    awaiting = submit(client, edit, "alt").json()
    identity(client, "alt")
    approved = action(client, awaiting, "decision", decision="approved", note="Amendments addressed.").json()
    with Session(engine) as db:
        db.execute(delete(CourseCoordinator).where(CourseCoordinator.staff_id == "alt"))
        db.commit()
    assert client.get("/api/verification").json()["assignments"] == []
    identity(client, "tutor-1")
    assert action(client, approved, "release").status_code == 409


def test_version_conflict_and_due_notifications(workspace):
    client, engine = workspace
    row = create(client)
    awaiting = submit(client, row).json()
    assert client.put(f"/api/verification/{row['id']}", json={"expected_version":row["version"], "title":"Stale", "module":"Computing", "brief":"Stale content"}).status_code == 409
    with Session(engine) as db:
        assert due_iv_reminders(db, User, Cohort, Enrollment, today=date.today() + timedelta(days=1)) == 1
        db.commit()
        assert due_iv_reminders(db, User, Cohort, Enrollment, today=date.today() + timedelta(days=1)) == 0
    identity(client, "tutor-2")
    notices = client.get("/api/verification").json()["notices"]
    assert {item["kind"] for item in notices} == {"iv_requested", "iv_deadline"}
    assert client.post(f"/api/verification/notices/{notices[0]['id']}/read").status_code == 200
    identity(client, "outsider")
    assert client.post(f"/api/verification/notices/{notices[0]['id']}/read").status_code == 404
    assert client.get("/api/verification").json()["assignments"] == []
    identity(client, "tutor-2")
    assert action(client, awaiting, "decision", decision="approved", note="Reviewed independently.").status_code == 200
