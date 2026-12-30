import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../api'
import { insightsApi } from '../endpoints'
import { errorMessage } from '../format'
import type { DocumentSummaryRecord, KnowledgeDocument, RelatedItem } from '../types'
import { ghostBtn, panelCls, primaryBtn } from '../ui'
import { InlineError, LoadingState } from './States'
import RelatedList from './RelatedList'

type Tab = 'short' | 'detailed'

interface Props {
  doc: KnowledgeDocument
  onClose: () => void
  /** Called when a related document is clicked (the Documents page switches to it). */
  onSelectDocument: (documentId: number) => void
}

/** Summary (short / detailed, key points, insights) and related documents for one document. */
export default function DocumentInsights({ doc, onClose, onSelectDocument }: Props) {
  const [summary, setSummary] = useState<DocumentSummaryRecord | null>(null)
  const [loading, setLoading] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('short')
  const [related, setRelated] = useState<RelatedItem[] | null>(null)
  const [relatedError, setRelatedError] = useState<string | null>(null)

  const loadSummary = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setSummary(await insightsApi.getSummary(doc.id))
    } catch (err) {
      // "no_summary" just means none has been generated yet; anything else is a real error.
      if (err instanceof ApiError && err.code === 'no_summary') setSummary(null)
      else setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [doc.id])

  useEffect(() => {
    setSummary(null)
    setRelated(null)
    setRelatedError(null)
    setTab('short')
    void loadSummary()
    let cancelled = false
    insightsApi
      .relatedDocuments(doc.id)
      .then((res) => !cancelled && setRelated(res.items))
      .catch((err) => !cancelled && setRelatedError(errorMessage(err)))
    return () => {
      cancelled = true
    }
  }, [doc.id, loadSummary])

  const generate = async (regenerate: boolean) => {
    setGenerating(true)
    setError(null)
    try {
      setSummary(await insightsApi.generateSummary(doc.id, regenerate))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setGenerating(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Summary of ${doc.filename}`}
      className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4"
      onClick={onClose}
    >
      <div className={`${panelCls} flex max-h-[88vh] w-full max-w-[760px] flex-col`} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 className="break-all text-lg font-bold">{doc.filename}</h2>
            <p className="text-xs text-muted">AI summary and related knowledge</p>
          </div>
          <button type="button" className={ghostBtn} onClick={onClose}>Close</button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          <section aria-label="Summary" className="mb-6">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[15px] font-semibold">Summary</h3>
              {summary && (
                <button type="button" className={ghostBtn} onClick={() => void generate(true)} disabled={generating}>
                  {generating ? 'Regenerating...' : 'Regenerate'}
                </button>
              )}
            </div>
            <InlineError message={error} />
            {loading ? (
              <LoadingState label="Loading summary..." />
            ) : generating && !summary ? (
              <LoadingState label="Summarising your document... this can take a little while." />
            ) : summary ? (
              <div className="flex flex-col gap-4">
                <p className="text-xs text-muted">
                  {summary.method === 'llm'
                    ? `Written by ${summary.model || 'the AI model'}`
                    : 'Extractive summary (key sentences picked from the text). Set LLM_PROVIDER in backend/.env for AI-written summaries.'}
                </p>
                <div role="tablist" aria-label="Summary length" className="flex gap-2">
                  {(['short', 'detailed'] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      role="tab"
                      aria-selected={tab === t}
                      onClick={() => setTab(t)}
                      className={`min-h-[40px] rounded-full border px-4 text-[13px] font-medium ${
                        tab === t ? 'border-brand bg-brand/20 text-white' : 'border-line-strong bg-ink-700 text-[#D0D0EA]'
                      }`}
                    >
                      {t === 'short' ? 'Short' : 'Detailed'}
                    </button>
                  ))}
                </div>
                <p role="tabpanel" className="whitespace-pre-wrap text-[14px] leading-relaxed text-[#E0E0F2]">
                  {tab === 'short' ? summary.short_summary : summary.detailed_summary}
                </p>
                {summary.key_points.length > 0 && (
                  <div>
                    <h4 className="mb-2 text-[13px] font-semibold text-brand-link">Key points</h4>
                    <ul className="list-disc space-y-1 pl-5 text-[13px] text-[#D0D0EA]">
                      {summary.key_points.map((k, i) => <li key={i}>{k}</li>)}
                    </ul>
                  </div>
                )}
                {summary.insights.length > 0 && (
                  <div>
                    <h4 className="mb-2 text-[13px] font-semibold text-brand-link">Insights</h4>
                    <ul className="list-disc space-y-1 pl-5 text-[13px] text-[#D0D0EA]">
                      {summary.insights.map((k, i) => <li key={i}>{k}</li>)}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-lg border border-line-card bg-ink-700 p-5 text-center">
                <p className="mb-3 text-[13px] text-muted">No summary yet for this document.</p>
                <button type="button" className={primaryBtn} onClick={() => void generate(false)} disabled={generating || doc.status !== 'ready'}>
                  {generating ? 'Summarising...' : 'Generate summary'}
                </button>
              </div>
            )}
          </section>

          <section aria-label="Related documents">
            <h3 className="mb-3 text-[15px] font-semibold">Related documents</h3>
            {relatedError ? (
              <InlineError message={relatedError} />
            ) : related === null ? (
              <p className="text-[13px] text-muted">Looking for connections...</p>
            ) : related.length === 0 ? (
              <p className="text-[13px] text-muted">No related documents found yet. Upload more documents to see connections.</p>
            ) : (
              <RelatedList items={related} onSelectDocument={(item) => onSelectDocument(item.id)} />
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
