import { FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useAuth } from '../auth'
import Icon from '../components/Icon'
import RelatedList from '../components/RelatedList'
import { suggestions } from '../data'
import { assistantApi, conversationsApi } from '../endpoints'
import { errorMessage, timeAgo } from '../format'
import type { AiStatus, ConversationSummary, RelatedItem, SourceExcerpt } from '../types'
import { ghostBtn, inputCls, primaryBtn } from '../ui'

interface Message {
  key: string
  role: 'user' | 'assistant'
  text: string
  sources?: SourceExcerpt[]
  related?: RelatedItem[]
  /** Set when a follow-up was rewritten into a standalone search query */
  searchQuery?: string
  /** true for failed requests: shown in red and never sent back to the model as history */
  isError?: boolean
}

const GREETING_KEY = 'greeting'

export default function Assistant() {
  const location = useLocation()
  const { displayName } = useAuth()
  const initialQuery = (location.state as { query?: string } | null)?.query

  const greeting = useCallback(
    (): Message => ({
      key: GREETING_KEY,
      role: 'assistant',
      text: `Hi ${displayName}! Ask me about your projects, files or anything you worked on before.`,
    }),
    [displayName],
  )

  const [messages, setMessages] = useState<Message[]>(() => [greeting()])
  const [input, setInput] = useState('')
  const [typing, setTyping] = useState(false)
  const [useDocuments, setUseDocuments] = useState(true)
  const [status, setStatus] = useState<AiStatus | null>(null)

  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [opening, setOpening] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false) // only matters on small screens

  const nextKey = useRef(1)
  const started = useRef(false)
  const bottomRef = useRef<HTMLDivElement>(null)
  const localKey = () => `local-${nextKey.current++}`

  const refreshConversations = useCallback(async () => {
    try {
      const page = await conversationsApi.list({ limit: 100 })
      setConversations(page.items)
      setListError(null)
    } catch (err) {
      setListError(errorMessage(err))
    } finally {
      setListLoading(false)
    }
  }, [])

  useEffect(() => {
    assistantApi.status().then(setStatus).catch(() => setStatus(null))
    void refreshConversations()
  }, [refreshConversations])

  const newChat = () => {
    if (typing) return
    setActiveId(null)
    setMessages([greeting()])
    setActionError(null)
    setSidebarOpen(false)
  }

  const openConversation = async (id: number) => {
    if (typing || opening || id === activeId) {
      setSidebarOpen(false)
      return
    }
    setOpening(true)
    setActionError(null)
    try {
      const detail = await conversationsApi.get(id)
      setMessages(
        detail.messages.map((m) => ({
          key: `m${m.id}`,
          role: m.role,
          text: m.content,
          sources: m.sources,
        })),
      )
      setActiveId(detail.id)
      setSidebarOpen(false)
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setOpening(false)
    }
  }

  const renameConversation = async (c: ConversationSummary) => {
    const title = window.prompt('Rename conversation', c.title)?.trim()
    if (!title || title === c.title) return
    setActionError(null)
    try {
      await conversationsApi.rename(c.id, title.slice(0, 200))
      await refreshConversations()
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }

  const deleteConversation = async (c: ConversationSummary) => {
    if (!window.confirm(`Delete "${c.title}"? This removes all of its messages and cannot be undone.`)) return
    setActionError(null)
    try {
      await conversationsApi.remove(c.id)
      if (c.id === activeId) {
        setActiveId(null)
        setMessages([greeting()])
      }
      await refreshConversations()
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }

  const send = async (text: string) => {
    const q = text.trim()
    if (!q || typing || opening) return
    // A saved conversation is remembered by the server; only a brand-new chat sends its local turns.
    const history =
      activeId === null
        ? messages.filter((m) => m.key !== GREETING_KEY && !m.isError).map((m) => ({ role: m.role, content: m.text }))
        : []
    setMessages((m) => [...m, { key: localKey(), role: 'user', text: q }])
    setTyping(true)
    try {
      const reply = await assistantApi.chat(q, history, useDocuments, activeId)
      if (reply.conversation_id) setActiveId(reply.conversation_id)
      setMessages((m) => [
        ...m,
        {
          key: reply.message_id ? `m${reply.message_id}` : localKey(),
          role: 'assistant',
          text: reply.answer,
          sources: reply.sources,
          related: reply.related,
          searchQuery: reply.search_query && reply.search_query.trim() !== q ? reply.search_query : undefined,
        },
      ])
      void refreshConversations()
    } catch (err) {
      setMessages((m) => [...m, { key: localKey(), role: 'assistant', text: errorMessage(err), isError: true }])
    } finally {
      setTyping(false)
    }
  }

  useEffect(() => {
    if (initialQuery && !started.current) {
      started.current = true
      void send(initialQuery)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [messages, typing])

  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    void send(input)
    setInput('')
  }

  return (
    <div className="flex min-h-[560px] flex-1 lg:min-h-0">
      {/* ---------- Conversation history ---------- */}
      <aside
        aria-label="Conversations"
        className={`${sidebarOpen ? 'flex' : 'hidden'} w-full shrink-0 flex-col border-r border-line bg-ink-850 lg:flex lg:w-[270px]`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-4">
          <h2 className="text-[15px] font-semibold">Conversations</h2>
          <button type="button" className={`${primaryBtn} !min-h-[40px] px-3`} onClick={newChat} disabled={typing}>
            <Icon name="plus" />
            New chat
          </button>
        </div>
        {actionError && (
          <p role="alert" className="border-b border-line px-4 py-2 text-[13px] text-[#F2B8C6]">{actionError}</p>
        )}
        <div className="flex-1 overflow-y-auto p-2">
          {listLoading ? (
            <p role="status" className="p-3 text-[13px] text-muted">Loading conversations...</p>
          ) : listError ? (
            <div role="alert" className="p-3 text-[13px] text-[#F2B8C6]">
              <p className="mb-2">{listError}</p>
              <button type="button" className={ghostBtn} onClick={() => void refreshConversations()}>Try again</button>
            </div>
          ) : conversations.length === 0 ? (
            <p className="p-3 text-[13px] text-muted">No saved conversations yet. Ask something to start one.</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {conversations.map((c) => (
                <li
                  key={c.id}
                  className={`rounded-lg border ${c.id === activeId ? 'border-brand bg-[#17163A]' : 'border-transparent hover:border-line-strong'}`}
                >
                  <button
                    type="button"
                    onClick={() => void openConversation(c.id)}
                    aria-current={c.id === activeId ? 'true' : undefined}
                    className="block min-h-[44px] w-full px-3 pb-1 pt-2 text-left"
                  >
                    <span className="block truncate text-[13px] font-medium text-[#E8E8F5]">{c.title}</span>
                    <span className="block text-xs text-muted">
                      {c.message_count} message{c.message_count === 1 ? '' : 's'} · {timeAgo(c.updated_at)}
                    </span>
                  </button>
                  <div className="flex gap-1 px-2 pb-2">
                    <button
                      type="button"
                      onClick={() => void renameConversation(c)}
                      aria-label={`Rename ${c.title}`}
                      className="min-h-[32px] rounded-md px-2 text-xs text-brand-link hover:bg-ink-700"
                    >
                      Rename
                    </button>
                    <button
                      type="button"
                      onClick={() => void deleteConversation(c)}
                      aria-label={`Delete ${c.title}`}
                      className="min-h-[32px] rounded-md px-2 text-xs text-[#F2B8C6] hover:bg-[#1A0F1C]"
                    >
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      {/* ---------- Chat ---------- */}
      <div className={`${sidebarOpen ? 'hidden lg:flex' : 'flex'} min-w-0 flex-1 flex-col`}>
        <div className="border-b border-line px-4 py-4 sm:px-7">
          <div className="flex items-center justify-between gap-3">
            <h1 className="text-xl font-bold">AI Assistant</h1>
            <button type="button" className={`${ghostBtn} lg:hidden`} onClick={() => setSidebarOpen(true)}>
              Conversations ({conversations.length})
            </button>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-[13px] text-dim">
              {status === null
                ? 'Checking AI status...'
                : status.llm_configured
                  ? `Connected to ${status.llm_provider} (${status.llm_model}) · ${status.ready_documents} document${status.ready_documents === 1 ? '' : 's'} ready`
                  : 'No AI model configured. Set LLM_PROVIDER in backend/.env. Document questions will show matching excerpts only.'}
            </p>
            <label className="flex min-h-[44px] cursor-pointer items-center gap-2 text-[13px] text-[#D0D0EA]">
              <input type="checkbox" checked={useDocuments} onChange={(e) => setUseDocuments(e.target.checked)} className="h-4 w-4 accent-[#7E5BFF]" />
              Answer from my documents
            </label>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-7" aria-live="polite" aria-busy={opening}>
          {opening ? (
            <p role="status" className="text-center text-[13px] text-muted">Opening conversation...</p>
          ) : (
            <div className="mx-auto flex max-w-[760px] flex-col gap-4">
              {messages.map((m) => (
                <div
                  key={m.key}
                  className={`max-w-[92%] whitespace-pre-wrap rounded-2xl px-4 py-3 leading-relaxed sm:max-w-[85%] ${
                    m.role === 'user'
                      ? 'self-end rounded-br-md bg-brand text-white'
                      : m.isError
                        ? 'self-start rounded-bl-md border border-[#5A2A3A] bg-[#1A0F1C] text-[#F2B8C6]'
                        : 'self-start rounded-bl-md border border-line-card bg-ink-800'
                  }`}
                  role={m.isError ? 'alert' : undefined}
                >
                  {m.text}
                  {m.searchQuery && (
                    <p className="mt-2 text-xs text-muted">Searched your documents for: “{m.searchQuery}”</p>
                  )}
                  {m.sources && m.sources.length > 0 && (
                    <details className="mt-3 border-t border-line-card pt-2 text-[13px]">
                      <summary className="cursor-pointer text-brand-link">
                        Sources ({m.sources.length}): {[...new Set(m.sources.map((x) => x.filename))].join(', ')}
                      </summary>
                      <ul className="mt-2 flex flex-col gap-2">
                        {m.sources.map((x) => (
                          <li key={`${x.document_id}-${x.chunk_index}`} className="rounded-lg border border-line-card bg-ink-700 p-2.5">
                            <p className="mb-1 text-xs font-semibold text-brand-link">{x.filename} · passage {x.chunk_index + 1}</p>
                            <p className="text-[#C8C8E4]">{x.excerpt}</p>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                  {m.related && m.related.length > 0 && (
                    <div className="mt-3 border-t border-line-card pt-2">
                      <p className="mb-2 text-xs text-muted">You might also want to look at</p>
                      <RelatedList items={m.related} variant="chips" />
                    </div>
                  )}
                </div>
              ))}
              {typing && (
                <div className="flex w-fit gap-1.5 self-start rounded-2xl rounded-bl-md border border-line-card bg-ink-800 px-4 py-4" role="status" aria-label="Assistant is typing">
                  {[0, 150, 300].map((d) => (
                    <span key={d} className="h-2 w-2 animate-pulse rounded-full bg-brand-link" style={{ animationDelay: `${d}ms` }} />
                  ))}
                </div>
              )}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        <div className="border-t border-line px-4 py-4 sm:px-7">
          <div className="mx-auto max-w-[760px]">
            {activeId === null && messages.length <= 1 && (
              <div className="mb-3 flex flex-wrap gap-2">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => void send(s)}
                    disabled={typing || opening}
                    className="min-h-[44px] rounded-full border border-line-strong bg-ink-700 px-4 text-[13px] font-medium text-[#D0D0EA] hover:border-brand disabled:opacity-50"
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}
            <form onSubmit={onSubmit} className="flex gap-3">
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                aria-label="Message"
                placeholder="Ask Rewind anything..."
                maxLength={2000}
                className={`${inputCls} min-w-0 flex-1`}
              />
              <button
                type="submit"
                aria-label="Send message"
                disabled={typing || opening || !input.trim()}
                className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-[#7E5BFF] text-white hover:bg-brand-hover disabled:opacity-50"
              >
                <Icon name="send" />
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  )
}
