import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Bell, CheckCheck, FileCheck2, Ticket } from 'lucide-react'
import {
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationItem,
} from '../lib/notifications'

interface NotificationBellProps {
  onNavigate?: (target: 'chat' | 'tickets' | 'approvals') => void
}

function formatRelativeTime(iso: string): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000))
  if (diffSec < 60) return 'Just now'
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return `${diffMin}m ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return `${diffHr}h ago`
  return `${Math.floor(diffHr / 24)}d ago`
}

export default function NotificationBell({ onNavigate }: NotificationBellProps) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<NotificationItem[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [loading, setLoading] = useState(false)
  const [coords, setCoords] = useState<{ top: number; left: number }>({ top: 0, left: 0 })

  const buttonRef = useRef<HTMLButtonElement | null>(null)
  const popoverRef = useRef<HTMLDivElement | null>(null)

  async function loadNotifications() {
    try {
      const data = await fetchNotifications(false, 25)
      setItems(data.items || [])
      setUnreadCount(data.unread_count || 0)
    } catch {
      // Silently ignore polling errors so UI stays uninterrupted
    }
  }

  function updatePopoverPosition() {
    const btn = buttonRef.current
    if (!btn) return
    const rect = btn.getBoundingClientRect()
    const popoverWidth = 320 // w-80
    const gap = 8

    // Open to the right of the sidebar if there's room; otherwise align inside viewport
    let left = rect.right + gap
    if (left + popoverWidth > window.innerWidth - 16) {
      left = Math.max(16, rect.left)
    }
    const top = Math.min(rect.top, window.innerHeight - 360)
    setCoords({ top: Math.max(12, top), left })
  }

  useEffect(() => {
    loadNotifications()
    const timer = window.setInterval(loadNotifications, 30_000)
    const onFocus = () => loadNotifications()
    window.addEventListener('focus', onFocus)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onFocus)
    }
  }, [])

  useEffect(() => {
    if (!open) return
    updatePopoverPosition()

    function handleOutsideClick(e: MouseEvent) {
      const target = e.target as Node
      if (
        !buttonRef.current?.contains(target) &&
        !popoverRef.current?.contains(target)
      ) {
        setOpen(false)
      }
    }
    function handleReposition() {
      updatePopoverPosition()
    }

    document.addEventListener('mousedown', handleOutsideClick)
    window.addEventListener('resize', handleReposition)
    window.addEventListener('scroll', handleReposition, true)
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick)
      window.removeEventListener('resize', handleReposition)
      window.removeEventListener('scroll', handleReposition, true)
    }
  }, [open])

  async function handleToggle() {
    const next = !open
    setOpen(next)
    if (next) {
      updatePopoverPosition()
      setLoading(true)
      await loadNotifications()
      setLoading(false)
    }
  }

  async function handleItemClick(item: NotificationItem) {
    if (!item.is_read) {
      setItems((prev) =>
        prev.map((n) =>
          n.notification_id === item.notification_id ? { ...n, is_read: 1 } : n,
        ),
      )
      setUnreadCount((c) => Math.max(0, c - 1))
      markNotificationRead(item.notification_id).catch(() => {})
    }
    if (onNavigate) {
      if (item.entity_type === 'ticket') {
        onNavigate('tickets')
      } else if (item.entity_type === 'approval') {
        onNavigate(item.event_type === 'leave_decided' ? 'leaves' : 'approvals')
      }
    }
    setOpen(false)
  }

  async function handleMarkAllRead() {
    if (unreadCount === 0) return
    setItems((prev) => prev.map((n) => ({ ...n, is_read: 1 })))
    setUnreadCount(0)
    await markAllNotificationsRead().catch(() => loadNotifications())
  }

  const popover = open
    ? createPortal(
        <div
          ref={popoverRef}
          style={{ top: coords.top, left: coords.left }}
          className="fixed w-80 rounded-2xl border border-slate-200 bg-white shadow-2xl z-[9999] overflow-hidden text-slate-800"
        >
          <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-100">
            <span className="text-xs font-semibold text-slate-800">
              Notifications {unreadCount > 0 ? `(${unreadCount})` : ''}
            </span>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:text-indigo-800"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                Mark all read
              </button>
            )}
          </div>

          <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
            {loading && items.length === 0 ? (
              <div className="px-4 py-6 text-center text-xs text-slate-400">Loading…</div>
            ) : items.length === 0 ? (
              <div className="px-4 py-6 text-center text-xs text-slate-400">
                You&apos;re all caught up.
              </div>
            ) : (
              items.map((item) => {
                const isTicket = item.entity_type === 'ticket'
                return (
                  <button
                    key={item.notification_id}
                    type="button"
                    onClick={() => handleItemClick(item)}
                    className={`w-full text-left px-4 py-3 flex items-start gap-2.5 hover:bg-slate-50 transition ${
                      item.is_read ? 'opacity-70' : 'bg-indigo-50/40'
                    }`}
                  >
                    <div
                      className={`mt-0.5 h-7 w-7 rounded-lg flex items-center justify-center shrink-0 ${
                        isTicket
                          ? 'bg-amber-50 text-amber-600'
                          : 'bg-indigo-50 text-indigo-600'
                      }`}
                    >
                      {isTicket ? (
                        <Ticket className="h-3.5 w-3.5" />
                      ) : (
                        <FileCheck2 className="h-3.5 w-3.5" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-slate-900 truncate">
                          {item.title}
                        </span>
                        {!item.is_read && (
                          <span className="h-2 w-2 rounded-full bg-indigo-500 shrink-0" />
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500 leading-snug mt-0.5">
                        {item.message}
                      </p>
                      <span className="text-[10px] text-slate-400 mt-1 block">
                        {formatRelativeTime(item.created_at)}
                      </span>
                    </div>
                  </button>
                )
              })
            )}
          </div>
        </div>,
        document.body,
      )
    : null

  return (
    <div className="relative shrink-0">
      <button
        ref={buttonRef}
        type="button"
        onClick={handleToggle}
        title="Notifications"
        aria-label="Notifications"
        className="relative inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/80 text-slate-300 hover:bg-slate-700 hover:text-white transition"
      >
        <Bell className="h-4 w-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-1 -right-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-indigo-500 px-1 text-[10px] font-semibold text-white shadow-sm">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>
      {popover}
    </div>
  )
}