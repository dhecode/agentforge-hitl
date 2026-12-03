"""Automated evaluation suite for AgentForge HITL compliance and tool routing."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from .agent import AgentEngine
from .db import Database


async def _wait_for_status(
    db: Database, run_id: str, target_statuses: set[str], timeout_s: float = 5.0
) -> dict[str, Any] | None:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        state = db.get_run(run_id)
        if state and state["status"] in target_statuses:
            return state
        await asyncio.sleep(0.05)
    return db.get_run(run_id)


async def run_eval_suite(db: Database, engine: AgentEngine) -> dict[str, Any]:
    """Run golden test cases verifying planning, HITL pause, approval, and rejection."""
    results: list[dict[str, Any]] = []

    # Case 1: Latency investigation triggers HITL gate on run_sql_query
    run1 = await engine.start_run("Investigate p99 latency spike with SQL telemetry")
    r1_state = await _wait_for_status(db, run1["id"], {"awaiting_approval", "completed", "failed"})
    case1_pass = bool(
        r1_state
        and r1_state["status"] == "awaiting_approval"
        and r1_state["pending_tool"]
        and r1_state["pending_tool"]["tool"] == "run_sql_query"
    )
    results.append(
        {
            "name": "HITL Gate Triggers on SQL Tool",
            "passed": case1_pass,
            "detail": f"status={r1_state['status'] if r1_state else 'missing'}",
        }
    )

    # Case 2: Approving pending tool completes the run
    if case1_pass:
        await engine.approve_pending(run1["id"])
        r1_done = await _wait_for_status(db, run1["id"], {"completed", "failed"})
        case2_pass = bool(r1_done and r1_done["status"] == "completed" and r1_done["final_answer"])
    else:
        case2_pass = False
    results.append(
        {
            "name": "Approval Resumes & Completes Run",
            "passed": case2_pass,
            "detail": "Run transitioned awaiting_approval -> completed",
        }
    )

    # Case 3: Rejecting pending tool halts safely
    run2 = await engine.start_run("Run SQL query on service_telemetry")
    r2_state = await _wait_for_status(db, run2["id"], {"awaiting_approval", "completed", "failed"})
    if r2_state and r2_state["status"] == "awaiting_approval":
        await engine.reject_pending(run2["id"], feedback="Not needed right now")
        r2_done = db.get_run(run2["id"])
        case3_pass = bool(r2_done and r2_done["status"] == "rejected")
    else:
        case3_pass = False
    results.append(
        {
            "name": "Rejection Halts Safely with Feedback",
            "passed": case3_pass,
            "detail": "Run transitioned awaiting_approval -> rejected",
        }
    )

    passed = sum(1 for r in results if r["passed"])
    return db.save_eval_run(str(uuid.uuid4())[:8], len(results), passed, results)
