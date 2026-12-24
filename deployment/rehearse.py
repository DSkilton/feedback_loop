"""Exercise the staging image against two disposable PostgreSQL clusters."""
import json
import os
import secrets
import subprocess
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "deployment" / "fixture.py"


def require_local_docker():
    endpoint = os.getenv("DOCKER_HOST")
    if not endpoint or os.getenv("DOCKER_CONTEXT"):
        command = ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]
        try:
            endpoint = subprocess.check_output(command, text=True, timeout=15).strip()
        except FileNotFoundError:
            raise SystemExit("Docker with Compose v2 is required to run this rehearsal.") from None
    if not endpoint.startswith(("unix:///", "npipe:////./pipe/")):
        raise SystemExit("The rehearsal requires a local Docker socket or Windows named pipe for its loopback checks.")


class Staging:
    def __init__(self, database):
        self.database = database
        self.project = f"feedback-drill-{secrets.token_hex(10)}"
        self.password = secrets.token_hex(24)

    def compose(self, *args, data=b""):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FEEDBACK_LOOP_", "COMPOSE_"))}
        env.update(
            COMPOSE_DISABLE_ENV_FILE="1",
            FEEDBACK_LOOP_DB_PASSWORD=self.password,
            FEEDBACK_LOOP_DB_URL=f"postgresql+psycopg://feedback:{self.password}@postgres:5432/{self.database}",
            FEEDBACK_LOOP_STAGING_PORT="0",
        )
        command = ["docker", "compose", "-p", self.project, "-f", "compose.staging.yml", "--profile", "migration"]
        result = subprocess.run([*command, *args], input=data, capture_output=True, cwd=ROOT, env=env, timeout=480)
        if result.returncode:
            detail = result.stderr.decode(errors="replace").replace(self.password, "[redacted]")
            raise RuntimeError(f"{self.project} {args[0]} failed. {detail[-2500:]}")
        return result.stdout

    def postgres(self, *args, data=b""):
        return self.compose("exec", "-T", "postgres", *args, data=data)

    def snapshot(self, action="verify"):
        raw = self.compose("run", "--rm", "--no-deps", "-T", "-e", "FEEDBACK_LOOP_SCHEMA_ONLY=1",
                           "web", "python", "-", action, data=FIXTURE.read_bytes())
        report = json.loads(raw)
        if report.pop("database") != self.database:
            raise RuntimeError("Snapshot connected to the wrong database.")
        return report

    def start_postgres(self):
        self.compose("up", "-d", "--wait", "--wait-timeout", "120", "postgres")

    def check_web(self):
        self.compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "web")
        address = self.compose("port", "web", "8000").decode().strip()
        host, port = address.rsplit(":", 1)
        if host != "127.0.0.1":
            raise RuntimeError("Staging web port must be bound to IPv4 loopback.")
        check_http(int(port))
        return int(port)


@contextmanager
def cluster(database):
    stack = Staging(database)
    print(f"Preparing {stack.project} for {database}", flush=True)
    try:
        stack.start_postgres()
        services = ["web", "migrate"] if database == "feedback" else ["web"]
        stack.compose("build", *services)
        yield stack
    finally:
        stack.compose("down", "--volumes", "--rmi", "local", "--timeout", "5")


def expect_http(port, path, status, expected=None, user=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path, headers={"X-Demo-User": user} if user else {})
        response = connection.getresponse()
        if response.status != status or (expected is not None and json.load(response) != expected):
            raise RuntimeError(f"Unexpected response for {path} (HTTP {response.status}).")
    finally:
        connection.close()


def check_http(port):
    expect_http(port, "/healthz", 200, {"status": "ok"})
    expect_http(port, "/api/auth-mode", 200, {"mode": "disabled"})
    expect_http(port, "/api/bootstrap", 403, user="tutor-1")
    expect_http(port, "/api/threads/1/evidence/1", 403, user="learner-1")


def compare(stack, expected):
    actual = stack.snapshot()
    if actual != expected:
        mismatched = sorted(key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key))
        raise RuntimeError(f"{stack.database} snapshot mismatch in {', '.join(mismatched)}.")


def rehearse():
    with cluster("feedback") as source:
        source.compose("run", "--rm", "--no-deps", "-T", "migrate")
        expected = source.snapshot("seed")
        source.check_web()
        compare(source, expected)
        start = monotonic()
        archive = source.postgres("pg_dump", "-U", "feedback", "-Fc", "-d", "feedback")
        backup_seconds = monotonic() - start
        if not archive.startswith(b"PGDMP"):
            raise RuntimeError("Expected a PostgreSQL custom-format archive.")
        compare(source, expected)
        print(f"Source verified. Captured {len(archive)} bytes in {backup_seconds:.2f} s.", flush=True)

        with cluster("feedback_restored") as target:
            start = monotonic()
            target.postgres("createdb", "-U", "feedback", "-T", "template0", target.database)
            target.postgres("pg_restore", "-U", "feedback", "--single-transaction", "--exit-on-error",
                            "--no-owner", "--no-privileges", "-d", target.database, data=archive)
            restore_seconds = monotonic() - start
            target.compose("run", "--rm", "--no-deps", "-T", "web", "alembic", "check")
            compare(target, expected)
            port = target.check_web()
            compare(target, expected)
            verified_seconds = monotonic() - start

            target.compose("stop", "postgres")
            expect_http(port, "/healthz", 503, {"detail": "Database unavailable."})
            target.start_postgres()
            check_http(port)
            compare(target, expected)

    counts = expected["counts"]
    print(f"PASS. Revision {expected['version']}, {len(counts)} populated tables, {sum(counts.values())} rows, "
          f"{expected['sequences']} sequences. Health OK and authentication disabled on both instances.")
    print(f"Restore {restore_seconds:.2f} s. Restore through app and data verification {verified_seconds:.2f} s.")
    print("Restored database restart verified. Health changed from 200 to 503 and back to 200. Data unchanged.")
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    require_local_docker()
    rehearse()
