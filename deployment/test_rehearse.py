import json
from subprocess import CompletedProcess

import pytest

from deployment import rehearse


def test_compose_ignores_existing_staging_and_redacts_credentials(monkeypatch):
    monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", "do-not-use")
    monkeypatch.setenv("FEEDBACK_LOOP_DB_PASSWORD", "existing-password")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "existing-project")
    monkeypatch.setenv("COMPOSE_ENV_FILES", "existing.env")
    stack = rehearse.Staging("feedback")

    def fail(command, *, env, **kwargs):
        assert command[command.index("-p") + 1] == stack.project
        assert stack.project.startswith("feedback-drill-")
        assert "COMPOSE_PROJECT_NAME" not in env and "COMPOSE_ENV_FILES" not in env
        assert env["COMPOSE_DISABLE_ENV_FILE"] == "1"
        assert env["FEEDBACK_LOOP_STAGING_PORT"] == "0"
        assert "FEEDBACK_LOOP_DB_URL" not in env
        assert env["FEEDBACK_LOOP_DATABASE"] == "feedback"
        passwords = {env[f"FEEDBACK_LOOP_{role}_PASSWORD"] for role in ("DB", "MIGRATION", "RUNTIME")}
        assert len(passwords) == 3 and "existing-password" not in passwords
        assert not any(password in " ".join(command) for password in passwords)
        return CompletedProcess(command, 1, stderr=" ".join(passwords).encode())

    monkeypatch.setattr(rehearse.subprocess, "run", fail)
    with pytest.raises(RuntimeError, match="redacted") as error:
        stack.compose("up")
    assert str(error.value).count("[redacted]") == 3


def test_wrong_database_or_same_counts_with_changed_data_fail(monkeypatch):
    target = rehearse.Staging("feedback_restored")
    report = {"database": "feedback", "counts": {"mvp_evidence": 1}, "digest": "changed"}
    monkeypatch.setattr(target, "compose", lambda *args, **kwargs: json.dumps(report).encode())
    with pytest.raises(RuntimeError, match="wrong database"):
        target.snapshot()
    report["database"] = target.database
    with pytest.raises(RuntimeError, match="digest"):
        rehearse.compare(target, {"counts": report["counts"], "digest": "original"})


def test_failed_restore_cleans_up_both_projects_without_starting_target(monkeypatch):
    archive = b"PGDMP\r\n\x00\xff"
    cleaned = []
    started = []

    def compose(stack, *args, data=b""):
        if args[0] == "down":
            assert "--volumes" in args
            cleaned.append(stack.project)
        if "pg_dump" in args:
            assert args[args.index("-U") + 1] == "feedback_migrator"
            return archive
        if "pg_restore" in args:
            assert stack.database == "feedback_restored" and data == archive
            assert "--single-transaction" in args and "--exit-on-error" in args
            assert args[args.index("-U") + 1] == "feedback_migrator"
            raise RuntimeError("Invalid archive")

    monkeypatch.setattr(rehearse.Staging, "compose", compose)
    monkeypatch.setattr(rehearse.Staging, "snapshot", lambda *args: {"digest": "same"})
    monkeypatch.setattr(rehearse.Staging, "check_web", lambda stack: started.append(stack.database))
    with pytest.raises(RuntimeError, match="Invalid archive"):
        rehearse.rehearse()
    assert len(set(cleaned)) == 2
    assert started == ["feedback"]


def test_remote_engine_rejected_before_provisioning(monkeypatch):
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "ssh://remote")
    with pytest.raises(SystemExit, match="local Docker"):
        rehearse.require_local_docker()
    monkeypatch.setenv("DOCKER_CONTEXT", "local")
    monkeypatch.setattr(rehearse.subprocess, "check_output", lambda *args, **kwargs: "unix:///var/run/docker.sock\n")
    rehearse.require_local_docker()
