import { useEffect, useState } from 'react'
import { clearAccessToken, setOnUnauthorized } from './lib/http'
import { fetchCurrentUser, type AuthUser } from './lib/auth'
import { fetchTickets, type Ticket } from './lib/tickets'
import { fetchApprovals, type ApprovalItem } from './lib/approvals'
import {
  checkHealth,
  fetchDailyLogs,
  fetchKbDoc,
  normalizeKbPath,
  type HealthResponse,
} from './lib/ops'
import AnalyticsCards from './components/AnalyticsCards'
import ApprovalsTab from './components/ApprovalsTab'
import ChatTab, { type ChatMsg } from './components/ChatTab'
import KbDocDrawer, { type ActiveKbDoc } from './components/KbDocDrawer'
import LeavesTab from './components/LeavesTab'
import LoginView from './components/LoginView'
import LogsTab from './components/LogsTab'
import PolisherTab from './components/PolisherTab'
import Sidebar, { type Tab } from './components/Sidebar'
import TicketsTab from './components/TicketsTab'
import type { SessionTurnMetric } from './components/ObservabilityDashboard'

function getInitialTab(): Tab {
  if (typeof window === 'undefined') return 'chat'
  const t = new URLSearchParams(window.location.search).get('tab')
  if (
    t === 'tickets' ||
    t === 'approvals' ||
    t === 'leaves' ||
    t === 'polisher' ||
    t === 'logs' ||
    t === 'chat'
  ) {
    return t
  }
  return 'chat'
}

function createThreadId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `web-${crypto.randomUUID().slice(0, 8)}`
  }
  const fallback =
    Date.now().toString(36).slice(-4) + Math.random().toString(36).slice(2, 6)
  return `web-${fallback}`
}

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [tab, setTab] = useState<Tab>(() => getInitialTab())
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [apiOnline, setApiOnline] = useState<boolean | null>(null)
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [sessionMetrics, setSessionMetrics] = useState<SessionTurnMetric[]>([])
  const [tickets, setTickets] = useState<Ticket[]>([])
  const [approvals, setApprovals] = useState<ApprovalItem[]>([])
  const [rawLogs, setRawLogs] = useState('')
  const [activeDoc, setActiveDoc] = useState<ActiveKbDoc | null>(null)
  const [threadId, setThreadId] = useState(() => createThreadId())

  const isAdmin = Boolean(user?.is_admin)
  const isManagerOrAdmin = Boolean(
    isAdmin || /manager|lead|head|director|ceo|vp|chief/i.test(user?.role_title || '')
  )

  useEffect(() => {
    setOnUnauthorized(() => {
      setUser(null)
    })
    fetchCurrentUser()
      .then(setUser)
      .finally(() => setAuthChecking(false))
    checkHealth()
      .then((res) => {
        setHealth(res)
        setApiOnline(true)
      })
      .catch(() => setApiOnline(false))

    return () => setOnUnauthorized(null)
  }, [])

  useEffect(() => {
    if (!user) return
    if (isAdmin && tab === 'chat') {
      setTab('tickets')
    }
    if (!isManagerOrAdmin && (tab === 'approvals' || tab === 'logs')) {
      setTab('tickets')
    }
  }, [user, tab, isAdmin, isManagerOrAdmin])

  useEffect(() => {
    if (!user) return
    if (tab === 'tickets') {
      fetchTickets().then(setTickets).catch(() => setTickets([]))
    } else if (tab === 'approvals' && isManagerOrAdmin) {
      loadApprovals()
    } else if (tab === 'logs' && isManagerOrAdmin) {
      loadLogs()
    }
  }, [tab, user, isManagerOrAdmin])

  function handleNewChat() {
    setMessages([])
    setSessionMetrics([])
    setThreadId(createThreadId())
  }

  function handleLogout() {
    clearAccessToken()
    setUser(null)
    setMessages([])
    setSessionMetrics([])
    setTickets([])
    setApprovals([])
    setRawLogs('')
    setThreadId(createThreadId())
  }

  function loadApprovals() {
    fetchApprovals('all')
      .then(setApprovals)
      .catch(() => setApprovals([]))
  }

  function loadLogs() {
    fetchDailyLogs()
      .then(setRawLogs)
      .catch(() => setRawLogs(''))
  }

  async function openKbDoc(hrefOrPath: string) {
    let docParam = hrefOrPath
    if (hrefOrPath.includes('kb_doc=')) {
      const queryPart = hrefOrPath.split('?')[1] || ''
      const params = new URLSearchParams(queryPart)
      docParam = params.get('kb_doc') || hrefOrPath
    }
    const { file, anchor } = normalizeKbPath(docParam)
    try {
      const doc = await fetchKbDoc(file)
      setActiveDoc({
        title: doc.filename || doc.relative_path || file,
        anchor,
        content: doc.content || 'Empty document.',
      })
    } catch (err) {
      setActiveDoc({
        title: file,
        anchor,
        content: `Could not load document: ${err instanceof Error ? err.message : 'Error'}`,
      })
    }
  }

  if (authChecking) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-400 text-sm">
        Checking session...
      </div>
    )
  }

  if (!user) {
    return (
      <LoginView
        onSuccess={(loggedInUser) => {
          setUser(loggedInUser)
          setTab(loggedInUser.is_admin ? 'tickets' : 'chat')
        }}
      />
    )
  }

  return (
    <div className="h-screen flex bg-slate-50 overflow-hidden">
      <Sidebar
        user={user}
        tab={tab}
        setTab={setTab}
        isAdmin={isAdmin}
        isManagerOrAdmin={isManagerOrAdmin}
        health={health}
        apiOnline={apiOnline}
        onLogout={handleLogout}
        onRefreshApprovals={loadApprovals}
      />

      <main className="flex-1 flex flex-col min-w-0 h-screen overflow-hidden">
        {!isAdmin && (
          <div className={tab === 'chat' ? 'flex-1 flex flex-col min-h-0' : 'hidden'}>
            <ChatTab
              user={user}
              threadId={threadId}
              messages={messages}
              setMessages={setMessages}
              setSessionMetrics={setSessionMetrics}
              onOpenKbDoc={openKbDoc}
              onOpenTicket={() => setTab('tickets')}
              onNewChat={handleNewChat}
            />
          </div>
        )}

        {tab === 'tickets' && <TicketsTab tickets={tickets} />}

        {tab === 'leaves' && <LeavesTab />}

        {tab === 'approvals' && isManagerOrAdmin && (
          <ApprovalsTab
            approvals={approvals}
            currentUserId={user.employee_id}
            onRefresh={loadApprovals}
          />
        )}

        {tab === 'polisher' && <PolisherTab />}

        {tab === 'logs' && isManagerOrAdmin && (
          <div className="flex-1 flex flex-col min-h-0 overflow-y-auto p-6">
            <AnalyticsCards />
            <LogsTab
              rawLogs={rawLogs}
              sessionMetrics={sessionMetrics}
              onRefresh={loadLogs}
            />
          </div>
        )}
      </main>

      {activeDoc && <KbDocDrawer doc={activeDoc} onClose={() => setActiveDoc(null)} />}
    </div>
  )
}