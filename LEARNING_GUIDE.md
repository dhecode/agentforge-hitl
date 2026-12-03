# AgentForge HITL — Beginner's Zero-to-Hero Learning Guide

Welcome! Even if you are a beginner, this guide breaks down **every single concept** in `agentforge-hitl` into simple, plain-English mental models—plus **exact interview answers** you can use when talking to recruiters or engineers.

---

## 1. The Big Picture: What Did We Build?
Think of a normal ChatGPT clone as a **texting app**: you send a message, wait, and get text back.

**AgentForge** is different—it is an **Agentic System** (an AI that can *plan* and *use tools*):
1. You give it a goal (e.g., *"Investigate p99 latency spike with SQL telemetry"*).
2. It creates a **Plan** (which tools to call and why).
3. It calls **Safe Tools** automatically (like searching docs or reading metrics).
4. When it wants to run a **Sensitive Tool** (like running a SQL query or saving an action plan), it **PAUSES** and asks you (the human) for permission.
5. Once you click **Approve**, it finishes the job and saves the entire history in a database.

---

## 2. Folder-by-Folder Walkthrough

### `backend/` (Python + FastAPI — The "Brain")
- **`app/db.py` (Memory / Database):**
  - Uses **SQLite** (a lightweight database stored in a single file `agentforge.db`).
  - Stores 4 tables:
    - `runs`: Each task you started (`id`, `prompt`, `status`, `final_answer`).
    - `steps`: Every individual action the agent took (`plan`, `tool_call`, `tool_result`).
    - `eval_runs`: Results from the automated test/eval suite.
    - `service_telemetry`: Sample production metrics (`rag-retriever`, `llm-gateway`, etc.) so the SQL tool has real data to query.
- **`app/tools.py` (Hands of the Agent):**
  - Agents become useful when you give them **Tools** (Python functions).
  - Each tool has a `risk_level`:
    - `"safe"`: `search_knowledge_base`, `analyze_metrics` → runs automatically.
    - `"requires_approval"`: `run_sql_query`, `create_action_plan` → triggers the **Human-in-the-Loop (HITL)** pause!
- **`app/agent.py` (The State Machine):**
  - **What is a State Machine?** It just means a run can only be in clear states: `running` → `awaiting_approval` → `completed` (or `rejected`).
  - **What is SSE (Server-Sent Events)?** Normally, HTTP works like: *browser asks → server answers once → connection closes*. With **SSE** (`/api/runs/{id}/stream`), the connection stays open and the server pushes live updates step-by-step as they happen!
- **`app/evals.py` (Automated Quality Checks):**
  - In AI engineering, **Evals** are automated tests that check if your agent behaves safely and accurately.
  - Our eval suite automatically checks 3 critical behaviors:
    1. Does the SQL tool trigger `awaiting_approval`?
    2. Does clicking **Approve** resume and complete the run?
    3. Does clicking **Reject** stop the run safely without executing the risky tool?
- **`app/main.py` (The API Doors):**
  - Exposes URLs (`/api/runs`, `/api/runs/{id}/approve`, `/api/evals/run`) that the frontend calls.

### `frontend/` (React + TypeScript + Tailwind — The "Dashboard")
- **`src/App.tsx`:**
  - Uses `fetch()` to start runs, approve/reject, and trigger evals.
  - Uses `new EventSource('/api/runs/...')` to listen to the live **SSE stream** from FastAPI and update the UI in real time.
  - Proxies `/api/*` requests to `http://127.0.0.1:8000` via `vite.config.ts` so there are no CORS headaches during local development.

---

## 3. Five Key Terms to Know for Interviews

1. **Agent Loop:** Plan → Call Tool → Observe Result → Synthesize Final Answer.
2. **Human-in-the-Loop (HITL):** Pausing an autonomous agent before high-risk actions (SQL, payments, PRs, deletes) so a human can approve or reject with feedback.
3. **Server-Sent Events (SSE):** One-way real-time streaming from backend to frontend over standard HTTP. Simpler than WebSockets for AI streaming.
4. **State Persistence:** Saving `pending_tool` and `steps` in SQLite means if the user refreshes the page while the agent is paused, the approval card is still there!
5. **Evals:** Automated tests for AI behavior (tool routing, guardrail compliance, and pass rates).

---

## 4. How to Explain This Project in a Job Interview (30-Second Pitch)

> *"I built **AgentForge HITL**, a full-stack agentic AI control plane with FastAPI, React, SSE streaming, and SQLite. Instead of a basic chatbot, the agent plans multi-step tool calls, classifies tools by risk, and pauses execution in an `awaiting_approval` state before running sensitive actions like SQL queries. Operators can approve or reject with feedback in real time over SSE, every step is persisted in SQLite for replay, and I added an automated eval suite plus GitHub Actions CI."*

### Common Follow-Up Questions & Answers
- **Q: Why SSE instead of WebSockets?**
  - *A: Agent execution updates only need to flow server → client, while user actions (start, approve, reject) are standard REST POSTs. SSE works over plain HTTP, reconnects cleanly, and is simpler to scale.*
- **Q: How do you prevent the agent from running dangerous SQL?**
  - *A: Two layers: (1) `run_sql_query` is marked `requires_approval` so it cannot run without human sign-off, and (2) `db.run_readonly_sql` enforces `SELECT`-only queries.*
- **Q: What happens if the user refreshes the browser mid-run?**
  - *A: Because every step and `pending_tool` state is saved in SQLite, `/api/runs/{id}` restores the exact timeline and approval card immediately.*
