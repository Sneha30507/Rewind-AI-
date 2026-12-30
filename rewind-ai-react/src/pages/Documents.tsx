import { ChangeEvent, DragEvent, FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import DocumentInsights from '../components/DocumentInsights'
import Icon from '../components/Icon'
import PageHeader from '../components/PageHeader'
import { EmptyState, ErrorState, InlineError, LoadingState } from '../components/States'
import { assistantApi, knowledgeApi } from '../endpoints'
import { errorMessage, formatBytes, formatDateTime } from '../format'
import type { AiStatus, DocumentStatus, KnowledgeDocument, KnowledgeDocumentDetail, KnowledgeSearchResult } from '../types'
import { dangerBtn, ghostBtn, inputCls, panelCls, primaryBtn } from '../ui'

const ACCEPT = '.pdf,.txt,.docx'
const POLL_MS = 1500

const statusStyle: Record<DocumentStatus, { label: string; cls: string }> = {
  processing: { label: 'Processing', cls: 'border-[#3A3A7A] bg-[#17163A] text-brand-link' },
  ready: { label: 'Ready', cls: 'border-[#1F6B52] bg-[#0E2A22] text-[#7FE3B8]' },
  failed: { label: 'Failed', cls: 'border-[#5A2A3A] bg-[#1A0F1C] text-[#F2B8C6]' },
}

function StatusBadge({ status }: { status: DocumentStatus }) {
  const s = statusStyle[status]
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${s.cls}`}>
      {status === 'processing' && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-link" />}
      {s.label}
    </span>
  )
}

export default function Documents() {
  const [docs, setDocs] = useState<KnowledgeDocument[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [status, setStatus] = useState<AiStatus | null>(null)
  const [uploading, setUploading] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const fileInput = useRef<HTMLInputElement>(null)

  const [viewing, setViewing] = useState<KnowledgeDocumentDetail | null>(null)
  const [viewLoading, setViewLoading] = useState(false)
  const [insightsFor, setInsightsFor] = useState<KnowledgeDocument | null>(null)

  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [result, setResult] = useState<KnowledgeSearchResult | null>(null)

  const refreshStatus = useCallback(() => {
    assistantApi.status().then(setStatus).catch(() => setStatus(null))
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    knowledgeApi
      .list()
      .then((page) => !cancelled && setDocs(page.items))
      .catch((err) => !cancelled && setError(errorMessage(err)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [reloadKey])

  useEffect(refreshStatus, [refreshStatus])

  // While anything is still processing, re-check every 1.5 seconds.
  const anyProcessing = docs.some((d) => d.status === 'processing')
  useEffect(() => {
    if (!anyProcessing) return
    const id = window.setInterval(() => {
      knowledgeApi.list().then((page) => {
        setDocs(page.items)
        if (!page.items.some((d) => d.status === 'processing')) refreshStatus()
      }).catch(() => undefined)
    }, POLL_MS)
    return () => window.clearInterval(id)
  }, [anyProcessing, refreshStatus])

  const uploadFiles = async (files: FileList | File[]) => {
    const list = Array.from(files)
    if (!list.length) return
    setUploading(true)
    setActionError(null)
    setNotice(null)
    const failures: string[] = []
    for (const file of list) {
      try {
        const created = await knowledgeApi.upload(file)
        setDocs((prev) => [created, ...prev.filter((d) => d.id !== created.id)])
      } catch (err) {
        failures.push(`${file.name}: ${errorMessage(err)}`)
      }
    }
    if (failures.length) setActionError(failures.join('  |  '))
    else setNotice(list.length === 1 ? 'Upload received. Processing...' : `${list.length} uploads received. Processing...`)
    setUploading(false)
  }

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) void uploadFiles(e.target.files)
    e.target.value = '' // allow picking the same file again
  }

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setDragging(false)
    void uploadFiles(e.dataTransfer.files)
  }

  const view = async (doc: KnowledgeDocument) => {
    setViewLoading(true)
    setActionError(null)
    try {
      setViewing(await knowledgeApi.get(doc.id))
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setViewLoading(false)
    }
  }

  const remove = async (doc: KnowledgeDocument) => {
    if (!window.confirm(`Delete "${doc.filename}"? Its text and embeddings will be removed. This cannot be undone.`)) return
    setBusyId(doc.id)
    setActionError(null)
    try {
      const res = await knowledgeApi.remove(doc.id)
      setDocs((prev) => prev.filter((d) => d.id !== res.id))
      setResult((r) => (r ? { ...r, results: r.results.filter((x) => x.document_id !== res.id) } : r))
      if (viewing?.id === res.id) setViewing(null)
      if (insightsFor?.id === res.id) setInsightsFor(null)
      refreshStatus()
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  const reindex = async (doc: KnowledgeDocument) => {
    setBusyId(doc.id)
    setActionError(null)
    try {
      const updated = await knowledgeApi.reindex(doc.id)
      setDocs((prev) => prev.map((d) => (d.id === updated.id ? updated : d)))
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  const search = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const q = query.trim()
    if (!q) return
    setSearching(true)
    setSearchError(null)
    try {
      setResult(await knowledgeApi.search(q, 5))
    } catch (err) {
      setResult(null)
      setSearchError(errorMessage(err))
    } finally {
      setSearching(false)
    }
  }

  const readyCount = docs.filter((d) => d.status === 'ready').length

  return (
    <div className="px-7 py-8">
      <PageHeader
        title="Document Vault"
        subtitle="Upload PDF, TXT and DOCX files. The AI Assistant can then answer questions from them."
        action={
          <button type="button" className={primaryBtn} onClick={() => fileInput.current?.click()} disabled={uploading}>
            <Icon name="upload" />
            {uploading ? 'Uploading...' : 'Upload documents'}
          </button>
        }
      />
      <input ref={fileInput} type="file" accept={ACCEPT} multiple className="hidden" onChange={onPick} aria-label="Choose documents to upload" />

      {status && !status.embedding_is_semantic && (
        <p className="mb-4 rounded-lg border border-[#4A3F1A] bg-[#1C1808] px-4 py-3 text-[13px] text-[#E8D08A]">
          Search uses offline keyword matching, which finds the same words, not the same meaning. For true semantic search, set
          EMBEDDING_PROVIDER=openai and OPENAI_API_KEY in backend/.env.
        </p>
      )}
      {status && status.stale_documents > 0 && (
        <p className="mb-4 rounded-lg border border-[#4A3F1A] bg-[#1C1808] px-4 py-3 text-[13px] text-[#E8D08A]">
          {status.stale_documents} document(s) were indexed with a different embedding model and are skipped by search.
          Use "Re-index" on them.
        </p>
      )}

      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`mb-6 flex flex-wrap items-center justify-between gap-3 rounded-[14px] border border-dashed px-5 py-4 text-[13px] ${
          dragging ? 'border-brand bg-[#17163A]' : 'border-line-strong bg-ink-800'
        }`}
      >
        <span className="text-muted">
          Drag files here, or use the button. PDF, TXT, DOCX up to {status?.max_upload_mb ?? 10} MB each.
        </span>
        <span className="text-muted">{readyCount} of {docs.length} ready</span>
      </div>

      <InlineError message={actionError} />
      {notice && !actionError && <p role="status" className="mb-3 text-[13px] text-[#7FE3B8]">{notice}</p>}

      <form onSubmit={search} className="mb-4 flex flex-wrap gap-3" role="search">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search inside your documents"
          placeholder="Search inside your documents..."
          className={`${inputCls} min-w-[220px] flex-1`}
        />
        <button type="submit" className={ghostBtn} disabled={searching || !query.trim()}>
          <Icon name="search" />
          {searching ? 'Searching...' : 'Search'}
        </button>
      </form>
      <InlineError message={searchError} />
      {result && (
        <section className={`${panelCls} mb-6 p-5`} aria-label="Search results">
          <h2 className="mb-3 text-[15px] font-semibold">
            {result.results.length ? `Top ${result.results.length} matches` : 'No matching passages found in your documents.'}
          </h2>
          <ul className="flex flex-col gap-3">
            {result.results.map((r) => (
              <li key={`${r.document_id}-${r.chunk_index}`} className="rounded-lg border border-line-card bg-ink-700 p-3.5">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span className="font-semibold text-brand-link">{r.filename}</span>
                  <span>passage {r.chunk_index + 1} · match {Math.round(r.score * 100)}%</span>
                </div>
                <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-[#D0D0EA]">{r.excerpt}</p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {loading ? (
        <LoadingState label="Loading documents..." />
      ) : error ? (
        <ErrorState message={error} onRetry={() => setReloadKey((k) => k + 1)} />
      ) : docs.length === 0 ? (
        <EmptyState>No documents yet. Upload a PDF, TXT or DOCX to get started.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {docs.map((d) => (
            <li key={d.id} className={`${panelCls} flex flex-wrap items-center gap-4 p-4`}>
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[#3A2F9A] text-white">
                <Icon name="doc" />
              </span>
              <div className="min-w-[180px] flex-1">
                <p className="break-all font-semibold">{d.filename}</p>
                <p className="text-xs text-muted">
                  {d.file_type.toUpperCase()} · {formatBytes(d.size_bytes)} · uploaded {formatDateTime(d.created_at)}
                  {d.status === 'ready' && ` · ${d.chunk_count} passage${d.chunk_count === 1 ? '' : 's'}`}
                </p>
                {d.status === 'failed' && d.error_message && (
                  <p role="alert" className="mt-1 text-[13px] text-[#F2B8C6]">{d.error_message}</p>
                )}
              </div>
              <StatusBadge status={d.status} />
              <div className="flex flex-wrap gap-2">
                <button type="button" className={ghostBtn} onClick={() => view(d)} disabled={d.status === 'processing' || viewLoading}>
                  View
                </button>
                {d.status === 'ready' && (
                  <button type="button" className={ghostBtn} onClick={() => setInsightsFor(d)}>
                    <Icon name="sparkle" />
                    Summary
                  </button>
                )}
                {d.status === 'ready' && status && d.embedding_model !== `${status.embedding_provider}:${status.embedding_model}` && (
                  <button type="button" className={ghostBtn} onClick={() => reindex(d)} disabled={busyId === d.id}>
                    Re-index
                  </button>
                )}
                <button type="button" className={dangerBtn} onClick={() => remove(d)} disabled={busyId === d.id} aria-label={`Delete ${d.filename}`}>
                  <Icon name="trash" />
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {insightsFor && (
        <DocumentInsights
          doc={insightsFor}
          onClose={() => setInsightsFor(null)}
          onSelectDocument={(id) => {
            const next = docs.find((x) => x.id === id)
            if (next) setInsightsFor(next)
          }}
        />
      )}

      {viewing && (
        <div role="dialog" aria-modal="true" aria-label={`Preview of ${viewing.filename}`}
          className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4" onClick={() => setViewing(null)}>
          <div className={`${panelCls} flex max-h-[85vh] w-full max-w-[760px] flex-col`} onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
              <div>
                <h2 className="break-all text-lg font-bold">{viewing.filename}</h2>
                <p className="text-xs text-muted">
                  {viewing.char_count.toLocaleString()} characters · {viewing.chunk_count} passages
                  {viewing.preview_truncated && ' · preview truncated'}
                </p>
              </div>
              <button type="button" className={ghostBtn} onClick={() => setViewing(null)}>Close</button>
            </div>
            <pre className="flex-1 overflow-y-auto whitespace-pre-wrap break-words px-5 py-4 font-sans text-[13px] leading-relaxed text-[#D0D0EA]">
              {viewing.text_preview || 'No extracted text.'}
            </pre>
          </div>
        </div>
      )}
    </div>
  )
}
