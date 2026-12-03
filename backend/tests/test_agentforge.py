"""End-to-end tests for AgentForge HITL state machine, SQLite persistence, and evals."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    app = create_app(db_path=tmp_path / "test.db")
    return TestClient(app)


def test_health_endpoint(tmp_path: Path):
    client = _make_client(tmp_path)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_hitl_pause_and_approve_flow(tmp_path: Path):
    with _make_client(tmp_path) as client:
        create_resp = client.post(
            "/api/runs",
            json={"prompt": "Investigate p99 latency spike with SQL telemetry"},
        )
        assert create_resp.status_code == 200
        run_id = create_resp.json()["id"]

        # Wait briefly for async planner to reach HITL gate
        for _ in range(20):
            state = client.get(f"/api/runs/{run_id}").json()
            if state["status"] == "awaiting_approval":
                break
            time.sleep(0.1)

        assert state["status"] == "awaiting_approval"
        assert state["pending_tool"]["tool"] == "run_sql_query"

        approve_resp = client.post(f"/api/runs/{run_id}/approve")
        assert approve_resp.status_code == 200

        for _ in range(20):
            done = client.get(f"/api/runs/{run_id}").json()
            if done["status"] == "completed":
                break
            time.sleep(0.1)

        assert done["status"] == "completed"
        assert "rag-retriever" in done["final_answer"]


def test_hitl_reject_halts_safely(tmp_path: Path):
    with _make_client(tmp_path) as client:
        run_id = client.post(
            "/api/runs",
            json={"prompt": "Run SQL query on service_telemetry"},
        ).json()["id"]

        for _ in range(20):
            state = client.get(f"/api/runs/{run_id}").json()
            if state["status"] == "awaiting_approval":
                break
            time.sleep(0.1)

        assert state["status"] == "awaiting_approval"
        rej = client.post(
            f"/api/runs/{run_id}/reject",
            json={"feedback": "Skip SQL for now"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"


def test_eval_suite_passes_all_cases(tmp_path: Path):
    with _make_client(tmp_path) as client:
        resp = client.post("/api/evals/run")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_cases"] == 3
        assert data["passed_cases"] == 3
        assert data["pass_rate"] == 100.0
