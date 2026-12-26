import { useEffect, useState } from 'react'
import {
  Activity,
  CheckCircle2,
  FileCheck2,
  RefreshCw,
  ShieldCheck,
  Ticket as TicketIcon,
} from 'lucide-react'
import { fetchAnalyticsSummary, type OpsAnalyticsSummary } from '../lib/api'

export default function AnalyticsCards() {
  const [data, setData] = useState<OpsAnalyticsSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  function load() {
    setLoading(true)
    setError(null)
    fetchAnalyticsSummary()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load analytics'))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
  }, [])

  if (loading && !data) {
    return (
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        {[1, 2, 3, 4].map((i) => (
          <div
            key={i}
            className="h-24 rounded-xl border border-slate-200 bg-white animate-pulse p-4"
          />
        ))}
      </div>
    )
  }

  if (error || !data) {
    return (
      <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 flex items-center justify-between">
        <span>Analytics unavailable: {error || 'No data'}</span>
        <button onClick={load} className="underline font-medium">
          Retry
        </button>
      </div>
    )
  }

  const slaColor =
    data.sla.compliance_pct >= 90
      ? 'text-emerald-600'
      : data.sla.compliance_pct >= 75
        ? 'text-amber-600'
        : 'text-rose-600'

  return (
    <div className="space-y-2 mb-4">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500 flex items-center gap-1.5">
          <Activity className="h-3.5 w-3.5 text-indigo-500" /> Operational KPIs
        </h3>
        <button
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-1 text-[11px] text-slate-500 hover:text-indigo-600 disabled:opacity-50"
        >
          <RefreshCw className={`h-3 w-3 ${loading ? 'animate-spin' : ''}`} /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {/* Ticket Volume */}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-slate-500 mb-1">
            <span className="text-xs font-medium">Total Tickets</span>
            <TicketIcon className="h-4 w-4 text-indigo-500" />
          </div>
          <p className="text-2xl font-semibold text-slate-900">{data.tickets.total}</p>
          <p className="text-[11px] text-slate-500 mt-1">
            IT: {data.tickets.by_team.IT || 0} • HR: {data.tickets.by_team.HR || 0} • Done:{' '}
            {data.tickets.by_status.Done || 0}
          </p>
        </div>

        {/* SLA Compliance */}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-slate-500 mb-1">
            <span className="text-xs font-medium">SLA Compliance</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
          <p className={`text-2xl font-semibold ${slaColor}`}>{data.sla.compliance_pct}%</p>
          <p className="text-[11px] text-slate-500 mt-1">
            Warned: {data.sla.warned} • Breached: {data.sla.breached}
          </p>
        </div>

        {/* Approval Chains */}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-slate-500 mb-1">
            <span className="text-xs font-medium">HiTL Approvals</span>
            <ShieldCheck className="h-4 w-4 text-amber-500" />
          </div>
          <p className="text-2xl font-semibold text-slate-900">
            {data.approvals.by_status.PENDING || 0}
            <span className="text-xs font-normal text-slate-400 ml-1">pending</span>
          </p>
          <p className="text-[11px] text-slate-500 mt-1">
            Approved: {data.approvals.by_status.APPROVED || 0} • Rejected:{' '}
            {data.approvals.by_status.REJECTED || 0}
          </p>
        </div>

        {/* Document Polisher Quality */}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-slate-500 mb-1">
            <span className="text-xs font-medium">Doc Polisher Avg</span>
            <FileCheck2 className="h-4 w-4 text-sky-500" />
          </div>
          <p className="text-2xl font-semibold text-slate-900">
            {data.documents.avg_judge_score}
            <span className="text-xs font-normal text-slate-400 ml-1">/ 10</span>
          </p>
          <p className="text-[11px] text-slate-500 mt-1">
            {data.documents.completed_jobs}/{data.documents.total_jobs} done • Grounded:{' '}
            {data.documents.grounding_rate_pct}%
          </p>
        </div>
      </div>
    </div>
  )
}