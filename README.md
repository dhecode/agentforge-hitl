# AgentForge HITL — Full-Stack Human-in-the-Loop AI Agent

A production-pattern **Full-Stack Agentic AI Control Plane** built with **FastAPI**, **React + TypeScript + Tailwind CSS**, **Server-Sent Events (SSE)**, and **SQLite**.

Unlike basic LLM chat wrappers, AgentForge implements a **pausable async state machine** with **risk-classified tool execution**, **Human-in-the-Loop (HITL) approval gates**, **full trace persistence**, and an **automated evaluation suite**.

## Architecture

```mermaid
flowchart LR
    UI["React + TypeScript UI<br/>(SSE Stream + HITL Controls)"] -->|POST /api/runs| API["FastAPI Backend"]
    UI -->|EventSource /stream| API
    UI -->|POST /approve or /reject| API
    API --> Engine["AgentEngine State Machine"]
    Engine -->|Safe Tools| Safe["search_knowledge_base<br/>analyze_metrics"]
    Engine -->|Risky Tools: Pause| Gate{"HITL Approval Gate<br/>(awaiting_approval)"}
    Gate -->|Approved| Risky["run_sql_query<br/>create_action_plan"]
    Engine --> DB[("SQLite Persistence<br/>runs, steps, eval_runs")]
    Evals["Automated Eval Suite"] --> Engine
```

## Key Features
- **Real-Time SSE Streaming:** Streams `plan`, `tool_call`, `approval_required`, `tool_result`, and `final_answer` events live to the browser.
- **Human-in-the-Loop (HITL) Safety Gate:** High-impact tools (`run_sql_query`, `create_action_plan`) automatically pause execution in `awaiting_approval` state until an operator clicks **Approve & Execute** or **Reject** (with feedback).
- **Zero-Key Quickstart + Optional OpenAI:** Runs out-of-the-box using the built-in deterministic smart planner, and automatically upgrades synthesis to `gpt-4o-mini` when `OPENAI_API_KEY` is set.
- **SQLite Trace & Replay:** Every run, step, latency, and evaluation result is persisted in SQLite.
- **Built-in Automated Evals:** One-click evaluation suite verifying HITL gate enforcement, approval resumption, and safe rejection handling.

## Quick Start

### 1. Backend (FastAPI)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (React + Vite)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 3. Run Tests
```bash
cd backend
python -m pytest -v
```

## Learn How It Works
New to Agentic AI or Full-Stack? Read **[LEARNING_GUIDE.md](./LEARNING_GUIDE.md)** for a beginner-friendly walkthrough of every file, concept, and how to explain this project in interviews.
