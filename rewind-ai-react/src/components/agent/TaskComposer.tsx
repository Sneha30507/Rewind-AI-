import { FormEvent, useState } from 'react'
import { agentApi } from '../../endpoints'
import { errorMessage } from '../../format'
import type { AgentPlanPreview, ProjectRecord } from '../../types'
import { ghostBtn, inputCls, panelCls, primaryBtn } from '../../ui'
import Icon from '../Icon'
import { InlineError } from '../States'
import { PriorityTag } from './status'

const examples = [
  'Analyze my project and find possible improvements',
  'Clean up my duplicate memories',
  '1. Design the database schema (urgent)\n2. Build the API, then write tests\n3. Optional: polish the docs',
]

interface Props {
  projects: ProjectRecord[]
  busy: boolean
  onCreate: (instruction: string, projectId: number | undefined, autoStart: boolean) => Promise<void>
}

export default function TaskComposer({ projects, busy, onCreate }: Props) {
  const [instruction, setInstruction] = useState('')
  const [projectId, setProjectId] = useState('')
  const [preview, setPreview] = useState<AgentPlanPreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [previewing, setPreviewing] = useState(false)

  const pid = projectId ? Number(projectId) : undefined
  const ready = instruction.trim().length >= 3

  async function showPreview() {
    setError(null)
    setPreviewing(true)
    try {
      setPreview(await agentApi.preview(instruction.trim(), pid))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPreviewing(false)
    }
  }

  async function submit(e: FormEvent, autoStart: boolean) {
    e.preventDefault()
    if (!ready) return
    setError(null)
    try {
      await onCreate(instruction.trim(), pid, autoStart)
      setInstruction('')
      setPreview(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <form className={`${panelCls} p-5`} onSubmit={(e) => void submit(e, false)}>
      <h2 className="text-lg font-semibold text-white">Give the agent a task</h2>
      <p className="mt-1 text-sm text-muted">Describe what you want in plain language. The agent plans it. Nothing runs until you approve the plan.</p>

      <label htmlFor="agent-instruction" className="mb-1 mt-4 block text-sm text-muted">Instruction</label>
      <textarea
        id="agent-instruction" rows={4} maxLength={2000} value={instruction}
        onChange={(e) => { setInstruction(e.target.value); setPreview(null) }}
        placeholder="e.g. Analyze my project and find possible improvements"
        className={`${inputCls} w-full py-2.5`}
      />

      <div className="mt-2 flex flex-wrap gap-1.5">
        {examples.map((text) => (
          <button
            key={text} type="button" onClick={() => { setInstruction(text); setPreview(null) }}
            className="max-w-full truncate rounded-full border border-line-strong px-3 py-1 text-xs text-muted hover:border-brand hover:text-white"
          >
            {text.split('\n')[0]}
          </button>
        ))}
      </div>

      <label htmlFor="agent-project" className="mb-1 mt-4 block text-sm text-muted">Project (optional)</label>
      <select id="agent-project" value={projectId} onChange={(e) => { setProjectId(e.target.value); setPreview(null) }} className={`${inputCls} w-full`}>
        <option value="">All projects / no specific project</option>
        {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
      </select>

      <div className="mt-4 flex flex-wrap gap-2">
        <button type="submit" disabled={busy || !ready} className={`${primaryBtn} disabled:opacity-50`}>
          <Icon name="bolt" /> Generate plan
        </button>
        <button type="button" disabled={!ready || previewing} onClick={() => void showPreview()} className={`${ghostBtn} disabled:opacity-50`}>
          {previewing ? 'Previewing…' : 'Preview plan'}
        </button>
      </div>
      <div className="mt-3"><InlineError message={error} /></div>

      {preview && (
        <div className="mt-4 rounded-xl border border-line bg-ink-950 p-4" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-white">{preview.title}</h3>
            <span className="text-xs text-muted">~{preview.estimated_minutes} min total · {preview.intent.replace('_', ' ')}</span>
          </div>
          <ol className="mt-3 space-y-2">
            {preview.steps.map((s) => (
              <li key={s.position} className="text-sm">
                <span className="text-white">{s.position}. {s.title}</span>
                <span className="ml-2 inline-flex flex-wrap gap-x-2 text-xs text-muted">
                  <PriorityTag priority={s.priority} />
                  <span>~{s.estimated_minutes} min</span>
                  {s.depends_on.length > 0 && <span>after {s.depends_on.join(', ')}</span>}
                  {s.tool === 'manual' && <span>you do this</span>}
                  {s.requires_approval && <span className="text-amber-300">needs your approval</span>}
                </span>
              </li>
            ))}
          </ol>
          <p className="mt-3 text-xs text-dim">{preview.estimate_note}</p>
        </div>
      )}
    </form>
  )
}
