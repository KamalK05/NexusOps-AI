import { API_BASE, authHeaders } from './http'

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