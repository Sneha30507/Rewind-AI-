import { timeAgo } from '../../format'
import type { AgentTaskSummary } from '../../types'
import { panelCls } from '../../ui'
import { EmptyState } from '../States'
import { ProgressBar, StatusBadge } from './status'

interface Props {
  tasks: AgentTaskSummary[]
  selectedId: number | null
  onSelect: (id: number) => void
}

export default function HistoryList({ tasks, selectedId, onSelect }: Props) {
  if (tasks.length === 0) return <EmptyState>No tasks yet. Your execution history will appear here.</EmptyState>
  return (
    <section className={`${panelCls} p-4`} aria-label="Execution history">
      <h2 className="mb-3 px-1 text-lg font-semibold text-white">Execution history</h2>
      <ul className="space-y-2">
        {tasks.map((t) => (
          <li key={t.id}>
            <button
              type="button" onClick={() => onSelect(t.id)} aria-current={selectedId === t.id}
              className={`w-full rounded-xl border p-3 text-left transition-colors ${
                selectedId === t.id ? 'border-brand bg-brand-dark/30' : 'border-line hover:bg-ink-700'
              }`}
            >
              <span className="flex items-start justify-between gap-2">
                <span className="min-w-0 truncate font-medium text-white">{t.title}</span>
                <StatusBadge status={t.status} kind="task" />
              </span>
              <span className="mt-2 block"><ProgressBar value={t.progress} label={`Progress of ${t.title}`} /></span>
              <span className="mt-1.5 block text-xs text-muted">
                {t.steps_done}/{t.steps_total} steps{t.steps_failed ? ` · ${t.steps_failed} failed` : ''} · {timeAgo(t.updated_at)}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
