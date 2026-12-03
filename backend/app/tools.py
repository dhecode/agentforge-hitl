"""Sandboxed agent tools with explicit risk classification for HITL gating."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .db import Database


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk_level: str  # "safe" or "requires_approval"
    handler: Callable[[Database, dict[str, Any]], dict[str, Any]]


KNOWLEDGE_BASE = [
    {
        "id": "kb-rag-cache",
        "title": "Hybrid RAG Latency & Redis Caching Playbook",
        "tags": ["rag", "latency", "p99", "redis", "cache", "bm25"],
        "summary": (
            "High p99 latency in rag-retriever (>1500ms) is usually caused by uncached "
            "dense embedding calls or oversized top-k reranking. Enabling Redis semantic "
            "caching with a 300s TTL and capping rerank candidates at k=20 typically "
            "reduces p99 latency by 55-65%."
        ),
    },
    {
        "id": "kb-llm-gateway",
        "title": "LLM Gateway Fallback & Cost Routing Guide",
        "tags": ["llm", "cost", "gateway", "routing", "429", "rate-limit"],
        "summary": (
            "Route simple classification/extraction prompts to smaller models and reserve "
            "frontier models for multi-step reasoning. Configure exponential backoff on "
            "HTTP 429s and circuit-break after 3 consecutive provider timeouts."
        ),
    },
    {
        "id": "kb-hitl-security",
        "title": "Human-in-the-Loop (HITL) Guardrail Policy",
        "tags": ["hitl", "security", "sql", "approval", "guardrails"],
        "summary": (
            "Read-only telemetry lookups are auto-approved. Any SQL execution against "
            "production tables or persistent action-plan writes must pause for explicit "
            "human approval before execution."
        ),
    },
]


def _search_knowledge_base(db: Database, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query", "")).lower()
    tokens = {t.strip(".,?!") for t in query.split() if len(t) > 2}
    scored = []
    for doc in KNOWLEDGE_BASE:
        haystack = f"{doc['title']} {doc['summary']} {' '.join(doc['tags'])}".lower()
        score = sum(1 for tok in tokens if tok in haystack)
        if score > 0:
            scored.append((score, doc))
    scored.sort(key=lambda x: x[0], reverse=True)
    matches = [d for _, d in scored[:2]] or [KNOWLEDGE_BASE[0]]
    return {"matches": matches, "count": len(matches)}


def _analyze_metrics(db: Database, args: dict[str, Any]) -> dict[str, Any]:
    service_filter = str(args.get("service", "")).strip().lower()
    rows = db.run_readonly_sql(
        "SELECT service, p99_latency_ms, error_rate, cost_usd, recorded_at FROM service_telemetry ORDER BY id ASC"
    )
    if service_filter:
        filtered = [r for r in rows if service_filter in r["service"].lower()]
        if filtered:
            rows = filtered
    worst = max(rows, key=lambda r: r["p99_latency_ms"])
    total_cost = round(sum(r["cost_usd"] for r in rows), 2)
    return {
        "samples": rows,
        "highest_latency_service": worst["service"],
        "peak_p99_ms": worst["p99_latency_ms"],
        "total_observed_cost_usd": total_cost,
    }


def _run_sql_query(db: Database, args: dict[str, Any]) -> dict[str, Any]:
    sql = str(args.get("sql", "SELECT service, p99_latency_ms, error_rate FROM service_telemetry"))
    rows = db.run_readonly_sql(sql)
    return {"sql": sql, "row_count": len(rows), "rows": rows}


def _create_action_plan(db: Database, args: dict[str, Any]) -> dict[str, Any]:
    title = str(args.get("title", "Production Remediation Plan"))
    steps = args.get("steps", [])
    return {
        "status": "saved",
        "title": title,
        "steps_count": len(steps),
        "steps": steps,
    }


TOOLS: dict[str, ToolSpec] = {
    "search_knowledge_base": ToolSpec(
        name="search_knowledge_base",
        description="Search internal engineering playbooks and architecture docs.",
        risk_level="safe",
        handler=_search_knowledge_base,
    ),
    "analyze_metrics": ToolSpec(
        name="analyze_metrics",
        description="Inspect service p99 latency, error rates, and LLM spend.",
        risk_level="safe",
        handler=_analyze_metrics,
    ),
    "run_sql_query": ToolSpec(
        name="run_sql_query",
        description="Execute a read-only SQL query against service_telemetry.",
        risk_level="requires_approval",
        handler=_run_sql_query,
    ),
    "create_action_plan": ToolSpec(
        name="create_action_plan",
        description="Persist a formal remediation or architecture action plan.",
        risk_level="requires_approval",
        handler=_create_action_plan,
    ),
}
