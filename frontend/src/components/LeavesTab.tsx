import { useEffect, useState } from 'react'
import { CalendarDays, RefreshCw } from 'lucide-react'
import {
  fetchLeaveBalances,
  fetchLeaveRequests,
  type LeaveBalanceItem,
  type LeaveRequestItem,
} from '../lib/leaves'

export default function LeavesTab() {
  const currentYear = new Date().getFullYear()
  const [year, setYear] = useState<number>(currentYear)
  const [balances, setBalances] = useState<LeaveBalanceItem[]>([])
  const [requests, setRequests] = useState<LeaveRequestItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  async function loadLeaves(targetYear = year) {
    setLoading(true)
    setError(null)
    try {
      const [bal, reqs] = await Promise.all([
        fetchLeaveBalances(targetYear),
        fetchLeaveRequests(),
      ])
      setBalances(bal)
      setRequests(reqs)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load leave data')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadLeaves(year)
  }, [year])

  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <CalendarDays className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-slate-900">My Leaves</h2>
            <p className="text-xs text-slate-500">
              Balances, pending holds, and approval status
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700"
          >
            {[currentYear - 1, currentYear, currentYear + 1].map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => loadLeaves(year)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {/* Balance Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {balances.length === 0 && !loading ? (
          <div className="col-span-full rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
            No leave balances found for {year}.
          </div>
        ) : (
          balances.map((b) => {
            const pending = b.pending_days ?? 0
            const available =
              b.effective_available_days ?? Math.max(0, b.remaining_days - pending)
            return (
              <div
                key={`${b.leave_type}-${b.year}`}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold text-slate-900">{b.leave_type}</span>
                  <span className="text-xs font-mono text-slate-400">{b.year}</span>
                </div>
                <div className="mt-3 flex items-baseline gap-2">
                  <span className="text-2xl font-bold text-indigo-600">{available}</span>
                  <span className="text-xs text-slate-500">
                    available of {b.allocated_days} allocated
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-4 text-xs text-slate-500">
                  <span>Used: {b.used_days}</span>
                  <span>Remaining: {b.remaining_days}</span>
                  {pending > 0 && <span className="text-amber-600">Pending: {pending}</span>}
                </div>
              </div>
            )
          })
        )}
      </div>

      {/* Leave Requests Table */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-sm">
        <div className="px-4 py-3 border-b border-slate-100">
          <h3 className="text-sm font-semibold text-slate-800">Leave Requests</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2.5">ID</th>
                <th className="px-4 py-2.5">Request</th>
                <th className="px-4 py-2.5">Approver</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Comment</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {requests.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-slate-400">
                    {loading ? 'Loading requests...' : 'No leave requests yet.'}
                  </td>
                </tr>
              ) : (
                requests.map((r) => (
                  <tr key={r.approval_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-mono text-xs text-slate-700">{r.approval_id}</td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{r.title}</div>
                      <div className="text-xs text-slate-500">{r.justification}</div>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {r.approver_name || r.approver_id}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          r.status === 'APPROVED'
                            ? 'bg-emerald-50 text-emerald-700'
                            : r.status === 'REJECTED'
                              ? 'bg-rose-50 text-rose-700'
                              : 'bg-amber-50 text-amber-700'
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {r.decision_comment || '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}