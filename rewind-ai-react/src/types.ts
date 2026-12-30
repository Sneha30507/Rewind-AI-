export type IconName =
  | 'home' | 'folder' | 'sparkle' | 'database' | 'clock' | 'settings'
  | 'search' | 'arrow' | 'code' | 'doc' | 'cloud' | 'plus' | 'trash'
  | 'upload' | 'link' | 'image' | 'send' | 'check' | 'user' | 'bell' | 'shield' | 'bolt'

export interface NavItem {
  label: string
  icon: IconName
  path: string
}

export interface QuickAction {
  title: string
  description: string
  icon: IconName
  to: string
  /** optional question sent to the AI Assistant page */
  query?: string
  cardClass: string
  iconClass: string
}

export interface Project {
  id: number
  name: string
  initial: string
  colorClass: string
  tags: string[]
  edited: string
  description: string
  progress: number
}

export interface Activity {
  title: string
  time: string
  icon: IconName
}

export type ActivityKind = 'project' | 'ai' | 'vault' | 'search'
export type ActivityGroup = 'Today' | 'Yesterday' | 'Earlier'

export interface ActivityEntry {
  id: number
  title: string
  detail: string
  time: string
  icon: IconName
  kind: ActivityKind
  group: ActivityGroup
}

export type VaultType = 'doc' | 'code' | 'link' | 'image'

export interface VaultFile {
  id: number
  name: string
  type: VaultType
  size: string
  added: string
}

export interface Stat {
  value: number
  label: string
}

export interface ConnectedApp {
  name: string
  description: string
  connected: boolean
}

/* ---------- Backend (FastAPI) records ---------- */

export interface AuthUser {
  id: number
  email: string
  created_at: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface DeleteResult {
  deleted: boolean
  id: number
}

export interface MemoryInput {
  title: string
  content: string
  category: string
  tags: string[]
}

export interface MemoryRecord extends MemoryInput {
  id: number
  created_at: string
  updated_at: string
}

export interface CategoryCount {
  category: string
  count: number
}

export interface CategoryList {
  items: CategoryCount[]
  total: number
}

export type ProjectStatus = 'planning' | 'active' | 'on_hold' | 'completed'

export interface ProjectInput {
  title: string
  description: string
  status: ProjectStatus
  progress: number
  tags: string[]
}

export interface ProjectRecord extends ProjectInput {
  id: number
  created_at: string
  updated_at: string
}

/* ---------- Phase 4: autonomous agent ---------- */

export type TaskStatus =
  | 'planned' | 'running' | 'awaiting_approval' | 'awaiting_user' | 'completed' | 'failed' | 'cancelled'
export type StepStatus =
  | 'pending' | 'running' | 'awaiting_approval' | 'completed' | 'failed' | 'skipped' | 'rejected' | 'cancelled'
export type Priority = 'low' | 'medium' | 'high'

export interface AgentErrorInfo {
  kind?: string
  message: string
  cause?: string
  suggestion?: string
  recoverable?: boolean
}

export interface AgentFinding {
  severity: string
  area: string
  title: string
  detail: string
  suggestion: string
}

export interface AgentStepRecord {
  id: number
  position: number
  title: string
  description: string
  tool: string
  depends_on: number[]
  priority: Priority
  estimated_minutes: number
  status: StepStatus
  requires_approval: boolean
  approved: boolean | null
  attempts: number
  max_attempts: number
  result: { summary?: string; [key: string]: unknown } | null
  error: AgentErrorInfo | null
  started_at: string | null
  finished_at: string | null
}

export interface AgentTaskSummary {
  id: number
  title: string
  instruction: string
  intent: string
  status: TaskStatus
  priority: Priority
  estimated_minutes: number
  project_id: number | null
  progress: number
  steps_total: number
  steps_done: number
  steps_failed: number
  error: AgentErrorInfo | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  updated_at: string
}

export interface ContextItem {
  source: 'memory' | 'project_memory' | 'project' | 'task'
  id: number
  title: string
  snippet: string
  category: string
  score: number
  matched_terms: string[]
}

export interface AgentLogRecord {
  id: number
  level: 'info' | 'warning' | 'error'
  step_position: number | null
  message: string
  created_at: string
}

export interface AgentTaskRecord extends AgentTaskSummary {
  context: { items: ContextItem[] }
  steps: AgentStepRecord[]
  logs: AgentLogRecord[]
  has_report: boolean
}

export interface AgentPlanPreview {
  title: string
  intent: string
  priority: Priority
  estimated_minutes: number
  estimate_note: string
  steps: {
    position: number; title: string; description: string; tool: string; depends_on: number[]
    priority: Priority; estimated_minutes: number; requires_approval: boolean
  }[]
}

export interface AgentDashboard {
  counts: Record<'total' | TaskStatus, number>
  active_task: AgentTaskSummary | null
  recent_tasks: AgentTaskSummary[]
  recent_failures: { task_id: number; task_title: string; step: string; message: string; suggestion?: string | null }[]
  memory: { total: number; duplicate_groups: number }
}

export interface AgentReportRecord {
  id: number
  task_id: number
  markdown: string
  saved_memory_id: number | null
  created_at: string
  updated_at: string
  content: {
    task: { id: number; title: string; instruction: string; duration_seconds: number | null }
    summary: string
    final_status: string
    execution_plan: { position: number; title: string; priority: Priority; estimated_minutes: number; depends_on: number[] }[]
    actions_performed: { position: number; title: string; status: string; attempts: number; summary: string }[]
    results: { position: number; title: string; summary: string }[]
    errors: ({ position: number; title: string } & AgentErrorInfo)[]
    improvements: { priority: string; title: string; action: string }[]
  }
}

export interface DuplicateGroups {
  groups: { keep: { id: number; title: string }; duplicates: { id: number; title: string; created_at: string }[] }[]
  total_duplicates: number
}

export interface RelatedMemory {
  id: number; title: string; category: string; similarity: number; shared_tags: string[]; strength: number
}

/* ---------- Phase 5: Document Vault + RAG ---------- */
export type DocumentStatus = 'processing' | 'ready' | 'failed'

export interface KnowledgeDocument {
  id: number
  filename: string
  file_type: 'pdf' | 'txt' | 'docx'
  size_bytes: number
  status: DocumentStatus
  error_message: string | null
  char_count: number
  chunk_count: number
  embedding_model: string | null
  created_at: string
  processed_at: string | null
}

export interface KnowledgeDocumentDetail extends KnowledgeDocument {
  text_preview: string
  preview_truncated: boolean
}

export interface SourceExcerpt {
  document_id: number
  filename: string
  chunk_index: number
  excerpt: string
  score: number
}

export interface KnowledgeSearchResult {
  query: string
  results: SourceExcerpt[]
  embedding_model: string
  is_semantic: boolean
  stale_documents: number
}

export type ChatMode =
  | 'llm_rag' | 'llm' | 'extractive' | 'not_configured' | 'no_documents' | 'no_context' | 'not_in_documents'

export interface ChatReply {
  answer: string
  mode: ChatMode
  sources: SourceExcerpt[]
  /* Phase 6 */
  conversation_id?: number | null
  message_id?: number | null
  /** What was actually searched (differs from the question for follow-ups like "and what about refunds?") */
  search_query?: string | null
  related?: RelatedItem[]
}

export interface AiStatus {
  llm_provider: string
  llm_model: string
  llm_configured: boolean
  embedding_provider: string
  embedding_model: string
  embedding_is_semantic: boolean
  max_upload_mb: number
  ready_documents: number
  stale_documents: number
}

/* ---------- Phase 6: conversations, summaries, recommendations ---------- */
export type RelatedKind = 'document' | 'memory' | 'project'

export interface RelatedItem {
  kind: RelatedKind
  id: number
  title: string
  reason: string
  score: number | null
}

export interface ConversationSummary {
  id: number
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

export interface StoredMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  mode: string | null
  sources: SourceExcerpt[]
  created_at: string
}

export interface ConversationDetail extends ConversationSummary {
  messages: StoredMessage[]
}

export interface DocumentSummaryRecord {
  document_id: number
  short_summary: string
  detailed_summary: string
  key_points: string[]
  insights: string[]
  method: 'llm' | 'extractive'
  model: string
  created_at: string
}

export interface RecommendationResult {
  query: string | null
  document_id: number | null
  items: RelatedItem[]
}
