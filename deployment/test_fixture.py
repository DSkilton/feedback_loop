import hashlib

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


@pytest.fixture
def fixture(monkeypatch):
    monkeypatch.setenv("FEEDBACK_LOOP_SCHEMA_ONLY", "1")
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "staging")
    monkeypatch.setenv("FEEDBACK_LOOP_AUTH_MODE", "disabled")
    monkeypatch.setenv("FEEDBACK_LOOP_DEMO_MODE", "0")
    from deployment import fixture
    return fixture


@pytest.fixture
def seeded(fixture):
    engine = create_engine("sqlite://")
    fixture.api.Base.metadata.create_all(engine)
    with Session(engine) as db:
        fixture.seed(db)
        fixture.verify(db)
        yield db
    engine.dispose()


def test_only_fresh_synthetic_source_can_be_seeded(fixture, seeded, monkeypatch):
    with pytest.raises(RuntimeError, match="non-empty"):
        fixture.seed(seeded)
    prefix = "postgresql+psycopg://feedback_runtime@"
    monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", prefix + "postgres:5432/feedback_restored")
    assert fixture.drill_url("verify").database == "feedback_restored"
    with pytest.raises(RuntimeError, match="Unexpected"):
        fixture.drill_url("seed")
    for location in ("outside:5432/feedback", "postgres:5432/unrelated", "postgres:5432/feedback?host=outside"):
        monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", prefix + location)
        with pytest.raises(RuntimeError):
            fixture.drill_url("seed")


@pytest.mark.parametrize("login", ["feedback", "feedback_migrator"])
def test_never_run_rehearsal_with_privileged_credentials(fixture, monkeypatch, login):
    monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", f"postgresql+psycopg://{login}@postgres:5432/feedback")
    with pytest.raises(RuntimeError, match="isolated Compose"):
        fixture.drill_url("seed")


def test_rejects_changed_attachment_even_with_updated_digest(fixture, seeded):
    evidence = seeded.scalars(select(fixture.api.Evidence)).one()
    evidence.data = b"Different attachment"
    evidence.digest = hashlib.sha256(evidence.data).hexdigest()
    with pytest.raises(RuntimeError, match="Evidence content"):
        fixture.verify(seeded)


def test_rejects_missing_tutor_approval(fixture, seeded):
    event = fixture.api.StructuredFeedbackEvent
    seeded.scalars(select(event).where(event.tutor_approved)).one().tutor_approved = False
    with pytest.raises(RuntimeError, match="history"):
        fixture.verify(seeded)


def test_rejects_missing_reporting_marker_before_app_startup(fixture, seeded):
    seeded.delete(seeded.get(fixture.ReportProjectionState, "aggregate-v1"))
    with pytest.raises(RuntimeError, match="projection"):
        fixture.verify(seeded)
