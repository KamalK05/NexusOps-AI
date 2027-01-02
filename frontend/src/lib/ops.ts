import { API_BASE, apiFetch } from './http'

export interface HealthResponse {
  status: string
  jira_enabled?: boolean
  jira_configured?: boolean
  embedded_batch_worker?: boolean
  mail_enabled?: boolean
  mail_mcp_reachable?: boolean
  smtp_configured?: boolean
}

export interface KbDocResponse {
  found: boolean
  filename?: string
  relative_path?: string
  content?: string
  error?: string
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

export async function fetchAnalyticsSummary(): Promise<OpsAnalyticsSummary> {
  const res = await apiFetch('/api/v1/analytics/summary')
  if (!res.ok) throw new Error('Failed to load analytics summary')
  return res.json()
}