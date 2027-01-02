import { API_BASE, apiFetch, authHeaders } from './http'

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

export interface ChatStreamEvent {
  event: 'start' | 'node' | 'completed' | 'error'
  node?: string
  label?: string
  detail?: string
  response?: ChatResponse
  error?: string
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