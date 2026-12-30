import { formatDateTime, timeAgo } from '../../format'
import type { AgentStepRecord, AgentTaskRecord } from '../../types'
import { dangerBtn, ghostBtn, panelCls, primaryBtn } from '../../ui'
import Icon from '../Icon'
import { PriorityTag, ProgressBar, StatusBadge, isOpen } from './status'

interface Props {
  task: AgentTaskRecord
  busy: boolean
  onStart: () => void
  onCancel: () => void
  onRetry: () => void
  onDelete: () => void
  onApprove: (stepId: number) => void
  onReject: (stepId: number) => void
  onComplete: (stepId: number) => void
  onOpenReport: () => void
}

const sourceLabel = { memory: 'Memory', project_memory: 'Project note', project: 'Project', task: 'Earlier task' }
const logTone = { info: 'text-muted', warning: 'text-amber-300', error: 'text-[#F2B8C6]' }

function StepRow({ step, task, busy, onApprove, onReject, onComplete }: {
  step: AgentStepRecord; task: AgentTaskRecord; busy: boolean
  onApprove: (id: number) => void; onReject: (id: number) => void; onComplete: (id: number) => void
}) {
  const byPos = new Map(task.steps.map((s) => [s.position, s]))
  const depsDone = step.depends_on.every((d) => byPos.get(d)?.status === 'completed')
  const canComplete = step.tool === 'manual' && step.status === 'pending' && depsDone &&
    (task.status === 'awaiting_user' || task.status === 'awaiting_approval')
  const summary = step.result?.summary

  return (
    <li className="rounded-xl border border-line bg-ink-950 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium text-white"><span className="mr-2 text-dim">{step.position}.</span>{step.title}</p>
          <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted">
            <PriorityTag priority={step.priority} />
            <span>~{step.estimated_minutes} min</span>
            <span>{step.tool === 'manual' ? 'You complete this' : `Tool: ${step.tool.replace(/_/g, ' ')}`}</span>
            {step.depends_on.length > 0 && <span>after {step.depends_on.join(', ')}</span>}
            {step.attempts > 1 && <span className="text-amber-300">{step.attempts} attempts</span>}
          </p>
        </div>
        <StatusBadge status={step.status} kind="step" />
      </div>

      {step.description && step.tool !== 'recall_context' && <p className="mt-2 text-sm text-muted">{step.description}</p>}
      {summary && step.status !== 'failed' && <p className="mt-2 text-sm text-[#D0D0EA]">{summary}</p>}

      {typeof step.result?.content === 'string' && <p className="mt-2 max-h-60 overflow-y-auto whitespace-pre-wrap break-words text-sm text-muted">{step.result.content}</p>}

      {step.error && (step.status === 'failed' || step.status === 'skipped') && (
        <div role="alert" className="mt-3 rounded-lg border border-[#5A2A3A] bg-[#1A0F1C] p-3 text-sm">
          <p className="font-medium text-[#F2B8C6]">{step.error.message}</p>
          {step.error.cause && <p className="mt-1 text-muted"><span className="text-dim">Likely cause: </span>{step.error.cause}</p>}
          {step.error.suggestion && <p className="mt-1 text-muted"><span className="text-dim">What to do: </span>{step.error.suggestion}</p>}
        </div>
      )}

      {step.status === 'awaiting_approval' && (
        <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
          <p className="flex items-center gap-2 text-sm text-amber-300">
            <Icon name="shield" /> This step changes your data. It will not run until you approve it.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={() => onApprove(step.id)} className={`${primaryBtn} disabled:opacity-50`}>Approve and run</button>
            <button type="button" disabled={busy} onClick={() => onReject(step.id)} className={`${ghostBtn} disabled:opacity-50`}>Reject</button>
          </div>
        </div>
      )}

      {canComplete && (
        <button type="button" disabled={busy} onClick={() => onComplete(step.id)} className={`${ghostBtn} mt-3 disabled:opacity-50`}>
          <Icon name="check" /> Mark as done
        </button>
      )}
    </li>
  )
}

function finalOutput(task: AgentTaskRecord) {
  const withSuggestions = [...task.steps].reverse().find((s) => s.status === 'completed' && Array.isArray(s.result?.suggestions))
  return (withSuggestions?.result?.suggestions ?? []) as { priority: string; title: string; action: string }[]
}

export default function ExecutionView(props: Props) {
  const { task, busy, onStart, onCancel, onRetry, onDelete, onApprove, onReject, onComplete, onOpenReport } = props
  const finished = !isOpen(task.status)
  const output = finalOutput(task)
  const context = task.context?.items ?? []

  return (
    <div className="space-y-4">
      <section className={`${panelCls} p-5`} aria-label="Current task">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs font-bold uppercase tracking-[.16em] text-brand-accent">Current AI task</p>
            <h2 className="mt-1 text-xl font-semibold text-white">{task.title}</h2>
            <p className="mt-1 whitespace-pre-wrap text-sm text-muted">{task.instruction}</p>
          </div>
          <StatusBadge status={task.status} kind="task" />
        </div>

        <div className="mt-4" aria-live="polite">
          <div className="mb-1.5 flex justify-between text-xs text-muted">
            <span>{task.steps_done} of {task.steps_total} steps completed{task.steps_failed ? `, ${task.steps_failed} failed` : ''}</span>
            <span>{task.progress}%</span>
          </div>
          <ProgressBar value={task.progress} label="Overall progress" />
          <p className="mt-2 text-xs text-dim">
            Estimated ~{task.estimated_minutes} min of work (heuristic){task.started_at ? ` · started ${timeAgo(task.started_at)}` : ''}
          </p>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {task.status === 'planned' && <button type="button" disabled={busy} onClick={onStart} className={`${primaryBtn} disabled:opacity-50`}><Icon name="bolt" /> Approve &amp; run</button>}
          {task.status === 'failed' && <button type="button" disabled={busy} onClick={onRetry} className={`${primaryBtn} disabled:opacity-50`}>Retry failed steps</button>}
          {isOpen(task.status) && <button type="button" disabled={busy} onClick={onCancel} className={`${ghostBtn} disabled:opacity-50`}>{task.status === 'planned' ? 'Reject plan' : 'Cancel task'}</button>}
          {task.has_report && <button type="button" onClick={onOpenReport} className={ghostBtn}><Icon name="doc" /> View report</button>}
          {task.status !== 'running' && <button type="button" disabled={busy} onClick={onDelete} className={`${dangerBtn} disabled:opacity-50`}><Icon name="trash" /> Delete</button>}
        </div>

        {task.status === 'failed' && task.error && (
          <div role="alert" className="mt-4 rounded-lg border border-[#5A2A3A] bg-[#1A0F1C] p-3 text-sm">
            <p className="font-medium text-[#F2B8C6]">This task did not complete: {task.error.message}</p>
            {task.error.suggestion && <p className="mt-1 text-muted">{task.error.suggestion}</p>}
          </div>
        )}
      </section>

      {context.length > 0 && (
        <section className={`${panelCls} p-5`} aria-label="Context used">
          <h3 className="font-semibold text-white">Context the agent is using</h3>
          <ul className="mt-3 space-y-2">
            {context.map((c) => (
              <li key={`${c.source}-${c.id}`} className="text-sm">
                <span className="mr-2 rounded border border-line-strong px-1.5 py-0.5 text-[11px] text-muted">{sourceLabel[c.source]}</span>
                <span className="text-white">{c.title}</span>
                {c.snippet && <span className="text-muted"> — {c.snippet}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className={`${panelCls} p-5`} aria-label="Execution steps">
        <h3 className="mb-3 font-semibold text-white">Execution steps</h3>
        <ol className="space-y-3">
          {task.steps.map((s) => <StepRow key={s.id} step={s} task={task} busy={busy} onApprove={onApprove} onReject={onReject} onComplete={onComplete} />)}
        </ol>
      </section>

      {finished && (
        <section className={`${panelCls} p-5`} aria-label="Final output">
          <h3 className="font-semibold text-white">Final output</h3>
          {task.status === 'completed' && output.length === 0 && <p className="mt-2 text-sm text-muted">The task completed. Open the report for the full details.</p>}
          {task.status !== 'completed' && output.length === 0 && <p className="mt-2 text-sm text-muted">No output was produced because the task {task.status === 'failed' ? 'failed' : 'was cancelled'}. Open the report to see what did run.</p>}
          {output.length > 0 && (
            <ul className="mt-3 space-y-2">
              {output.map((o, i) => (
                <li key={i} className="text-sm"><span className="mr-2 text-xs font-semibold uppercase text-brand-link">{o.priority}</span><span className="text-white">{o.title}</span><span className="block text-muted">→ {o.action}</span></li>
              ))}
            </ul>
          )}
        </section>
      )}

      <section className={`${panelCls} p-5`} aria-label="Execution log">
        <h3 className="mb-3 font-semibold text-white">Execution log</h3>
        <ol className="max-h-64 space-y-1.5 overflow-y-auto font-mono text-xs">
          {task.logs.map((l) => (
            <li key={l.id} className={logTone[l.level]}>
              <time className="mr-2 text-dim">{formatDateTime(l.created_at)}</time>{l.message}
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
