export const API_BASE = import.meta.env.VITE_API_URL || ''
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

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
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