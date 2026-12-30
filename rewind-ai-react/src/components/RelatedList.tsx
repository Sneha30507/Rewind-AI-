import { Link } from 'react-router-dom'
import type { RelatedItem } from '../types'

const kindLabel: Record<RelatedItem['kind'], string> = { document: 'Document', memory: 'Memory', project: 'Project' }

/** Where a suggestion opens. Documents have no detail page, so they open the Documents page. */
export function relatedPath(item: RelatedItem): string {
  if (item.kind === 'memory') return `/vault/${item.id}`
  if (item.kind === 'project') return `/projects/${item.id}`
  return '/documents'
}

interface Props {
  items: RelatedItem[]
  /** Compact chips (under chat answers) or full rows (document panel). */
  variant?: 'chips' | 'rows'
  onSelectDocument?: (item: RelatedItem) => void
}

export default function RelatedList({ items, variant = 'rows', onSelectDocument }: Props) {
  if (items.length === 0) return null

  const open = (item: RelatedItem) => {
    if (item.kind === 'document' && onSelectDocument) onSelectDocument(item)
  }

  if (variant === 'chips') {
    return (
      <ul className="flex flex-wrap gap-2" aria-label="Related knowledge">
        {items.map((item) => (
          <li key={`${item.kind}-${item.id}`}>
            <Link
              to={relatedPath(item)}
              title={item.reason}
              className="inline-flex min-h-[36px] max-w-full items-center gap-1.5 rounded-full border border-line-strong bg-ink-700 px-3 text-xs text-[#D0D0EA] hover:border-brand"
            >
              <span className="font-semibold text-brand-link">{kindLabel[item.kind]}</span>
              <span className="truncate">{item.title}</span>
            </Link>
          </li>
        ))}
      </ul>
    )
  }

  return (
    <ul className="flex flex-col gap-2">
      {items.map((item) => (
        <li key={`${item.kind}-${item.id}`} className="rounded-lg border border-line-card bg-ink-700 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            {item.kind === 'document' && onSelectDocument ? (
              <button type="button" onClick={() => open(item)} className="break-all text-left text-sm font-semibold text-brand-link hover:underline">
                {item.title}
              </button>
            ) : (
              <Link to={relatedPath(item)} className="break-all text-sm font-semibold text-brand-link hover:underline">
                {item.title}
              </Link>
            )}
            <span className="text-xs text-muted">
              {kindLabel[item.kind]}
              {item.score !== null && ` · ${Math.round(item.score * 100)}% similar`}
            </span>
          </div>
          <p className="mt-1 text-[13px] text-[#C8C8E4]">{item.reason}</p>
        </li>
      ))}
    </ul>
  )
}
