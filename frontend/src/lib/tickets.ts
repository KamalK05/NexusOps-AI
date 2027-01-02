import { apiFetch } from './http'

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