import { useCallback, useEffect, useState } from 'react'
import { agentApi } from '../../endpoints'
import { errorMessage } from '../../format'
import type { AgentReportRecord } from '../../types'
import { ghostBtn, panelCls, primaryBtn } from '../../ui'
import Icon from '../Icon'
import { EmptyState, ErrorState, InlineError, LoadingState } from '../States'

const statusTone: Record<string, string> = {
  Completed: 'text-emerald-300', Failed: 'text-[#F2B8C6]', Cancelled: 'text-dim',
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="mt-5"><h3 className="mb-2 font-semibold text-white">{title}</h3>{children}</section>
}

export default function ReportPanel({ taskId }: { taskId: number }) {
  const [report, setReport] = useState<AgentReportRecord | null>(null)
  const [loading, setLoading] = useState(true)
  const [missing, setMissing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true); setError(null); setMissing(false)
    try {
      setReport(await agentApi.report(taskId))
    } catch (err) {
      const status = (err as { status?: number }).status
      if (status === 404) { setMissing(true); setReport(null) } else setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [taskId])

  useEffect(() => { void load() }, [load])

  async function save() {
    setSaving(true); setActionError(null)
    try { setReport(await agentApi.saveReport(taskId)) } catch (err) { setActionError(errorMessage(err)) } finally { setSaving(false) }
  }

  function download() {
    if (!report) return
    const url = URL.createObjectURL(new Blob([report.markdown], { type: 'text/markdown' }))
    const a = document.createElement('a')
    a.href = url; a.download = `agent-report-${taskId}.md`; a.click()
    URL.revokeObjectURL(url)
  }

  if (loading) return <LoadingState label="Loading report…" />
  if (error) return <ErrorState message={error} onRetry={() => void load()} />
  if (missing || !report) return <EmptyState>A report is created when the task finishes (or is cancelled).</EmptyState>

  const c = report.content
  return (
    <article className={`${panelCls} p-5`} aria-label="Task report">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">{c.task.title}</h2>
          <p className={`mt-1 text-sm font-semibold ${statusTone[c.final_status] ?? 'text-muted'}`}>Final status: {c.final_status}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={download} className={ghostBtn}><Icon name="upload" className="h-[18px] w-[18px] rotate-180" /> Download .md</button>
          <button type="button" disabled={saving || report.saved_memory_id !== null} onClick={() => void save()} className={`${primaryBtn} disabled:opacity-60`}>
            <Icon name="database" /> {report.saved_memory_id ? 'Saved to vault' : saving ? 'Saving…' : 'Save to vault'}
          </button>
        </div>
      </div>
      <div className="mt-2"><InlineError message={actionError} /></div>

      <Section title="Task summary">
        <p className="text-sm text-muted">{c.summary}</p>
        {c.task.duration_seconds !== null && <p className="mt-1 text-xs text-dim">Duration: {c.task.duration_seconds}s</p>}
      </Section>
      <Section title="Execution plan">
        <ol className="space-y-1 text-sm text-muted">
          {c.execution_plan.map((s) => <li key={s.position}>{s.position}. <span className="text-white">{s.title}</span> · {s.priority} · ~{s.estimated_minutes} min{s.depends_on.length ? ` · after ${s.depends_on.join(', ')}` : ''}</li>)}
        </ol>
      </Section>
      <Section title="Actions performed">
        <ul className="space-y-1 text-sm text-muted">
          {c.actions_performed.map((a) => <li key={a.position}>Step {a.position} <span className="text-white">{a.title}</span> — <span className="font-medium">{a.status}</span>{a.summary ? `: ${a.summary}` : ''}</li>)}
        </ul>
      </Section>
      <Section title="Results">
        {c.results.length === 0 ? <p className="text-sm text-muted">No results were produced.</p> : (
          <ul className="space-y-1 text-sm text-muted">{c.results.map((r) => <li key={r.position}><span className="text-white">{r.title}</span>: {r.summary}</li>)}</ul>
        )}
      </Section>
      <Section title="Errors encountered">
        {c.errors.length === 0 ? <p className="text-sm text-muted">None.</p> : (
          <ul className="space-y-2 text-sm">
            {c.errors.map((e) => (
              <li key={e.position} className="rounded-lg border border-[#5A2A3A] bg-[#1A0F1C] p-3">
                <p className="text-[#F2B8C6]">Step {e.position} {e.title}: {e.message}</p>
                {e.cause && <p className="text-muted">Likely cause: {e.cause}</p>}
                {e.suggestion && <p className="text-muted">What to do: {e.suggestion}</p>}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Improvements suggested">
        {c.improvements.length === 0 ? <p className="text-sm text-muted">None.</p> : (
          <ul className="space-y-1 text-sm text-muted">{c.improvements.map((i, n) => <li key={n}><span className="text-xs font-semibold uppercase text-brand-link">{i.priority}</span> <span className="text-white">{i.title}</span> → {i.action}</li>)}</ul>
        )}
      </Section>
    </article>
  )
}
