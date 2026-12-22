import os
import subprocess
import sys

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from mvp.api import Base,create_app
from mvp.deployment import validate_deployment,require_schema


def test_empty_schema_migration_matches_models(tmp_path):
    url=f"sqlite:///{tmp_path/'schema.db'}"
    subprocess.run([sys.executable,"-m","alembic","upgrade","head"],env={**os.environ,"FEEDBACK_LOOP_DB_URL":url},check=True)
    engine=create_engine(url)
    require_schema(engine)
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn),Base.metadata)==[]


def test_staging_fail_closed_and_health(tmp_path,monkeypatch):
    url=f"sqlite:///{tmp_path/'health.db'}"
    client=TestClient(create_app(db_url=url,demo_mode=False))
    assert client.get("/healthz").json()=={"status":"ok"}
    assert client.get("/api/bootstrap",headers={"X-Demo-User":"tutor-1"}).status_code==403
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE","staging")
    for db,demo,mode in ((url,False,"disabled"),("postgresql://host/db",True,"demo"),("postgresql://host/db",False,"entra")):
        with pytest.raises(RuntimeError):
            validate_deployment(db,demo,mode)
    assert validate_deployment("postgresql://host/db",False,"disabled")=="staging"
    with pytest.raises(RuntimeError):
        require_schema(create_engine(url))
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE","production")
    with pytest.raises(RuntimeError):
        validate_deployment("postgresql://host/db",False,"disabled")
