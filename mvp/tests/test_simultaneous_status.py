import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from mvp import api
from mvp.notifications import Notification
from mvp.reconciliation import ReportReconciliationService


@pytest.fixture(params=["sqlite", "postgres"] if os.getenv("FEEDBACK_LOOP_TEST_PORT") else ["sqlite"])
def engine(request, tmp_path):
    if request.param == "sqlite":
        database = create_engine(f"sqlite:///{tmp_path / 'parallel.db'}", connect_args={"check_same_thread": False})
        try:
            yield database
        finally:
            database.dispose()
        return

    port = int(os.environ["FEEDBACK_LOOP_TEST_PORT"])
    url = f"postgresql+psycopg://postgres:synthetic-ci-only@127.0.0.1:{port}/feedback_conflict_test"
    owner = create_engine(url)
    schema = "parallel_" + uuid4().hex
    with owner.begin() as conn:
        conn.execute(CreateSchema(schema))
    database = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield database
    finally:
        database.dispose()
        with owner.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))
        owner.dispose()


@pytest.mark.parametrize("initial,actor,command", [
    ("READY_FOR_REVIEW", "tutor", {"status": "CLOSED", "judgement": "good", "review_note": "Both cases now pass."}),
    ("INFORMATION", "tutor", {"status": "CLOSED"}),
    ("IN_PROGRESS", "learner", {"status": "READY_FOR_REVIEW", "progress_note": "I reran the tests."}),
])
def test_only_one_simultaneous_submission_commits(engine, monkeypatch, initial, actor, command):
    monkeypatch.setattr(api, "create_engine", lambda *args, **kwargs: engine)
    app = api.create_app(db_url=str(engine.url), demo_mode=True, seed=False)
    with Session(engine) as db, db.begin():
        db.add_all([api.User(id=role, name=role, role=role) for role in ("learner", "tutor")])
        db.add(api.Assignment(id="a", module="Computing", title="Testing"))
        db.add(api.Course(id="c", title="Synthetic"))
        db.flush()
        db.add(api.Cohort(id="group", course_id="c", name="Synthetic", academic_year="2026/27"))
        db.flush()
        db.add_all([api.Enrollment(user_id=role, cohort_id="group", member_role=role) for role in ("learner", "tutor")])
        thread = api.Feedback(learner_id="learner", tutor_id="tutor", assignment_id="a", cohort_id="group",
                              status=initial, feedback_required=initial != "INFORMATION", feedback_text="Test", teams_reference="Fixture")
        db.add(thread)
        db.flush()
        fid = thread.id
        api.AggregateReportReadModel().rebuild(db, api.Feedback)

    barrier = Barrier(2, timeout=12)

    def wait_before_write(conn, cursor, statement, parameters, context, many):
        if statement.upper().startswith("UPDATE MVP_FEEDBACK SET"):
            barrier.wait()

    def submit():
        with TestClient(app, headers={"X-Demo-User": actor}) as client:
            return client.post(f"/api/threads/{fid}/status", json={**command, "expected_version": 1})

    event.listen(engine, "before_cursor_execute", wait_before_write)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(submit) for _ in range(2)]
            assert sorted(result.result().status_code for result in results) == [200, 409]
    finally:
        event.remove(engine, "before_cursor_execute", wait_before_write)

    assert submit().status_code == 409
    with Session(engine) as db:
        current = db.get(api.Feedback, fid)
        assert (current.version, current.status) == (2, command["status"])
        for model in (api.StructuredFeedbackEvent, api.Event, Notification):
            assert db.scalar(select(func.count()).select_from(model)) == 1
        assert db.scalar(select(func.count()).select_from(api.FeedbackReview)) == int("judgement" in command)
        assert db.scalar(select(func.count()).select_from(api.Note)) == int(initial != "INFORMATION")
        assert ReportReconciliationService().compare(db, api.Feedback)["consistent"]
