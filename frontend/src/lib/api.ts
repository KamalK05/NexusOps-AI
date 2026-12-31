const API_BASE = import.meta.env.VITE_API_URL || ''
const TOKEN_KEY = 'nexusops_access_token'

let onUnauthorizedHandler: (() => void) | null = null

export function setOnUnauthorized(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler
}

export function getAccessToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setAccessToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearAccessToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

export function authHeaders(extra: HeadersInit = {}): HeadersInit {
  const token = getAccessToken()
  return token ? { ...extra, Authorization: `Bearer ${token}` } : { ...extra }
}

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: authHeaders(init.headers),
  })
  if (res.status === 401) {
    clearAccessToken()
    onUnauthorizedHandler?.()
  }
  return res
}

export interface HealthResponse {
  status: string
  jira_enabled?: boolean
  jira_configured?: boolean
  embedded_batch_worker?: boolean
  mail_enabled?: boolean
  mail_mcp_reachable?: boolean
  smtp_configured?: boolean
}

export interface AuthUser {
  employee_id: string
  full_name: string
  email?: string | null
  department?: string | null
  role_title?: string | null
  location?: string | null
  gender: 'male' | 'female' | 'other' | string
  is_support_agent?: number
  is_admin?: number
}

export interface LoginResponse {
  access_token: string
  token_type: string
  user: AuthUser
}

export interface TokenSummary {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface EvidenceArticle {
  title?: string
  filename?: string
  local_path?: string
  section?: string
  snippet?: string
  score?: number
}

export interface ToolEvent {
  tool_name?: string
  status?: string
  payload?: Record<string, unknown>
  [key: string]: unknown
}

export interface FlowStep {
  node?: string
  step?: string
  status?: string
  message?: string
  detail?: string
  [key: string]: unknown
}

export interface ChatResponse {
  thread_id: string
  reply: string
  employee_id?: string | null
  last_intent?: string | null
  last_created_ticket?: Record<string, unknown> | null
  tools_used: string[]
  token_usage: TokenSummary
  token_info: TokenSummary
  evidence: EvidenceArticle[]
  new_tool_events: ToolEvent[]
  flow_steps: FlowStep[]
}

export interface Employee {
  employee_id: string
  full_name: string
  department?: string
  email?: string
  role?: string
  gender?: string
  working_today?: boolean
  active_ticket_count?: number
}

export interface Ticket {
  ticket_id: string
  employee_id: string
  support_team: string
  category?: string
  priority: string
  status: string
  subject: string
  assigned_to?: string | null
  jira_issue_key?: string | null
  jira_url?: string | null
}

export interface KbDocResponse {
  found: boolean
  filename?: string
  relative_path?: string
  content?: string
  error?: string
}

export function normalizeKbPath(rawPath: string): { file: string; anchor?: string } {
  const [beforeHash, anchor] = rawPath.split('#')
  const cleaned = beforeHash.replace(/\\/g, '/').trim()
  const marker = '/data/kb_docs/'
  if (cleaned.includes(marker)) {
    return { file: cleaned.split(marker).pop() || cleaned, anchor }
  }
  const parts = cleaned.split('/').filter(Boolean)
  return { file: parts[parts.length - 1] || cleaned, anchor }
}

export async function checkHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/api/v1/health`)
  if (!res.ok) throw new Error('API health check failed')
  return res.json()
}

export async function login(employee_id: string, password: string): Promise<LoginResponse> {
  const res = await fetch(`${API_BASE}/api/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ employee_id: employee_id.trim(), password }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Invalid Employee ID or password.')
  }
  const data: LoginResponse = await res.json()
  setAccessToken(data.access_token)
  return data
}

export async function fetchCurrentUser(): Promise<AuthUser | null> {
  if (!getAccessToken()) return null
  const res = await fetch(`${API_BASE}/api/v1/auth/me`, {
    headers: authHeaders(),
  })
  if (res.status === 401 || !res.ok) {
    clearAccessToken()
    return null
  }
  return res.json()
}

export async function fetchEmployees(): Promise<Employee[]> {
  const res = await apiFetch('/api/v1/employees')
  if (!res.ok) throw new Error('Failed to load employees')
  return res.json()
}

export async function fetchTickets(): Promise<Ticket[]> {
  const res = await apiFetch('/api/v1/tickets')
  if (!res.ok) throw new Error('Failed to load tickets')
  return res.json()
}

export async function sendChatMessage(
  threadId: string,
  message: string,
  employeeId?: string,
): Promise<ChatResponse> {
  const res = await apiFetch('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      thread_id: threadId,
      message,
      employee_id: employeeId || undefined,
    }),
  })
  if (!res.ok) throw new Error(`Chat error (${res.status})`)
  return res.json()
}

export async function fetchKbDoc(docPath: string): Promise<KbDocResponse> {
  const { file } = normalizeKbPath(docPath)
  const encoded = file.split('/').map(encodeURIComponent).join('/')
  const res = await fetch(`${API_BASE}/api/v1/kb/docs/${encoded}`)
  if (!res.ok) throw new Error(`Failed to load KB doc (${res.status})`)
  return res.json()
}

export async function fetchDailyLogs(employeeId?: string): Promise<string> {
  const qs = employeeId ? `?employee_id=${encodeURIComponent(employeeId)}` : ''
  const res = await apiFetch(`/api/v1/logs${qs}`)
  if (!res.ok) throw new Error(`Failed to load logs (${res.status})`)
  return res.text()
}

export function getDocumentDownloadUrl(jobId: string): string {
  return `${API_BASE}/api/v1/documents/${encodeURIComponent(jobId)}/download`
}

export async function downloadDocument(jobId: string, filename = 'polished_document'): Promise<void> {
  const res = await apiFetch(`/api/v1/documents/${encodeURIComponent(jobId)}/download`)
  if (!res.ok) throw new Error(`Download failed (${res.status})`)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export async function streamNdjson(
  path: string,
  body: BodyInit,
  onEvent: (event: Record<string, unknown>) => void,
  headers?: HeadersInit,
): Promise<void> {
  const res = await apiFetch(path, {
    method: 'POST',
    headers,
    body,
  })
  if (!res.ok || !res.body) {
    throw new Error(`Stream request failed (${res.status})`)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed) continue
      onEvent(JSON.parse(trimmed))
    }
  }
  if (buffer.trim()) {
    onEvent(JSON.parse(buffer.trim()))
  }
}

export interface ApprovalItem {
  approval_id: string
  requester_id: string
  requester_name?: string
  approver_id: string
  approver_name?: string
  request_type: string
  title: string
  justification: string
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | string
  decision_comment?: string | null
  created_at: string
  decided_at?: string | null
}

export async function fetchApprovals(
  scope: 'all' | 'pending_for_me' | 'my_requests' = 'all',
): Promise<ApprovalItem[]> {
  const res = await apiFetch(`/api/v1/approvals?scope=${encodeURIComponent(scope)}`)
  if (!res.ok) throw new Error('Failed to load approvals')
  return res.json()
}

export async function decideApproval(
  approvalId: string,
  decision: 'APPROVED' | 'REJECTED',
  comment = '',
): Promise<{ approval: ApprovalItem; created_ticket?: Ticket | null }> {
  const res = await apiFetch(`/api/v1/approvals/${encodeURIComponent(approvalId)}/decide`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, comment }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to submit decision (${res.status})`)
  }
  return res.json()
}

export interface OpsAnalyticsSummary {
  tickets: {
    total: number
    by_status: Record<string, number>
    by_team: Record<string, number>
    by_priority: Record<string, number>
  }
  sla: {
    compliance_pct: number
    warned: number
    breached: number
  }
  approvals: {
    total: number
    by_status: Record<string, number>
  }
  documents: {
    total_jobs: number
    completed_jobs: number
    avg_judge_score: number
    grounding_rate_pct: number
  }
}

export async function fetchAnalyticsSummary(): Promise<OpsAnalyticsSummary> {
  const res = await apiFetch('/api/v1/analytics/summary')
  if (!res.ok) throw new Error('Failed to load analytics summary')
  return res.json()
}

export async function submitChatFeedback(payload: {
  thread_id: string
  message_index?: number
  user_query: string
  assistant_response: string
  last_intent?: string
  rating: 1 | -1
  comment?: string
}): Promise<{ feedback_id: number; created_at: string; rating: number }> {
  const res = await fetch(`${API_BASE}/api/v1/chat/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
  })
  if (!res.ok) throw new Error(`Feedback failed: ${res.status}`)
  return res.json()
}

export interface ChatStreamEvent {
  event: 'start' | 'node' | 'completed' | 'error'
  node?: string
  label?: string
  detail?: string
  response?: ChatResponse
  error?: string
}

export async function streamChatMessage(
  threadId: string,
  message: string,
  onEvent: (ev: ChatStreamEvent) => void,
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/v1/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ thread_id: threadId, message }),
  })
  if (!res.ok || !res.body) {
    throw new Error(`Stream failed (${res.status})`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let finalResponse: ChatResponse | null = null

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''

    for (const raw of lines) {
      const line = raw.trim()
      if (!line) continue
      const ev = JSON.parse(line) as ChatStreamEvent | null
      if (!ev || typeof ev !== 'object' || !ev.event) continue
      onEvent(ev)
      if (ev.event === 'error') {
        throw new Error(ev.error || 'Streaming error')
      }
      if (ev.event === 'completed' && ev.response) {
        finalResponse = ev.response
      }
    }
  }

  if (buffer.trim()) {
    const ev = JSON.parse(buffer.trim()) as ChatStreamEvent | null
    if (ev && typeof ev === 'object' && ev.event) {
      onEvent(ev)
      if (ev.event === 'error') {
        throw new Error(ev.error || 'Streaming error')
      }
      if (ev.event === 'completed' && ev.response) {
        finalResponse = ev.response
      }
    }
  }

  if (!finalResponse) {
    throw new Error('Stream ended without a final response')
  }
  return finalResponse
}

export interface FeedbackItem {
  feedback_id: number
  thread_id: string
  message_index: number | null
  employee_id: string
  user_query: string
  assistant_response: string
  last_intent: string | null
  rating: 1 | -1
  comment: string | null
  promoted_to_eval: number
  created_at: string
}

export async function fetchChatFeedback(params?: {
  rating?: 1 | -1
  only_unpromoted?: boolean
  limit?: number
}): Promise<{ items: FeedbackItem[] }> {
  const qs = new URLSearchParams()
  if (params?.rating === 1 || params?.rating === -1) qs.set('rating', String(params.rating))
  if (params?.only_unpromoted) qs.set('only_unpromoted', 'true')
  if (params?.limit) qs.set('limit', String(params.limit))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  const res = await fetch(`${API_BASE}/api/v1/feedback${suffix}`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to load feedback: ${res.status}`)
  return res.json()
}

export async function promoteFeedbackToEval(
  feedbackId: number,
): Promise<{ promoted: boolean; feedback_id: number; already_promoted?: boolean; eval_file?: string }> {
  const res = await fetch(`${API_BASE}/api/v1/feedback/${feedbackId}/promote`, {
    method: 'POST',
    headers: authHeaders(),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to promote feedback (${res.status})`)
  }
  return res.json()
}

export interface NotificationItem {
  notification_id: number
  recipient_id: string
  event_type: string
  title: string
  message: string
  entity_type?: string | null
  entity_id?: string | null
  is_read: number
  created_at: string
}

export async function fetchNotifications(
  unreadOnly = false,
  limit = 30,
): Promise<{ items: NotificationItem[]; unread_count: number }> {
  const params = new URLSearchParams({
    unread_only: String(unreadOnly),
    limit: String(limit),
  })
  const res = await fetch(`${API_BASE}/api/v1/notifications?${params}`, {
    headers: authHeaders(),
  })
  if (!res.ok) {
    throw new Error(`Failed to fetch notifications (${res.status})`)
  }
  return res.json()
}

export async function markNotificationRead(notificationId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/v1/notifications/${notificationId}/read`, {
    method: 'POST',
    headers: authHeaders(),
  })
  if (!res.ok) {
    throw new Error(`Failed to mark notification read (${res.status})`)
  }
}

export async function markAllNotificationsRead(): Promise<void> {
  const res = await fetch(`${API_BASE}/api/v1/notifications/read-all`, {
    method: 'POST',
    headers: authHeaders(),
  })
  if (!res.ok) {
    throw new Error(`Failed to mark all notifications read (${res.status})`)
  }
}

export interface LeaveBalanceItem {
  leave_type: string
  year: number
  allocated_days: number
  used_days: number
  remaining_days: number
  pending_days?: number
  effective_available_days?: number
}

export interface LeaveRequestItem {
  approval_id: string
  requester_id: string
  approver_id: string
  approver_name?: string
  title: string
  justification: string
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | string
  decision_comment?: string | null
  created_at: string
  decided_at?: string | null
}

export async function fetchLeaveBalances(year?: number): Promise<LeaveBalanceItem[]> {
  const qs = year ? `?year=${encodeURIComponent(String(year))}` : ''
  const res = await apiFetch(`/api/v1/leaves/balances${qs}`)
  if (!res.ok) throw new Error('Failed to load leave balances')
  const data = await res.json()
  return Array.isArray(data) ? data : data.balances || []
}

export async function fetchLeaveRequests(): Promise<LeaveRequestItem[]> {
  const res = await apiFetch('/api/v1/leaves/requests')
  if (!res.ok) throw new Error('Failed to load leave requests')
  const data = await res.json()
  return Array.isArray(data) ? data : data.items || []
}