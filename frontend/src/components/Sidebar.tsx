import {
  Activity,
  Bot,
  FileText,
  LogOut,
  ScrollText,
  ShieldCheck,
  Ticket as TicketIcon,
} from 'lucide-react'
import type { AuthUser, HealthResponse } from '../lib/api'
import EmployeeAvatar from './EmployeeAvatar'

export type Tab = 'chat' | 'tickets' | 'approvals' | 'polisher' | 'logs'

interface SidebarProps {
  user: AuthUser
  tab: Tab
  setTab: (tab: Tab) => void
  isAdmin: boolean
  isManagerOrAdmin: boolean
  health: HealthResponse | null
  apiOnline: boolean | null
  onLogout: () => void
}

export default function Sidebar({
  user,
  tab,
  setTab,
  isAdmin,
  isManagerOrAdmin,
  health,
  apiOnline,
  onLogout,
}: SidebarProps) {
  return (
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
          onClick={onLogout}
          className="mt-2.5 w-full flex items-center justify-center gap-1.5 rounded-lg bg-slate-900/70 hover:bg-slate-700/80 border border-slate-700 py-1.5 text-xs text-slate-300 transition"
        >
          <LogOut className="h-3.5 w-3.5" /> Sign Out
        </button>
      </div>

      {/* Navigation */}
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
        {isManagerOrAdmin && (
          <button
            onClick={() => setTab('approvals')}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
              tab === 'approvals' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            <ShieldCheck className="h-4 w-4" /> Approvals
          </button>
        )}
        <button
          onClick={() => setTab('polisher')}
          className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
            tab === 'polisher' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
          }`}
        >
          <FileText className="h-4 w-4" /> Document Polisher
        </button>
        {isManagerOrAdmin && (
          <button
            onClick={() => setTab('logs')}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition ${
              tab === 'logs' ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-800'
            }`}
          >
            <ScrollText className="h-4 w-4" /> Observability
          </button>
        )}
      </nav>

      {/* System Status Footer */}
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
            <div>
              Mail MCP:{' '}
              {health.mail_enabled === false
                ? 'Disabled'
                : health.mail_mcp_reachable
                  ? health.smtp_configured
                    ? 'Connected'
                    : 'Unconfigured'
                  : 'Offline'}
            </div>
          </div>
        )}
      </div>
    </aside>
  )
}