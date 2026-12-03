import { useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronRight,
  Clock,
  Cpu,
  FlaskConical,
  History,
  Play,
  ShieldAlert,
  Sparkles,
  Terminal,
  XCircle,
} from 'lucide-react'

interface Step {
  id: number
  step_index: number
  step_type: 'plan' | 'tool_call' | 'approval_required' | 'tool_result' | 'final_answer'
  title: string
  payload: Record<string, any>
  latency_ms: number
}

interface PendingTool {
  tool: string
  args: Record<string, any>
  rationale: string
}

interface RunDetail {
  id: string
  prompt: string
  status: 'running' | 'awaiting_approval' | 'completed' | 'rejected' | 'failed'
  engine: string
  final_answer: string | null
  pending_tool: PendingTool | null
  total_latency_ms: number
  steps: Step[]
}

interface RunSummary {
  id: string
  prompt: string
  status: string
  engine: string
  created_at: string
}

interface EvalRun {
  id: string
  total_cases: number
  passed_cases: number
  pass_rate: number
  results: { name: string; passed: boolean; detail: string }[]
  created_at: string
}

const EXAMPLE_PROMPTS = [
  'Investigate p99 latency spike with SQL telemetry and recommend a fix',
  'Analyze RAG cache misses and create an action plan',
  'Run SQL query on service_telemetry to audit error rates and cost',
]

const STATUS_BADGE: Record<string, string> = {
  running: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  awaiting_approval: 'bg-amber-500/15 text-amber-300 border-amber-500/40 animate-pulse',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
}

export default function App() {
  const [tab, setTab] = useState<'agent' | 'evals'>('agent')
  const [prompt, setPrompt] = useState(EXAMPLE_PROMPTS[0])
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [activeRun, setActiveRun] = useState<RunDetail | null>(null)
  const [rejectReason, setRejectReason] = useState('')
  const [engineName, setEngineName] = useState('local-smart-engine')
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([])
  const [runningEval, setRunningEval] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const eventSourceRef = useRef<EventSource | null>(null)

  const refreshRuns = async () => {
    const res = await fetch('/api/runs')
    if (res.ok) setRuns(await res.json())
  }

  const refreshEvals = async () => {
    const res = await fetch('/api/evals')
    if (res.ok) setEvalRuns(await res.json())
  }

  const fetchRunDetail = async (runId: string) => {
    const res = await fetch(`/api/runs/${runId}`)
    if (res.ok) {
      const data: RunDetail = await res.json()
      setActiveRun(data)
    }
  }

  useEffect(() => {
    fetch('/api/health')
      .then((r) => r.json())
      .then((d) => d.engine && setEngineName(d.engine))
      .catch(() => {})
    refreshRuns()
    refreshEvals()
    return () => eventSourceRef.current?.close()
  }, [])

  const connectStream = (runId: string) => {
    eventSourceRef.current?.close()
    const es = new EventSource(`/api/runs/${runId}/stream`)
    eventSourceRef.current = es

    es.onmessage = async (ev) => {
      const parsed = JSON.parse(ev.data)
      if (parsed.type === 'done') {
        es.close()
        await fetchRunDetail(runId)
        await refreshRuns()
        return
      }
      await fetchRunDetail(runId)
    }

    es.onerror = () => {
      es.close()
    }
  }

  const handleStartRun = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!prompt.trim() || submitting) return
    setSubmitting(true)
    setTab('agent')
    try {
      const res = await fetch('/api/runs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt }),
      })
      if (res.ok) {
        const run: RunDetail = await res.json()
        setActiveRun(run)
        connectStream(run.id)
        refreshRuns()
      }
    } finally {
      setSubmitting(false)
    }
  }

  const handleApprove = async () => {
    if (!activeRun) return
    await fetch(`/api/runs/${activeRun.id}/approve`, { method: 'POST' })
    await fetchRunDetail(activeRun.id)
    connectStream(activeRun.id)
  }

  const handleReject = async () => {
    if (!activeRun) return
    await fetch(`/api/runs/${activeRun.id}/reject`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ feedback: rejectReason || 'Rejected by operator' }),
    })
    setRejectReason('')
    await fetchRunDetail(activeRun.id)
    refreshRuns()
  }

  const handleRunEvals = async () => {
    setRunningEval(true)
    try {
      await fetch('/api/evals/run', { method: 'POST' })
      await refreshEvals()
      await refreshRuns()
    } finally {
      setRunningEval(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Top Navbar */}
      <header className="border-b border-slate-800/80 bg-slate-900/60 backdrop-blur px-6 py-3.5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-sky-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-sky-500/20">
            <Bot className="h-5 w-5 text-white" />
          </div>
          <div>
            <h1 className="font-semibold text-base tracking-tight flex items-center gap-2">
              AgentForge <span className="text-xs px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-300 border border-sky-500/30">HITL Control Plane</span>
            </h1>
            <p className="text-xs text-slate-400">Streaming Multi-Step Agent • Human-in-the-Loop Gate • SQLite Trace • Evals</p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="text-xs px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 text-slate-300 flex items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5 text-emerald-400" />
            {engineName}
          </span>
          <div className="flex bg-slate-900 border border-slate-800 rounded-lg p-0.5">
            <button
              onClick={() => setTab('agent')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
                tab === 'agent' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              Agent Studio
            </button>
            <button
              onClick={() => setTab('evals')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition flex items-center gap-1.5 ${
                tab === 'evals' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-white'
              }`}
            >
              <FlaskConical className="h-3.5 w-3.5" />
              Evals ({evalRuns[0]?.pass_rate ?? '—'}%)
            </button>
          </div>
        </div>
      </header>

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 max-w-7xl w-full mx-auto gap-5 p-6">
        {/* Left Sidebar: History & Quick Prompts */}
        <aside className="lg:col-span-4 space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-4 space-y-3">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 text-sky-400" />
              Example Scenarios
            </div>
            <div className="space-y-2">
              {EXAMPLE_PROMPTS.map((ex) => (
                <button
                  key={ex}
                  onClick={() => setPrompt(ex)}
                  className="w-full text-left text-xs p-2.5 rounded-xl border border-slate-800 bg-slate-950/60 hover:border-sky-500/40 hover:bg-slate-900 transition flex items-center justify-between gap-2"
                >
                  <span className="line-clamp-2 text-slate-300">{ex}</span>
                  <ChevronRight className="h-3.5 w-3.5 text-slate-500 shrink-0" />
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-4 space-y-3">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
              <History className="h-3.5 w-3.5 text-indigo-400" />
              Recent Runs (SQLite)
            </div>
            <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
              {runs.length === 0 && (
                <p className="text-xs text-slate-500">No runs yet. Launch your first agent task!</p>
              )}
              {runs.map((r) => (
                <button
                  key={r.id}
                  onClick={() => {
                    setTab('agent')
                    fetchRunDetail(r.id)
                  }}
                  className={`w-full text-left p-2.5 rounded-xl border transition ${
                    activeRun?.id === r.id
                      ? 'border-sky-500/50 bg-sky-500/10'
                      : 'border-slate-800/80 bg-slate-950/50 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="font-mono text-[11px] text-slate-400">#{r.id}</span>
                    <span className={`text-[10px] px-2 py-0.5 rounded-full border ${STATUS_BADGE[r.status] ?? 'bg-slate-800 text-slate-300'}`}>
                      {r.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-200 line-clamp-2">{r.prompt}</p>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* Main Workspace */}
        <main className="lg:col-span-8 space-y-5">
          {tab === 'agent' ? (
            <>
              {/* Prompt Composer */}
              <form onSubmit={handleStartRun} className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
                <label className="text-xs font-semibold uppercase tracking-wider text-slate-400 block">
                  Agent Objective
                </label>
                <div className="flex gap-2">
                  <input
                    value={prompt}
                    onChange={(e) => setPrompt(e.target.value)}
                    placeholder="Ask the agent to investigate metrics, query SQL, or draft a remediation plan..."
                    className="flex-1 rounded-xl bg-slate-950 border border-slate-800 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  />
                  <button
                    type="submit"
                    disabled={submitting}
                    className="px-4 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-sm font-medium text-white flex items-center gap-2 transition cursor-pointer"
                  >
                    <Play className="h-4 w-4" />
                    Run Agent
                  </button>
                </div>
              </form>

              {/* HITL Approval Banner */}
              {activeRun?.status === 'awaiting_approval' && activeRun.pending_tool && (
                <div className="rounded-2xl border-2 border-amber-500/60 bg-amber-950/25 p-5 space-y-4 shadow-lg shadow-amber-500/10">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex items-center gap-3">
                      <div className="h-10 w-10 rounded-xl bg-amber-500/20 flex items-center justify-center text-amber-300">
                        <ShieldAlert className="h-5 w-5" />
                      </div>
                      <div>
                        <h3 className="text-sm font-semibold text-amber-200">
                          Human-in-the-Loop Approval Required
                        </h3>
                        <p className="text-xs text-amber-300/80">
                          Agent paused before executing sensitive tool <code className="font-mono bg-amber-500/20 px-1.5 py-0.5 rounded">{activeRun.pending_tool.tool}</code>
                        </p>
                      </div>
                    </div>
                  </div>

                  <p className="text-xs text-slate-300">{activeRun.pending_tool.rationale}</p>

                  <pre className="text-xs font-mono bg-slate-950/90 border border-slate-800 rounded-xl p-3 overflow-x-auto text-amber-100">
                    {JSON.stringify(activeRun.pending_tool.args, null, 2)}
                  </pre>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={handleApprove}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white flex items-center gap-1.5 cursor-pointer"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      Approve & Execute
                    </button>
                    <input
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="Optional rejection feedback..."
                      className="flex-1 min-w-48 rounded-xl bg-slate-950 border border-slate-800 px-3 py-2 text-xs text-slate-200"
                    />
                    <button
                      onClick={handleReject}
                      className="px-4 py-2 rounded-xl bg-rose-600/90 hover:bg-rose-500 text-xs font-semibold text-white flex items-center gap-1.5 cursor-pointer"
                    >
                      <XCircle className="h-4 w-4" />
                      Reject
                    </button>
                  </div>
                </div>
              )}

              {/* Execution Trace */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-sm font-semibold">
                    <Activity className="h-4 w-4 text-sky-400" />
                    Live Execution Trace {activeRun ? `(#${activeRun.id})` : ''}
                  </div>
                  {activeRun && (
                    <span className={`text-xs px-2.5 py-0.5 rounded-full border ${STATUS_BADGE[activeRun.status] ?? ''}`}>
                      {activeRun.status}
                    </span>
                  )}
                </div>

                {!activeRun ? (
                  <div className="py-12 text-center text-slate-500 text-sm">
                    Select an example scenario and click <strong className="text-slate-300">Run Agent</strong> to watch live SSE tool streaming and HITL gating.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {activeRun.steps.map((step) => (
                      <div key={step.id} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Terminal className="h-3.5 w-3.5 text-sky-400" />
                            <span className="text-xs font-semibold text-slate-200">{step.title}</span>
                            <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                              {step.step_type}
                            </span>
                          </div>
                          {step.latency_ms > 0 && (
                            <span className="text-[11px] text-slate-500 flex items-center gap-1">
                              <Clock className="h-3 w-3" /> {step.latency_ms} ms
                            </span>
                          )}
                        </div>
                        <pre className="text-[11px] font-mono text-slate-300 bg-slate-900/70 rounded-lg p-2.5 overflow-x-auto max-h-48">
                          {JSON.stringify(step.payload, null, 2)}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : (
            /* Automated Evals Panel */
            <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-5 space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold flex items-center gap-2">
                    <FlaskConical className="h-4 w-4 text-sky-400" />
                    Automated Agent Evaluation Suite
                  </h2>
                  <p className="text-xs text-slate-400">
                    Verifies HITL gate enforcement, approval resumption, and safe rejection handling.
                  </p>
                </div>
                <button
                  onClick={handleRunEvals}
                  disabled={runningEval}
                  className="px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-xs font-semibold text-white cursor-pointer"
                >
                  {runningEval ? 'Running Evals...' : 'Run Eval Suite'}
                </button>
              </div>

              {evalRuns.length === 0 ? (
                <div className="py-10 text-center text-sm text-slate-500">
                  Click <strong className="text-slate-300">Run Eval Suite</strong> to benchmark the agent state machine.
                </div>
              ) : (
                <div className="space-y-4">
                  {evalRuns.map((er) => (
                    <div key={er.id} className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-xs text-slate-400">Eval #{er.id}</span>
                        <span className="text-xs font-semibold text-emerald-300">
                          {er.passed_cases}/{er.total_cases} Passed ({er.pass_rate}%)
                        </span>
                      </div>
                      <div className="space-y-2">
                        {er.results.map((c) => (
                          <div key={c.name} className="flex items-center justify-between text-xs p-2 rounded-lg bg-slate-900/70">
                            <span className="flex items-center gap-2">
                              {c.passed ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                              ) : (
                                <AlertTriangle className="h-4 w-4 text-rose-400" />
                              )}
                              {c.name}
                            </span>
                            <span className="text-slate-400 font-mono text-[11px]">{c.detail}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
