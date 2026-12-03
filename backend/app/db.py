"""SQLite persistence layer for AgentForge runs, steps, telemetry, and evals."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "agentforge.db"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Lightweight SQLite wrapper for storing agent runs, steps, and eval results."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = str(db_path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    prompt TEXT NOT NULL,
                    status TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    final_answer TEXT,
                    pending_tool_json TEXT,
                    total_latency_ms INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    step_index INTEGER NOT NULL,
                    step_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    latency_ms INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES runs(id)
                );

                CREATE TABLE IF NOT EXISTS eval_runs (
                    id TEXT PRIMARY KEY,
                    total_cases INTEGER NOT NULL,
                    passed_cases INTEGER NOT NULL,
                    pass_rate REAL NOT NULL,
                    results_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS service_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL,
                    p99_latency_ms INTEGER NOT NULL,
                    error_rate REAL NOT NULL,
                    cost_usd REAL NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                """
            )
            # Seed sample telemetry rows once for the SQL analytics tool
            count = conn.execute("SELECT COUNT(*) FROM service_telemetry").fetchone()[0]
            if count == 0:
                conn.executemany(
                    """
                    INSERT INTO service_telemetry (service, p99_latency_ms, error_rate, cost_usd, recorded_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        ("rag-retriever", 840, 0.012, 14.20, "2026-12-03T18:00:00Z"),
                        ("rag-retriever", 1920, 0.048, 29.80, "2026-12-03T20:00:00Z"),
                        ("llm-gateway", 610, 0.005, 42.10, "2026-12-03T20:00:00Z"),
                        ("embedding-worker", 310, 0.002, 8.45, "2026-12-03T20:00:00Z"),
                    ],
                )

    def create_run(self, run_id: str, prompt: str, engine: str) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (id, prompt, status, engine, created_at, updated_at)
                VALUES (?, ?, 'running', ?, ?, ?)
                """,
                (run_id, prompt, engine, now, now),
            )
        return self.get_run(run_id)  # type: ignore[return-value]

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        final_answer: str | None = None,
        pending_tool: dict[str, Any] | None = None,
        clear_pending_tool: bool = False,
        total_latency_ms: int | None = None,
    ) -> None:
        fields: list[str] = ["updated_at = ?"]
        values: list[Any] = [utc_now()]
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if final_answer is not None:
            fields.append("final_answer = ?")
            values.append(final_answer)
        if pending_tool is not None:
            fields.append("pending_tool_json = ?")
            values.append(json.dumps(pending_tool))
        elif clear_pending_tool:
            fields.append("pending_tool_json = NULL")
        if total_latency_ms is not None:
            fields.append("total_latency_ms = ?")
            values.append(total_latency_ms)

        values.append(run_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE id = ?", values)

    def add_step(
        self,
        run_id: str,
        step_index: int,
        step_type: str,
        title: str,
        payload: dict[str, Any],
        latency_ms: int = 0,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO steps (run_id, step_index, step_type, title, payload_json, latency_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, step_index, step_type, title, json.dumps(payload), latency_ms, now),
            )
            step_id = cur.lastrowid
        return {
            "id": step_id,
            "run_id": run_id,
            "step_index": step_index,
            "step_type": step_type,
            "title": title,
            "payload": payload,
            "latency_ms": latency_ms,
            "created_at": now,
        }

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            steps = conn.execute(
                "SELECT * FROM steps WHERE run_id = ? ORDER BY step_index ASC, id ASC",
                (run_id,),
            ).fetchall()

        run_dict = dict(row)
        run_dict["pending_tool"] = (
            json.loads(run_dict["pending_tool_json"])
            if run_dict.get("pending_tool_json")
            else None
        )
        run_dict.pop("pending_tool_json", None)
        run_dict["steps"] = [
            {
                "id": s["id"],
                "run_id": s["run_id"],
                "step_index": s["step_index"],
                "step_type": s["step_type"],
                "title": s["title"],
                "payload": json.loads(s["payload_json"]),
                "latency_ms": s["latency_ms"],
                "created_at": s["created_at"],
            }
            for s in steps
        ]
        return run_dict

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, prompt, status, engine, total_latency_ms, created_at, updated_at FROM runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def run_readonly_sql(self, sql: str) -> list[dict[str, Any]]:
        cleaned = sql.strip().rstrip(";")
        if not cleaned.lower().startswith("select"):
            raise ValueError("Only SELECT queries are permitted in the sandboxed SQL tool.")
        with self._connect() as conn:
            rows = conn.execute(cleaned).fetchall()
        return [dict(r) for r in rows]

    def save_eval_run(
        self, eval_id: str, total_cases: int, passed_cases: int, results: list[dict[str, Any]]
    ) -> dict[str, Any]:
        now = utc_now()
        pass_rate = round((passed_cases / total_cases) * 100, 1) if total_cases else 0.0
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_runs (id, total_cases, passed_cases, pass_rate, results_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (eval_id, total_cases, passed_cases, pass_rate, json.dumps(results), now),
            )
        return {
            "id": eval_id,
            "total_cases": total_cases,
            "passed_cases": passed_cases,
            "pass_rate": pass_rate,
            "results": results,
            "created_at": now,
        }

    def list_eval_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "total_cases": r["total_cases"],
                "passed_cases": r["passed_cases"],
                "pass_rate": r["pass_rate"],
                "results": json.loads(r["results_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
