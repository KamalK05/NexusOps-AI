import { API_BASE, authHeaders, clearAccessToken, getAccessToken, setAccessToken } from './http'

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