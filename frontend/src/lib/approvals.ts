import { apiFetch } from './http'
import type { Ticket } from './tickets'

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