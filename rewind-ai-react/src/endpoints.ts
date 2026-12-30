/** One typed function per backend endpoint. Pages call these, never fetch() directly. */
import { apiRequest } from './api'
import type {
  AgentDashboard, AgentPlanPreview, AgentReportRecord, AgentTaskRecord, AgentTaskSummary, ContextItem,
  DuplicateGroups, RelatedMemory,
  AiStatus, AuthUser, CategoryList, ChatReply, DeleteResult, KnowledgeDocument, KnowledgeDocumentDetail,
  KnowledgeSearchResult, MemoryInput, MemoryRecord, Page,
  ProjectInput, ProjectRecord, ProjectStatus, TokenResponse,
  ConversationDetail, ConversationSummary, DocumentSummaryRecord, RecommendationResult,
} from './types'

function qs(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const authApi = {
  register: (email: string, password: string) =>
    apiRequest<AuthUser>('/api/auth/register', { method: 'POST', body: { email, password }, auth: false }),
  login: (email: string, password: string) =>
    apiRequest<TokenResponse>('/api/auth/login', { method: 'POST', body: { email, password }, auth: false }),
  me: () => apiRequest<AuthUser>('/api/auth/me'),
}

export interface MemoryQuery {
  q?: string
  category?: string
  limit?: number
  offset?: number
}

export const memoriesApi = {
  /** Uses /search when there is search text, otherwise the plain list. */
  list: ({ q, category, limit = 20, offset = 0 }: MemoryQuery = {}) => {
    const text = q?.trim()
    return apiRequest<Page<MemoryRecord>>(
      `/api/memories${text ? '/search' : ''}${qs({ q: text, category, limit, offset })}`,
    )
  },
  categories: () => apiRequest<CategoryList>('/api/memories/categories'),
  get: (id: number) => apiRequest<MemoryRecord>(`/api/memories/${id}`),
  create: (body: MemoryInput) => apiRequest<MemoryRecord>('/api/memories', { method: 'POST', body }),
  update: (id: number, body: MemoryInput) =>
    apiRequest<MemoryRecord>(`/api/memories/${id}`, { method: 'PUT', body }),
  remove: (id: number) => apiRequest<DeleteResult>(`/api/memories/${id}`, { method: 'DELETE' }),
}

export interface ProjectQuery {
  q?: string
  status?: ProjectStatus
  limit?: number
  offset?: number
}

export const projectsApi = {
  list: ({ q, status, limit = 20, offset = 0 }: ProjectQuery = {}) =>
    apiRequest<Page<ProjectRecord>>(`/api/projects${qs({ q: q?.trim(), status, limit, offset })}`),
  get: (id: number) => apiRequest<ProjectRecord>(`/api/projects/${id}`),
  create: (body: ProjectInput) => apiRequest<ProjectRecord>('/api/projects', { method: 'POST', body }),
  update: (id: number, body: ProjectInput) =>
    apiRequest<ProjectRecord>(`/api/projects/${id}`, { method: 'PUT', body }),
  remove: (id: number) => apiRequest<DeleteResult>(`/api/projects/${id}`, { method: 'DELETE' }),
}

export const agentApi = {
  dashboard: () => apiRequest<AgentDashboard>('/api/agent/dashboard'),
  preview: (instruction: string, projectId?: number) =>
    apiRequest<AgentPlanPreview>('/api/agent/plan-preview', {
      method: 'POST', body: { instruction, project_id: projectId ?? null },
    }),
  create: (instruction: string, projectId?: number, autoStart = false) =>
    apiRequest<AgentTaskRecord>('/api/agent/tasks', {
      method: 'POST', body: { instruction, project_id: projectId ?? null, auto_start: autoStart },
    }),
  list: ({ status, limit = 20, offset = 0 }: { status?: string; limit?: number; offset?: number } = {}) =>
    apiRequest<Page<AgentTaskSummary>>(`/api/agent/tasks${qs({ status, limit, offset })}`),
  get: (id: number) => apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}`),
  start: (id: number) => apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/start`, { method: 'POST' }),
  cancel: (id: number) => apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/cancel`, { method: 'POST' }),
  retry: (id: number) => apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/retry`, { method: 'POST' }),
  remove: (id: number) => apiRequest<DeleteResult>(`/api/agent/tasks/${id}`, { method: 'DELETE' }),
  approve: (id: number, stepId: number) =>
    apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/steps/${stepId}/approve`, { method: 'POST' }),
  reject: (id: number, stepId: number) =>
    apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/steps/${stepId}/reject`, { method: 'POST' }),
  completeStep: (id: number, stepId: number) =>
    apiRequest<AgentTaskRecord>(`/api/agent/tasks/${id}/steps/${stepId}/complete`, { method: 'POST' }),
  report: (id: number) => apiRequest<AgentReportRecord>(`/api/agent/tasks/${id}/report`),
  saveReport: (id: number) =>
    apiRequest<AgentReportRecord>(`/api/agent/tasks/${id}/report/save`, { method: 'POST' }),
  searchMemory: (q: string, projectId?: number) =>
    apiRequest<{ query: string; items: ContextItem[] }>(`/api/agent/memory/search${qs({ q, project_id: projectId })}`),
  duplicates: () => apiRequest<DuplicateGroups>('/api/agent/memory/duplicates'),
  related: (memoryId: number) =>
    apiRequest<{ memory_id: number; items: RelatedMemory[] }>(`/api/agent/memory/${memoryId}/related`),
}

export const knowledgeApi = {
  list: ({ limit = 50, offset = 0 }: { limit?: number; offset?: number } = {}) =>
    apiRequest<Page<KnowledgeDocument>>(`/api/knowledge/documents${qs({ limit, offset })}`),
  get: (id: number) => apiRequest<KnowledgeDocumentDetail>(`/api/knowledge/documents/${id}`),
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return apiRequest<KnowledgeDocument>('/api/knowledge/documents', { method: 'POST', form })
  },
  remove: (id: number) => apiRequest<DeleteResult>(`/api/knowledge/documents/${id}`, { method: 'DELETE' }),
  reindex: (id: number) =>
    apiRequest<KnowledgeDocument>(`/api/knowledge/documents/${id}/reindex`, { method: 'POST' }),
  search: (query: string, topK?: number) =>
    apiRequest<KnowledgeSearchResult>('/api/knowledge/search', {
      // "hybrid" = vector + keyword ranking, weak matches removed, results spread over several documents
      method: 'POST', body: { query, top_k: topK ?? null, mode: 'hybrid' },
    }),
}

export const assistantApi = {
  status: () => apiRequest<AiStatus>('/api/assistant/status'),
  chat: (
    message: string,
    history: { role: 'user' | 'assistant'; content: string }[],
    useDocuments: boolean,
    conversationId?: number | null,
  ) =>
    apiRequest<ChatReply>('/api/assistant/chat', {
      method: 'POST',
      body: { message, history, use_documents: useDocuments, conversation_id: conversationId ?? null },
    }),
}

/* ---------- Phase 6 ---------- */
export const conversationsApi = {
  list: ({ limit = 50, offset = 0 }: { limit?: number; offset?: number } = {}) =>
    apiRequest<Page<ConversationSummary>>(`/api/conversations${qs({ limit, offset })}`),
  get: (id: number) => apiRequest<ConversationDetail>(`/api/conversations/${id}`),
  rename: (id: number, title: string) =>
    apiRequest<ConversationSummary>(`/api/conversations/${id}`, { method: 'PATCH', body: { title } }),
  remove: (id: number) => apiRequest<DeleteResult>(`/api/conversations/${id}`, { method: 'DELETE' }),
}

export const insightsApi = {
  /** Rejects with ApiError code "no_summary" (404) when no summary has been generated yet. */
  getSummary: (documentId: number) =>
    apiRequest<DocumentSummaryRecord>(`/api/knowledge/documents/${documentId}/summary`),
  generateSummary: (documentId: number, regenerate = false) =>
    apiRequest<DocumentSummaryRecord>(`/api/knowledge/documents/${documentId}/summary`, {
      method: 'POST', body: { regenerate },
    }),
  relatedDocuments: (documentId: number) =>
    apiRequest<RecommendationResult>(`/api/knowledge/documents/${documentId}/related`),
  recommend: (query: string) => apiRequest<RecommendationResult>(`/api/recommendations${qs({ q: query })}`),
}
