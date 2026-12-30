import { FormEvent, useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { agentApi, memoriesApi } from '../../endpoints'
import { errorMessage } from '../../format'
import type { ContextItem, DuplicateGroups, RelatedMemory } from '../../types'
import { dangerBtn, ghostBtn, inputCls, panelCls, primaryBtn } from '../../ui'
import { EmptyState, ErrorState, InlineError, LoadingState } from '../States'

const sourceLabel = { memory: 'Memory', project_memory: 'Project note', project: 'Project', task: 'Earlier task' }

export default function MemoryIntel({ onChanged }: { onChanged: () => void }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<ContextItem[] | null>(null)
  const [related, setRelated] = useState<{ id: number; items: RelatedMemory[] } | null>(null)
  const [dups, setDups] = useState<DuplicateGroups | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const loadDuplicates = useCallback(async () => {
    setLoadError(null)
    try { setDups(await agentApi.duplicates()) } catch (err) { setLoadError(errorMessage(err)) }
  }, [])
  useEffect(() => { void loadDuplicates() }, [loadDuplicates])

  async function search(e: FormEvent) {
    e.preventDefault()
    if (!q.trim()) return
    setBusy(true); setError(null); setRelated(null)
    try { setResults((await agentApi.searchMemory(q.trim())).items) } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }

  async function showRelated(id: number) {
    setError(null)
    try { setRelated({ id, items: (await agentApi.related(id)).items }) } catch (err) { setError(errorMessage(err)) }
  }

  async function removeDuplicate(id: number, title: string) {
    if (!window.confirm(`Permanently delete the memory “${title}”? This cannot be undone.`)) return
    setError(null)
    try { await memoriesApi.remove(id); await loadDuplicates(); onChanged() } catch (err) { setError(errorMessage(err)) }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <section className={`${panelCls} p-5`} aria-label="Search saved context">
        <h2 className="text-lg font-semibold text-white">Search your context</h2>
        <p className="mt-1 text-sm text-muted">Finds relevant memories, project notes, projects and earlier agent tasks, ranked by keyword relevance.</p>
        <form onSubmit={(e) => void search(e)} className="mt-4 flex gap-2">
          <label htmlFor="mem-q" className="sr-only">Search text</label>
          <input id="mem-q" value={q} onChange={(e) => setQ(e.target.value)} maxLength={300} placeholder="e.g. deployment checklist" className={`${inputCls} min-w-0 flex-1`} />
          <button type="submit" disabled={busy || !q.trim()} className={`${primaryBtn} disabled:opacity-50`}>Search</button>
        </form>
        <div className="mt-3"><InlineError message={error} /></div>
        {results && results.length === 0 && <p className="mt-4 text-sm text-muted">Nothing relevant found.</p>}
        {results && results.length > 0 && (
          <ul className="mt-4 space-y-3">
            {results.map((r) => (
              <li key={`${r.source}-${r.id}`} className="rounded-xl border border-line bg-ink-950 p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span><span className="mr-2 rounded border border-line-strong px-1.5 py-0.5 text-[11px] text-muted">{sourceLabel[r.source]}</span><span className="font-medium text-white">{r.title}</span></span>
                  <span className="text-xs text-dim">relevance {Math.min(100, Math.round(r.score * 100))}%</span>
                </div>
                {r.snippet && <p className="mt-1 text-muted">{r.snippet}</p>}
                {r.matched_terms.length > 0 && <p className="mt-1 text-xs text-dim">matched: {r.matched_terms.join(', ')}</p>}
                {r.source === 'memory' && <button type="button" onClick={() => void showRelated(r.id)} className="mt-2 text-xs text-brand-link hover:underline">Show related memories</button>}
                {related?.id === r.id && (
                  <ul className="mt-2 space-y-1 border-l border-brand pl-3 text-xs text-muted">
                    {related.items.length === 0 ? <li>No related memories.</li> : related.items.map((m) => (
                      <li key={m.id}><Link to={`/vault/${m.id}`} className="text-brand-link hover:underline">{m.title}</Link>{m.shared_tags.length ? ` · shared tags: ${m.shared_tags.join(', ')}` : ''} · similarity {Math.round(m.similarity * 100)}%</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={`${panelCls} p-5`} aria-label="Duplicate memories">
        <h2 className="text-lg font-semibold text-white">Duplicate memories</h2>
        <p className="mt-1 text-sm text-muted">Near-identical memories dilute search. The oldest in each group is kept; nothing is deleted unless you click.</p>
        <div className="mt-4">
          {loadError ? <ErrorState message={loadError} onRetry={() => void loadDuplicates()} />
            : !dups ? <LoadingState label="Checking for duplicates…" />
            : dups.groups.length === 0 ? <EmptyState>No duplicate memories found.</EmptyState>
            : (
              <ul className="space-y-3">
                {dups.groups.map((g) => (
                  <li key={g.keep.id} className="rounded-xl border border-line bg-ink-950 p-3 text-sm">
                    <p className="text-muted">Keep: <Link to={`/vault/${g.keep.id}`} className="text-white hover:underline">{g.keep.title}</Link></p>
                    <ul className="mt-2 space-y-2">
                      {g.duplicates.map((d) => (
                        <li key={d.id} className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-muted">Duplicate: {d.title}</span>
                          <button type="button" onClick={() => void removeDuplicate(d.id, d.title)} className={`${dangerBtn} !min-h-[36px] !px-3 text-xs`}>Delete</button>
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            )}
        </div>
        <p className="mt-4 text-xs text-dim">Want the agent to do it? Run the task “Clean up my duplicate memories”; it will ask for approval first.</p>
        <button type="button" onClick={() => void loadDuplicates()} className={`${ghostBtn} mt-3`}>Re-check</button>
      </section>
    </div>
  )
}
