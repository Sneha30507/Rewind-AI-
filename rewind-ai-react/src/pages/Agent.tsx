import { useCallback, useEffect, useRef, useState } from 'react'
import HistoryList from '../components/agent/HistoryList'
import ExecutionView from '../components/agent/ExecutionView'
import MemoryIntel from '../components/agent/MemoryIntel'
import ReportPanel from '../components/agent/ReportPanel'
import TaskComposer from '../components/agent/TaskComposer'
import PageHeader from '../components/PageHeader'
import { EmptyState, ErrorState, InlineError, LoadingState } from '../components/States'
import { agentApi, projectsApi } from '../endpoints'
import { errorMessage } from '../format'
import type { AgentDashboard, AgentTaskRecord, AgentTaskSummary, ProjectRecord } from '../types'
import { panelCls } from '../ui'

type Tab = 'execution' | 'report' | 'memory'
const tabs: { id: Tab; label: string }[] = [
  { id: 'execution', label: 'Execution' },
  { id: 'report', label: 'Report' },
  { id: 'memory', label: 'Memory intelligence' },
]
const POLL_MS = 1000

function Stat({ label, value, tone = 'text-white' }: { label: string; value: number; tone?: string }) {
  return (
    <div className={`${panelCls} px-4 py-3`}>
      <p className={`text-2xl font-bold ${tone}`}>{value}</p>
      <p className="text-xs text-muted">{label}</p>
    </div>
  )
}

export default function Agent() {
  const [projects, setProjects] = useState<ProjectRecord[]>([])
  const [tasks, setTasks] = useState<AgentTaskSummary[]>([])
  const [dash, setDash] = useState<AgentDashboard | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [task, setTask] = useState<AgentTaskRecord | null>(null)
  const [tab, setTab] = useState<Tab>('execution')
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const lastStatus = useRef<string | null>(null)

  const refreshLists = useCallback(async () => {
    const [list, dashboard] = await Promise.all([agentApi.list({ limit: 30 }), agentApi.dashboard()])
    setTasks(list.items)
    setDash(dashboard)
    return list.items
  }, [])

  const openTask = useCallback(async (id: number) => {
    setSelectedId(id)
    setTab('execution')
    setActionError(null)
    try {
      const t = await agentApi.get(id)
      lastStatus.current = t.status
      setTask(t)
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }, [])

  const init = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const [p, items] = await Promise.all([projectsApi.list({ limit: 100 }), refreshLists()])
      setProjects(p.items)
      const open = items.find((t) => ['running', 'awaiting_approval', 'awaiting_user', 'planned'].includes(t.status)) ?? items[0]
      if (open) await openTask(open.id)
    } catch (err) {
      setLoadError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [openTask, refreshLists])

  useEffect(() => { void init() }, [init])

  // Live progress: poll the selected task while the agent is running.
  const polledId = task?.id
  const running = task?.status === 'running'
  useEffect(() => {
    if (!running || polledId === undefined) return
    let cancelled = false
    const timer = window.setInterval(async () => {
      try {
        const fresh = await agentApi.get(polledId)
        if (cancelled) return
        setTask(fresh)
        if (fresh.status !== 'running') void refreshLists().catch(() => undefined)
      } catch (err) {
        if (!cancelled) setActionError(errorMessage(err))
      }
    }, POLL_MS)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [running, polledId, refreshLists])

  // When a task finishes, jump to its report once so the user sees the outcome.
  useEffect(() => {
    if (!task) return
    const was = lastStatus.current
    lastStatus.current = task.status
    if (was === 'running' && ['completed', 'failed', 'cancelled'].includes(task.status)) setTab('report')
  }, [task])

  async function act(fn: () => Promise<AgentTaskRecord>) {
    setBusy(true)
    setActionError(null)
    try {
      const updated = await fn()
      lastStatus.current = updated.status
      setTask(updated)
      await refreshLists()
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function create(instruction: string, projectId: number | undefined, autoStart: boolean) {
    setBusy(true)
    try {
      const created = await agentApi.create(instruction, projectId, autoStart)
      setSelectedId(created.id)
      lastStatus.current = created.status
      setTask(created)
      setTab('execution')
      setActionError(null)
      await refreshLists()
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: number) {
    if (!window.confirm('Delete this task and its report from your history?')) return
    setBusy(true)
    setActionError(null)
    try {
      await agentApi.remove(id)
      setTask(null)
      setSelectedId(null)
      await refreshLists()
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const counts = dash?.counts

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-5 py-7 md:px-9">
      <div className="mx-auto max-w-6xl">
        <PageHeader title="AI Agent" subtitle="Plans multi-step tasks, runs them on your real data, and tells you exactly what happened." />

        {loading ? <LoadingState label="Loading agent…" /> : loadError ? <ErrorState message={loadError} onRetry={() => void init()} /> : (
          <>
            <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-5" aria-label="Agent overview">
              <Stat label="Running" value={counts?.running ?? 0} tone="text-brand-link" />
              <Stat label="Need your attention" value={(counts?.awaiting_approval ?? 0) + (counts?.awaiting_user ?? 0)} tone="text-amber-300" />
              <Stat label="Completed" value={counts?.completed ?? 0} tone="text-emerald-300" />
              <Stat label="Failed" value={counts?.failed ?? 0} tone="text-[#F2B8C6]" />
              <Stat label="Duplicate memories" value={dash?.memory.duplicate_groups ?? 0} />
            </div>

            {dash && dash.recent_failures.length > 0 && (
              <div role="status" className="mb-5 rounded-[14px] border border-[#5A2A3A] bg-[#1A0F1C] p-4 text-sm">
                <p className="font-medium text-[#F2B8C6]">Recent failure: {dash.recent_failures[0].step} (in “{dash.recent_failures[0].task_title}”)</p>
                <p className="mt-1 text-muted">{dash.recent_failures[0].message}{dash.recent_failures[0].suggestion ? ` ${dash.recent_failures[0].suggestion}` : ''}</p>
              </div>
            )}

            <div className="grid gap-5 lg:grid-cols-[minmax(300px,.85fr)_minmax(0,1.6fr)]">
              <div className="space-y-5">
                <TaskComposer projects={projects} busy={busy} onCreate={create} />
                <HistoryList tasks={tasks} selectedId={selectedId} onSelect={(id) => void openTask(id)} />
              </div>

              <div className="min-w-0">
                <div role="tablist" aria-label="Agent views" className="mb-4 flex flex-wrap gap-2">
                  {tabs.map((t) => (
                    <button
                      key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
                      className={`min-h-[40px] rounded-lg px-4 text-sm font-medium transition-colors ${
                        tab === t.id ? 'bg-brand-dark text-white' : 'border border-line-strong text-muted hover:text-white'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                <div className="mb-3"><InlineError message={actionError} /></div>

                {tab === 'memory' ? <MemoryIntel onChanged={() => void refreshLists().catch(() => undefined)} />
                  : !task ? <EmptyState>Select a task from your history, or give the agent a new one.</EmptyState>
                  : tab === 'report' ? <ReportPanel key={`${task.id}-${task.status}`} taskId={task.id} />
                  : (
                    <ExecutionView
                      task={task} busy={busy}
                      onStart={() => void act(() => agentApi.start(task.id))}
                      onCancel={() => void act(() => agentApi.cancel(task.id))}
                      onRetry={() => void act(() => agentApi.retry(task.id))}
                      onDelete={() => void remove(task.id)}
                      onApprove={(sid) => void act(() => agentApi.approve(task.id, sid))}
                      onReject={(sid) => void act(() => agentApi.reject(task.id, sid))}
                      onComplete={(sid) => void act(() => agentApi.completeStep(task.id, sid))}
                      onOpenReport={() => setTab('report')}
                    />
                  )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
