import { useEffect, useState } from 'react'
import {
  Activity,
  Bot,
  FileText,
  LogOut,
  ScrollText,
  Ticket as TicketIcon,
} from 'lucide-react'
import {
  checkHealth,
  clearAccessToken,
  fetchCurrentUser,
  fetchDailyLogs,
  fetchKbDoc,
  fetchTickets,
  normalizeKbPath,
  setOnUnauthorized,
  type AuthUser,
  type HealthResponse,
  type Ticket,
} from './lib/api'
import ChatTab, { type ChatMsg } from './components/ChatTab'
import KbDocDrawer, { type ActiveKbDoc } from './components/KbDocDrawer'
import LoginView from './components/LoginView'
import LogsTab from './components/LogsTab'
import PolisherTab from './components/PolisherTab'
import TicketsTab from './components/TicketsTab'
import type { SessionTurnMetric } from './components/ObservabilityDashboard'

type Tab = 'chat' | 'tickets' | 'polisher' | 'logs'

function getInitialTab(): Tab {
  if (typeof window === 'undefined') return 'chat'
  const t = new URLSearchParams(window.location.search).get('tab')
  if (t === 'tickets' || t === 'polisher' || t === 'logs' || t === 'chat') {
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

function EmployeeAvatar({ gender }: { gender?: string }) {
  const g = (gender || '').toLowerCase()
  const isFemale = g === 'female'
  const isMale = g === 'male'
  const bg = isFemale
    ? 'bg-pink-500/20 text-pink-300 border-pink-500/30'
    : isMale
      ? 'bg-sky-500/20 text-sky-300 border-sky-500/30'
      : 'bg-slate-700 text-slate-200 border-slate-600'

  return (
    <div
      className={`h-10 w-10 rounded-full border flex items-center justify-center shrink-0 ${bg}`}
      title={isFemale ? 'Female' : isMale ? 'Male' : 'Employee'}
    >
      {isFemale ? (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <circle cx="12" cy="8" r="3.5" />
          <path d="M8 9.5C7 13 6 14 5.5 14.5M16 9.5c1 3.5 2 4.5 2.5 5" strokeLinecap="round" />
          <path d="M6.5 20a5.5 5.5 0 0 1 11 0" strokeLinecap="round" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <circle cx="12" cy="8" r="3.5" />
          <path d="M5.5 20a6.5 6.5 0 0 1 13 0" strokeLinecap="round" />
        </svg>
      )}
    </div>
  )
}

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [tab, setTab] = useState<Tab>(() => getInitialTab())
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [apiOnline, setApiOnline] = useState<boolean | null>(null)
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      role: 'assistant',
      content: 'Hi! Ask me about IT/HR policies, employee details, create a support ticket or send an email.',
    },
  ])
  const [sessionMetrics, setSessionMetrics] = useState<SessionTurnMetric[]>([])
  const [tickets, setTickets] = useState<Ticket[]>([])
  const [rawLogs, setRawLogs] = useState('')
  const [activeDoc, setActiveDoc] = useState<ActiveKbDoc | null>(null)
  const [threadId, setThreadId] = useState(() => createThreadId())

  const isAdmin = Boolean(user?.is_admin)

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
    if (user?.is_admin && tab === 'chat') {
      setTab('tickets')
    }
  }, [user, tab])

  useEffect(() => {
    if (!user) return
    if (tab === 'tickets') {
      fetchTickets().then(setTickets).catch(() => setTickets([]))
    } else if (tab === 'logs') {
      loadLogs()
    }
  }, [tab, user])

  function handleLogout() {
    clearAccessToken()
    setUser(null)
    setMessages([
      {
        role: 'assistant',
        content: 'Hi! Ask me about IT/HR policies, employee details, create a support ticket or send an email.',
      },
    ])
    setSessionMetrics([])
    setTickets([])
    setRawLogs('')
    setThreadId(createThreadId())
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
      {/* Sidebar */}
      <aside className="w-64 bg-slate-900 text-slate-100 flex flex-col p-4 shrink-0">
        <div className="flex items-center gap-2.5 px-2 py-2 mb-3">
          <div className="h-8 w-8 rounded-lg bg-indigo-500 flex items-center justify-center font-bold">
            N
          </div>
          <div>
            <h1 className="font-semibold text-sm leading-tight">NexusOps</h1>
            <p className="text-xs text-slate-400">AI IT &amp; HR Ops</p>
          </div>
        </div>

        {/* Authenticated Employee Profile Card */}
        <div className="mb-4 rounded-xl bg-slate-800/80 border border-slate-700/70 p-3">
          <div className="flex items-center gap-2.5">
            <EmployeeAvatar gender={user.gender} />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-white truncate">{user.full_name}</p>
              <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] text-indigo-300 font-mono">{user.employee_id}</span>
                {user.department && (
                  <span className="rounded-md bg-slate-700/80 px-1.5 py-0.5 text-[10px] font-medium text-slate-200">
                    {user.department}
                  </span>
                )}
                {isAdmin && (
                  <span className="rounded-md bg-amber-500/20 border border-amber-500/30 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                    Admin
                  </span>
                )}
              </div>
            </div>
          </div>
          {user.role_title && (
            <p className="text-[11px] text-slate-300 mt-2 leading-snug">
              {user.role_title}
            </p>
          )}
          <button
            onClick={handleLogout}
            className="mt-2.5 w-full flex items-center justify-center gap-1.5 rounded-lg bg-slate-900/70 hover:bg-slate-700/80 border border-slate-700 py-1.5 text-xs text-slate-300 transition"
          >
            <LogOut className="h-3.5 w-3.5" /> Sign Out
          </button>
        </div>

        <nav className="space-y-1 flex-1">
          {!isAdmin && (
            <button
              onClick={() => setTab('chat')}
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
                tab === 'chat' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
              }`}
            >
              <Bot className="h-4 w-4" /> Ops Assistant
            </button>
          )}
          <button
            onClick={() => setTab('tickets')}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
              tab === 'tickets' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            <TicketIcon className="h-4 w-4" /> Tickets Dashboard
          </button>
          <button
            onClick={() => setTab('polisher')}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
              tab === 'polisher' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            <FileText className="h-4 w-4" /> Document Polisher
          </button>
          <button
            onClick={() => setTab('logs')}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
              tab === 'logs' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            <ScrollText className="h-4 w-4" /> Observability
          </button>
        </nav>

        <div className="border-t border-slate-800 pt-3 px-2 space-y-1.5 text-xs">
          <div className="flex items-center gap-2">
            <Activity className={`h-3.5 w-3.5 ${apiOnline ? 'text-emerald-400' : 'text-rose-400'}`} />
            <span className="text-slate-300">
              API: {apiOnline === null ? 'Checking...' : apiOnline ? 'Connected' : 'Offline'}
            </span>
          </div>
          {health && (
            <div className="text-[11px] text-slate-400 pl-5 space-y-0.5">
              <div>
                Jira:{' '}
                {health.jira_enabled
                  ? health.jira_configured
                    ? 'Connected'
                    : 'Unconfigured'
                  : 'Disabled'}
              </div>
              <div>Batch Worker: {health.embedded_batch_worker ? 'Running' : 'Off'}</div>
              <div>Mail MCP:{' '} {health.mail_enabled === false ? 'Disabled' : health.mail_mcp_reachable ? health.smtp_configured ? 'Connected' : 'Unconfigured' : 'Offline'}</div>
            </div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col min-w-0 h-screen overflow-hidden">
        {!isAdmin && (
          <div className={tab === 'chat' ? 'flex-1 flex flex-col min-h-0' : 'hidden'}>
            <ChatTab
              threadId={threadId}
              messages={messages}
              setMessages={setMessages}
              setSessionMetrics={setSessionMetrics}
              onOpenKbDoc={openKbDoc}
              onOpenTicket={() => setTab('tickets')}
            />
          </div>
        )}

        {tab === 'tickets' && <TicketsTab tickets={tickets} />}

        {tab === 'polisher' && <PolisherTab />}

        {tab === 'logs' && (
          <LogsTab
            rawLogs={rawLogs}
            sessionMetrics={sessionMetrics}
            onRefresh={loadLogs}
          />
        )}
      </main>

      {/* Slide-over KB Source Viewer Drawer */}
      {activeDoc && <KbDocDrawer doc={activeDoc} onClose={() => setActiveDoc(null)} />}
    </div>
  )
}