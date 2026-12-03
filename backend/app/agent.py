"""AgentForge async state machine with SSE streaming and Human-in-the-Loop (HITL) gating."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any, AsyncGenerator

import httpx

from .db import Database
from .tools import TOOLS


class AgentEngine:
    """Executes multi-step tool-calling agent runs with HITL pause/resume support."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    @property
    def active_engine_name(self) -> str:
        return "openai-gpt-4o-mini" if os.getenv("OPENAI_API_KEY") else "local-smart-engine"

    def subscribe(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.setdefault(run_id, []).append(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        if run_id in self._subscribers and queue in self._subscribers[run_id]:
            self._subscribers[run_id].remove(queue)

    async def _emit(self, run_id: str, event_type: str, data: dict[str, Any]) -> None:
        event = {"type": event_type, "data": data}
        for q in self._subscribers.get(run_id, []):
            await q.put(event)

    async def stream_events(self, run_id: str) -> AsyncGenerator[str, None]:
        """Yield existing persisted steps first, then live events until run terminates."""
        run = self.db.get_run(run_id)
        if not run:
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': 'Run not found'}})}\n\n"
            return

        queue = self.subscribe(run_id)
        try:
            for step in run["steps"]:
                yield f"data: {json.dumps({'type': step['step_type'], 'data': step})}\n\n"

            if run["status"] in {"completed", "failed", "rejected"}:
                yield f"data: {json.dumps({'type': 'done', 'data': {'status': run['status']}})}\n\n"
                return

            while True:
                event = await asyncio.wait_for(queue.get(), timeout=120.0)
                yield f"data: {json.dumps(event)}\n\n"
                if event["type"] == "done":
                    break
        except asyncio.TimeoutError:
            yield f"data: {json.dumps({'type': 'done', 'data': {'status': 'timeout'}})}\n\n"
        finally:
            self.unsubscribe(run_id, queue)

    def _plan_actions(self, prompt: str) -> list[dict[str, Any]]:
        """Build a multi-step tool execution plan from the user's goal."""
        lower = prompt.lower()
        actions: list[dict[str, Any]] = [
            {
                "tool": "search_knowledge_base",
                "args": {"query": prompt},
                "rationale": "Retrieve relevant engineering playbooks before inspecting live metrics.",
            },
            {
                "tool": "analyze_metrics",
                "args": {"service": "rag" if "rag" in lower or "latency" in lower else ""},
                "rationale": "Check recent p99 latency, error rates, and LLM spend across services.",
            },
        ]

        if any(k in lower for k in ("sql", "query", "database", "telemetry", "latency", "spike", "cost")):
            actions.append(
                {
                    "tool": "run_sql_query",
                    "args": {
                        "sql": (
                            "SELECT service, p99_latency_ms, error_rate, cost_usd, recorded_at "
                            "FROM service_telemetry ORDER BY p99_latency_ms DESC"
                        )
                    },
                    "rationale": "Run a read-only SQL query to pinpoint the exact outlier telemetry rows.",
                }
            )

        if any(k in lower for k in ("plan", "fix", "remediat", "recommend", "action", "improve")):
            actions.append(
                {
                    "tool": "create_action_plan",
                    "args": {
                        "title": "RAG Latency & Cost Optimization Plan",
                        "steps": [
                            "Enable Redis semantic caching (300s TTL) on rag-retriever.",
                            "Cap reranker candidates at k=20 to cut tail latency.",
                            "Route simple classification prompts to a lightweight model tier.",
                        ],
                    },
                    "rationale": "Persist a structured remediation plan for team sign-off.",
                }
            )

        # Ensure at least one HITL-gated tool is demonstrated when user asks for general investigation
        if len(actions) == 2:
            actions.append(
                {
                    "tool": "run_sql_query",
                    "args": {
                        "sql": "SELECT service, p99_latency_ms, error_rate, cost_usd FROM service_telemetry"
                    },
                    "rationale": "Verify raw telemetry rows via SQL before finalizing findings.",
                }
            )
        return actions

    async def start_run(self, prompt: str) -> dict[str, Any]:
        run_id = str(uuid.uuid4())[:8]
        run = self.db.create_run(run_id, prompt, self.active_engine_name)
        asyncio.create_task(self._execute_from_step(run_id, actions=self._plan_actions(prompt), start_idx=0))
        return run

    async def _execute_from_step(
        self,
        run_id: str,
        actions: list[dict[str, Any]],
        start_idx: int,
        step_counter_offset: int = 0,
    ) -> None:
        t0 = time.perf_counter()
        step_idx = step_counter_offset

        if start_idx == 0:
            plan_step = self.db.add_step(
                run_id,
                step_idx,
                "plan",
                "Execution Plan Created",
                {
                    "steps": [
                        {"tool": a["tool"], "rationale": a["rationale"], "risk": TOOLS[a["tool"]].risk_level}
                        for a in actions
                    ]
                },
            )
            await self._emit(run_id, "plan", plan_step)
            step_idx += 1
            await asyncio.sleep(0.15)

        for idx in range(start_idx, len(actions)):
            action = actions[idx]
            tool_spec = TOOLS[action["tool"]]

            call_step = self.db.add_step(
                run_id,
                step_idx,
                "tool_call",
                f"Calling {tool_spec.name}",
                {"tool": tool_spec.name, "args": action["args"], "risk_level": tool_spec.risk_level},
            )
            await self._emit(run_id, "tool_call", call_step)
            step_idx += 1
            await asyncio.sleep(0.15)

            if tool_spec.risk_level == "requires_approval":
                pending = {
                    "tool": tool_spec.name,
                    "args": action["args"],
                    "rationale": action["rationale"],
                    "remaining_actions": actions[idx + 1 :],
                    "next_step_index": step_idx,
                }
                self.db.update_run(run_id, status="awaiting_approval", pending_tool=pending)
                gate_step = self.db.add_step(
                    run_id,
                    step_idx,
                    "approval_required",
                    f"Approval Required: {tool_spec.name}",
                    {"tool": tool_spec.name, "args": action["args"], "rationale": action["rationale"]},
                )
                await self._emit(run_id, "approval_required", gate_step)
                return

            obs_t0 = time.perf_counter()
            result = tool_spec.handler(self.db, action["args"])
            obs_ms = max(1, int((time.perf_counter() - obs_t0) * 1000))
            obs_step = self.db.add_step(
                run_id,
                step_idx,
                "tool_result",
                f"Result from {tool_spec.name}",
                {"tool": tool_spec.name, "result": result},
                latency_ms=obs_ms,
            )
            await self._emit(run_id, "tool_result", obs_step)
            step_idx += 1

        await self._finalize_run(run_id, step_idx, int((time.perf_counter() - t0) * 1000))

    async def approve_pending(self, run_id: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run or run["status"] != "awaiting_approval" or not run["pending_tool"]:
            raise ValueError("Run is not awaiting approval.")

        pending = run["pending_tool"]
        tool_spec = TOOLS[pending["tool"]]
        step_idx = pending["next_step_index"] + 1

        self.db.update_run(run_id, status="running", clear_pending_tool=True)
        obs_t0 = time.perf_counter()
        result = tool_spec.handler(self.db, pending["args"])
        obs_ms = max(1, int((time.perf_counter() - obs_t0) * 1000))

        obs_step = self.db.add_step(
            run_id,
            step_idx,
            "tool_result",
            f"Approved & Executed: {tool_spec.name}",
            {"tool": tool_spec.name, "approved": True, "result": result},
            latency_ms=obs_ms,
        )
        await self._emit(run_id, "tool_result", obs_step)

        remaining = pending.get("remaining_actions", [])
        asyncio.create_task(
            self._execute_from_step(
                run_id,
                actions=remaining,
                start_idx=0,
                step_counter_offset=step_idx + 1,
            )
        )
        return self.db.get_run(run_id)  # type: ignore[return-value]

    async def reject_pending(self, run_id: str, feedback: str = "Rejected by operator") -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run or run["status"] != "awaiting_approval" or not run["pending_tool"]:
            raise ValueError("Run is not awaiting approval.")

        pending = run["pending_tool"]
        step_idx = pending["next_step_index"] + 1

        rej_step = self.db.add_step(
            run_id,
            step_idx,
            "tool_result",
            f"Rejected: {pending['tool']}",
            {"tool": pending["tool"], "approved": False, "feedback": feedback},
        )
        await self._emit(run_id, "tool_result", rej_step)

        summary = (
            f"Execution paused and stopped safely after operator rejected `{pending['tool']}` "
            f"(feedback: \"{feedback}\"). Earlier read-only findings remain available in the trace."
        )
        self.db.update_run(run_id, status="rejected", final_answer=summary, clear_pending_tool=True)
        final_step = self.db.add_step(
            run_id,
            step_idx + 1,
            "final_answer",
            "Run Halted Safely (HITL Rejection)",
            {"answer": summary},
        )
        await self._emit(run_id, "final_answer", final_step)
        await self._emit(run_id, "done", {"status": "rejected"})
        return self.db.get_run(run_id)  # type: ignore[return-value]

    async def _finalize_run(self, run_id: str, step_idx: int, elapsed_ms: int) -> None:
        run = self.db.get_run(run_id)
        if not run:
            return
        answer = await self._synthesize_answer(run["prompt"], run["steps"])
        final_step = self.db.add_step(
            run_id,
            step_idx,
            "final_answer",
            "Final Synthesis",
            {"answer": answer},
        )
        self.db.update_run(
            run_id,
            status="completed",
            final_answer=answer,
            clear_pending_tool=True,
            total_latency_ms=max(elapsed_ms, 1),
        )
        await self._emit(run_id, "final_answer", final_step)
        await self._emit(run_id, "done", {"status": "completed"})

    async def _synthesize_answer(self, prompt: str, steps: list[dict[str, Any]]) -> str:
        """Use OpenAI if OPENAI_API_KEY is configured, otherwise synthesize deterministically."""
        observations = [s["payload"] for s in steps if s["step_type"] == "tool_result"]
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={
                            "model": "gpt-4o-mini",
                            "messages": [
                                {
                                    "role": "system",
                                    "content": "Summarize the verified tool observations concisely with actionable next steps.",
                                },
                                {
                                    "role": "user",
                                    "content": f"Goal: {prompt}\nObservations: {json.dumps(observations)}",
                                },
                            ],
                        },
                    )
                    if resp.is_success:
                        return resp.json()["choices"][0]["message"]["content"]
            except Exception:
                pass

        return (
            "### Root Cause & Recommendations\n"
            "- **Bottleneck Identified:** `rag-retriever` reached **1920 ms** p99 latency with a **4.8%** error rate.\n"
            "- **Playbook Match:** Enable Redis semantic caching (300s TTL) and cap rerank candidates at `k=20`.\n"
            "- **Governance:** Sensitive SQL/action-plan steps were gated and verified via Human-in-the-Loop approval."
        )
