import asyncio
import json

import httpx
import pytest

from deployment.benchmark import Workload, metrics, run


def test_pilot_percentiles_and_throughput():
    assert metrics([20, 5, 30, 10], 2, 1) == {
        "requests": 4, "errors": 1, "requests_per_second": 2, "p50_ms": 10, "p95_ms": 30,
    }


def test_tiny_pilot_isolated_from_the_configured_database(tmp_path, monkeypatch):
    other = tmp_path / "unused.db"
    monkeypatch.setenv("FEEDBACK_LOOP_DB_URL", f"sqlite:///{other}")
    report = asyncio.run(run(2, concurrency=2))
    assert not other.exists()
    assert report["closed"] == 4 and report["audit_events"] == 16
    assert report["requests"] == 28 and report["errors"] == 0
    assert report["phases"]["access_denial"]["requests"] == 2
    assert report["phases"]["submit"]["requests"] == 4
    assert all(row["p95_ms"] >= row["p50_ms"] >= 0 for row in report["phases"].values())
    output = json.dumps(report)
    for private in ("class-a", "learner_id", "feedback_text", "progress_note", "review_note", "sqlite:///"):
        assert private not in output


@pytest.mark.parametrize("size, concurrency, port", [(0, 4, None), (61, 1, None), (1, 13, None), (1, 1, 0)])
def test_reject_invalid_workloads(size, concurrency, port):
    with pytest.raises(ValueError):
        asyncio.run(run(size, concurrency, port))


def test_refuse_nonlocal_modes(monkeypatch):
    monkeypatch.setenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "staging")
    with pytest.raises(ValueError, match="outside staging"):
        asyncio.run(run(1))


def test_unexpected_success_on_private_endpoint_fails_without_echoing_content():
    async def exercise():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"private": "sensitive text"}))
        async with httpx.AsyncClient(transport=transport, base_url="http://benchmark.invalid") as client:
            workload = Workload(client, 2)
            with pytest.raises(RuntimeError, match="1 unexpected") as error:
                await workload.phase("access_denial", [("learner", "/private")], expected=404)
            assert "sensitive text" not in str(error.value)
            assert workload.results["access_denial"]["errors"] == 1
    asyncio.run(exercise())
