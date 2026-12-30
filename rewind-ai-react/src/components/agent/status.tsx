import type { Priority, StepStatus, TaskStatus } from '../../types'

const taskLabels: Record<TaskStatus, string> = {
  planned: 'Planned', running: 'Running', awaiting_approval: 'Needs approval',
  awaiting_user: 'Waiting for you', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled',
}

const stepLabels: Record<StepStatus, string> = {
  pending: 'Pending', running: 'Running', awaiting_approval: 'Needs approval', completed: 'Completed',
  failed: 'Failed', skipped: 'Skipped', rejected: 'Rejected', cancelled: 'Cancelled',
}

const tones: Record<string, string> = {
  planned: 'border-line-strong text-muted',
  pending: 'border-line-strong text-muted',
  running: 'border-brand text-brand-link',
  awaiting_approval: 'border-amber-500/40 text-amber-300',
  awaiting_user: 'border-amber-500/40 text-amber-300',
  completed: 'border-emerald-500/40 text-emerald-300',
  failed: 'border-[#5A2A3A] text-[#F2B8C6]',
  skipped: 'border-line-strong text-dim',
  rejected: 'border-line-strong text-dim',
  cancelled: 'border-line-strong text-dim',
}

export function StatusBadge({ status, kind }: { status: TaskStatus | StepStatus; kind: 'task' | 'step' }) {
  const label = kind === 'task' ? taskLabels[status as TaskStatus] : stepLabels[status as StepStatus]
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium ${tones[status]}`}>
      {status === 'running' && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-accent" aria-hidden="true" />}
      {label}
    </span>
  )
}

const priorityTone: Record<Priority, string> = {
  high: 'text-[#F2B8C6]', medium: 'text-amber-300', low: 'text-dim',
}

export function PriorityTag({ priority }: { priority: Priority }) {
  return <span className={`text-xs font-medium ${priorityTone[priority]}`}>{priority} priority</span>
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value}
      className="h-2 w-full overflow-hidden rounded-full bg-ink-700"
    >
      <div className="h-full rounded-full bg-brand transition-all duration-500" style={{ width: `${value}%` }} />
    </div>
  )
}

export const isOpen = (status: TaskStatus) =>
  ['planned', 'running', 'awaiting_approval', 'awaiting_user'].includes(status)
