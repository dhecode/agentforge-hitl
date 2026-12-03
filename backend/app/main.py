"""FastAPI application exposing AgentForge HITL runs, SSE streams, and evals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .agent import AgentEngine
from .db import DEFAULT_DB_PATH, Database
from .evals import run_eval_suite


class CreateRunRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=1000)


class RejectRequest(BaseModel):
    feedback: str = Field(default="Rejected by operator", max_length=500)


def create_app(db_path: Path | str = DEFAULT_DB_PATH) -> FastAPI:
    app = FastAPI(title="AgentForge HITL API", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    db = Database(db_path)
    engine = AgentEngine(db)
    app.state.db = db
    app.state.engine = engine

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "engine": engine.active_engine_name}

    @app.post("/api/runs")
    async def create_run(body: CreateRunRequest) -> dict[str, Any]:
        return await engine.start_run(body.prompt)

    @app.get("/api/runs")
    async def list_runs(limit: int = 20) -> list[dict[str, Any]]:
        return db.list_runs(limit=limit)

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        run = db.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @app.get("/api/runs/{run_id}/stream")
    async def stream_run(run_id: str) -> StreamingResponse:
        return StreamingResponse(
            engine.stream_events(run_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    @app.post("/api/runs/{run_id}/approve")
    async def approve_run(run_id: str) -> dict[str, Any]:
        try:
            return await engine.approve_pending(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/reject")
    async def reject_run(run_id: str, body: RejectRequest) -> dict[str, Any]:
        try:
            return await engine.reject_pending(run_id, feedback=body.feedback)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/evals/run")
    async def trigger_evals() -> dict[str, Any]:
        return await run_eval_suite(db, engine)

    @app.get("/api/evals")
    async def get_evals(limit: int = 10) -> list[dict[str, Any]]:
        return db.list_eval_runs(limit=limit)

    return app


app = create_app()
