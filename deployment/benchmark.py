"""Exercise synthetic class journeys against the in-process Feedback Loop API."""
import argparse
import asyncio
import json
import math
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from mvp.reconciliation import ReportReconciliationService


@contextmanager
def isolated_database(port):
    if port is None:
        with tempfile.TemporaryDirectory() as directory:
            url = "sqlite:///" + (Path(directory) / "class.db").as_posix()
            engine = create_engine(url, connect_args={"check_same_thread": False})
            try:
                yield engine
            finally:
                engine.dispose()
        return
    if not 1 <= port <= 65535:
        raise ValueError("Choose a valid disposable PostgreSQL service port.")
    url = f"postgresql+psycopg://benchmark:synthetic-only@127.0.0.1:{port}/feedback_benchmark"
    owner = create_engine(url)
    schema = "class_" + uuid4().hex
    try:
        with owner.begin() as conn:
            conn.execute(CreateSchema(schema))
        try:
            engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
            try:
                yield engine
            finally:
                engine.dispose()
        finally:
            with owner.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
    finally:
        owner.dispose()


def seed(api, db, groups):
    db.add(api.Course(id="course", title="Synthetic computing"))
    db.add(api.Assignment(id="tests", module="Programming", title="Test boundary values"))
    db.add(api.User(id="qa", name="Synthetic quality team", role="admin"))
    db.flush()
    for group, learners in groups.items():
        db.add(api.Cohort(id=group, course_id="course", name=group, academic_year="2026/27"))
        db.add(api.User(id=group, name=group, role="tutor"))
        db.add_all(api.User(id=user, name=user, role="learner") for user in learners)
        db.flush()
        db.add(api.Enrollment(user_id=group, cohort_id=group, member_role="tutor"))
        db.add_all(api.Enrollment(user_id=user, cohort_id=group, member_role="learner") for user in learners)
        db.add(api.CohortAssignment(cohort_id=group, assignment_id="tests"))


def bulk(group, users):
    return {"items": [{
        "learner_id": user, "cohort_id": group, "assignment_id": "tests", "client_key": str(uuid4()),
        "feedback_text": "Your test covers positive inputs.", "next_step": "Check zero and negative inputs.",
        "teams_reference": "Synthetic reference", "teams_recorded_confirmed": True,
    } for user in users]}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def metrics(milliseconds, duration, errors):
    ordered = sorted(milliseconds)
    count = len(ordered)
    return {
        "requests": count, "errors": errors, "requests_per_second": round(count / duration, 2),
        "p50_ms": round(ordered[math.ceil(count * .50) - 1], 2),
        "p95_ms": round(ordered[math.ceil(count * .95) - 1], 2),
    }


class Workload:
    def __init__(self, client, concurrency):
        self.client = client
        self.concurrency = concurrency
        self.results = {}

    async def phase(self, name, requests, limit=None, expected=200):
        slots = asyncio.Semaphore(min(self.concurrency, limit or self.concurrency))

        async def measure(user, path, body=None):
            async with slots:
                start = perf_counter()
                response = await self.client.request("GET" if body is None else "POST", path,
                                                     headers={"X-Demo-User": user}, json=body)
                return (perf_counter() - start) * 1000, response

        tasks = [measure(*item) for item in requests]
        start = perf_counter()
        samples = await asyncio.gather(*tasks)
        duration = perf_counter() - start
        errors = sum(response.status_code != expected for _, response in samples)
        self.results[name] = metrics([ms for ms, _ in samples], duration, errors)
        require(not errors, f"{name} returned {errors} unexpected responses out of {len(samples)} requests.")
        return [response.json() for _, response in samples]

    async def exercise(self, groups, size):
        total = size * len(groups)
        items = [(group, users[index]) for index in range(size) for group, users in groups.items()]
        publish = await self.phase("bulk_publish", [(group, "/api/threads/bulk", bulk(group, users))
                                                    for group, users in groups.items()], limit=1)
        require(all(row["saved"] == size and row["failed"] == 0 for row in publish), "Incomplete class publication.")
        boards = await self.phase("tutor_board", [(group, "/api/threads") for group in groups])
        ids = {}
        for (group, users), board in zip(groups.items(), boards):
            require(len(board) == size and {row["learner_id"] for row in board} == set(users)
                    and all(row["cohort_id"] == group for row in board), "Tutor roster mismatch.")
            ids.update({row["learner_id"]: row["id"] for row in board})
        require(len(set(ids.values())) == total, "Unexpected thread count.")
        first, second = groups.values()
        path = f"/api/threads/{ids[second[0]]}"
        await self.phase("access_denial", [(first[0], path), (next(iter(groups)), path)], expected=404)
        boards = await self.phase("learner_board", [(user, "/api/threads") for _, user in items])
        for (group, user), board in zip(items, boards):
            require(len(board) == 1 and board[0]["learner_id"] == user and board[0]["cohort_id"] == group
                    and board[0]["id"] == ids[user] and board[0]["status"] == "ACTION_REQUIRED", "Learner scope mismatch.")

        async def transition(name, status, version, **fields):
            closing = status == "CLOSED"
            results = await self.phase(name, [
                (group if closing else user, f"/api/threads/{ids[user]}/status",
                 {"expected_version": version, "status": status, **fields}) for group, user in items
            ], limit=2 if closing else None)
            for (_, user), row in zip(items, results):
                require(row["id"] == ids[user] and row["status"] == status and row["version"] == version + 1,
                        "Unexpected workflow state.")

        await transition("start", "IN_PROGRESS", 1)
        await transition("submit", "READY_FOR_REVIEW", 2, progress_note="Added zero and negative input tests.")
        waiting, = await self.phase("waiting_report", [("qa", "/api/reports")])
        require(waiting["awaiting_review"] == total and waiting["closed"] == 0, "Review queue count mismatch.")
        await transition("tutor_review", "CLOSED", 3, judgement="good", review_note="Both boundary cases pass.")
        details = await self.phase("read_review", [(user, f"/api/threads/{ids[user]}") for _, user in items])
        for (_, user), detail in zip(items, details):
            require(detail["learner_id"] == user and detail["status"] == "CLOSED" and len(detail["reviews"]) == 1,
                    "Final learner review mismatch.")
        final, = await self.phase("final_report", [("qa", "/api/reports")])
        require(final["total"] == final["closed"] == total and final["awaiting_review"] == 0, "Final report mismatch.")


async def run(size, concurrency=8, postgres_port=None):
    if not 1 <= size <= 60 or not 1 <= concurrency <= 12:
        raise ValueError("Use 1 to 60 learners per class and 1 to 12 concurrent requests.")
    if os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local") != "local":
        raise ValueError("Run the synthetic benchmark outside staging or production.")
    with patch.dict(os.environ, FEEDBACK_LOOP_SCHEMA_ONLY="1"):
        from mvp import api

    groups = {group: [f"{group}-{i}" for i in range(size)] for group in ("class-a", "class-b")}
    with isolated_database(postgres_port) as engine:
        with patch.object(api, "create_engine", return_value=engine):
            app = api.create_app(db_url=str(engine.url), demo_mode=True, seed=False)
        with Session(engine) as db, db.begin():
            seed(api, db, groups)

        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://benchmark.invalid", trust_env=False) as client:
            workload = Workload(client, concurrency)
            await workload.exercise(groups, size)
        with Session(engine) as db:
            audit = db.scalar(select(func.count()).select_from(api.StructuredFeedbackEvent))
            require(audit == size * len(groups) * 4, "Audit count mismatch.")
            require(ReportReconciliationService().compare(db, api.Feedback)["consistent"], "Report counters drifted.")
        return {"database": engine.dialect.name, "classes": len(groups), "class_size": size,
                "concurrency_cap": concurrency, "closed": size * len(groups), "audit_events": audit,
                "requests": sum(row["requests"] for row in workload.results.values()),
                "errors": sum(row["errors"] for row in workload.results.values()), "phases": workload.results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[15, 30, 60])
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--postgres-port", type=int, help="Loopback port of the disposable benchmark service.")
    args = parser.parse_args()
    for size in args.sizes:
        print(json.dumps(asyncio.run(run(size, args.concurrency, args.postgres_port)), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
