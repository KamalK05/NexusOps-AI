import { apiFetch } from './http'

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