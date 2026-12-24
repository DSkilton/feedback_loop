import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mvp.api import Evidence, Feedback, create_app
from mvp.retention import RetentionPolicy, run


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / "retention.db"
    url = f"sqlite:///{path}"
    create_app(db_url=url, demo_mode=True)
    old = datetime.now(timezone.utc) - timedelta(days=200)
    with Session(create_engine(url)) as db, db.begin():
        for fid in (1, 2, 3, 4, 5, 6):
            row = db.get(Feedback, fid)
            if fid != 1:
                row.status = "CLOSED"
            row.closed_at = datetime.now(timezone.utc) if fid == 2 else old
            if fid == 4:
                row.cohort_id = "web-26"
            db.add(Evidence(feedback_id=fid, author_id=row.learner_id, digest="synthetic",
                            data=b"private", filename="sensitive.txt", media_type="text/plain",
                            created_at=datetime.now(timezone.utc) if fid == 6 else old))
    policy = RetentionPolicy(cohort="computing-26", closed_days=90, hold_feedback_ids=[3], reference="TEST-1")
    return path, url, policy


def test_preview_and_audited_deletion_only_affect_eligible_closed_work(sample):
    path, url, policy = sample
    report = run(url, policy, "admin-1", None)
    assert report["threads"] == report["attachments"] == 1 and report["deleted"] == 0
    assert "sensitive" not in str(report) and "synthetic" not in str(report)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM mvp_evidence").fetchone()[0] == 6
    assert run(url, policy, "admin-1", report["preview"])["deleted"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT feedback_id FROM mvp_evidence ORDER BY feedback_id").fetchall() == [(1,), (2,), (3,), (4,), (6,)]
        audit = db.execute("SELECT actor_id, description FROM mvp_events WHERE feedback_id=5").fetchone()
        assert audit[0] == "admin-1" and "TEST-1" in audit[1] and "sensitive" not in audit[1]
    with pytest.raises(ValueError, match="fresh preview"):
        run(url, policy, "admin-1", report["preview"])


def test_changed_policy_or_reopened_work_invalidates_preview(sample):
    path, url, policy = sample
    token = run(url, policy, "admin-1", None)["preview"]
    with pytest.raises(ValueError, match="fresh preview"):
        run(url, policy.model_copy(update={"closed_days": 91}), "admin-1", token)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE mvp_feedback SET status='ACTION_REQUIRED' WHERE id=5")
    with pytest.raises(ValueError, match="fresh preview"):
        run(url, policy, "admin-1", token)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM mvp_evidence").fetchone()[0] == 6


def test_failed_audit_rolls_back_attachment_delete(sample):
    path, url, policy = sample
    token = run(url, policy, "admin-1", None)["preview"]
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON mvp_events BEGIN SELECT RAISE(ABORT, 'denied'); END")
    with pytest.raises(IntegrityError):
        run(url, policy, "admin-1", token)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM mvp_evidence").fetchone()[0] == 6


def test_no_implicit_policy_or_web_login(sample, monkeypatch):
    _, url, policy = sample
    for options in ({"closed_days": 0}, {"hold_feedback_ids": None}, {"unrecognised": True}):
        with pytest.raises(ValidationError):
            RetentionPolicy.model_validate({**policy.model_dump(), **options})
    with pytest.raises(ValueError, match="administrator"):
        run(url, policy, "tutor-1", None)
    with pytest.raises(ValueError, match="separate"):
        run("postgresql+psycopg://feedback_runtime@postgres/feedback", policy, "admin-1", None)
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "production")
    with pytest.raises(ValueError, match="synthetic"):
        run(url, policy, "admin-1", None)
