import { useState } from 'react'
import { CheckCircle2, Clock, XCircle } from 'lucide-react'
import { decideApproval, type ApprovalItem } from '../lib/approvals'

interface Props {
  approvals: ApprovalItem[]
  currentUserId: string
  onRefresh: () => void
}

export default function ApprovalsTab({ approvals, currentUserId, onRefresh }: Props) {
  const [comments, setComments] = useState<Record<string, string>>({})
  const [busyId, setBusyId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const pendingForMe = approvals.filter(
    (a) => a.status === 'PENDING' && a.approver_id.toUpperCase() === currentUserId.toUpperCase(),
  )
  const myHistory = approvals.filter(
    (a) => !(a.status === 'PENDING' && a.approver_id.toUpperCase() === currentUserId.toUpperCase()),
  )

  async function handleDecision(id: string, decision: 'APPROVED' | 'REJECTED') {
    setBusyId(id)
    setError(null)
    setNotice(null)
    try {
      const res = await decideApproval(id, decision, comments[id] || '')
      const tk = res.created_ticket?.ticket_id
      setNotice(
        decision === 'APPROVED'
          ? `Approved ${id}${tk ? ` — created ticket ${tk}` : ''}.`
          : `Rejected ${id}.`,
      )
      onRefresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Decision failed')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Approval Chains (HiTL)</h2>
        <p className="text-xs text-slate-500">
          Review high-risk or cost-incurring requests awaiting your sign-off.
        </p>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs text-emerald-800">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-800">
          {error}
        </div>
      )}

      {/* Pending for Me */}
      <section className="space-y-3">
        <h3 className="text-sm font-medium text-slate-700 flex items-center gap-1.5">
          <Clock className="h-4 w-4 text-amber-500" /> Pending My Approval ({pendingForMe.length})
        </h3>
        {pendingForMe.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs text-slate-500">
            No pending approvals assigned to you right now.
          </div>
        ) : (
          <div className="space-y-3">
            {pendingForMe.map((a) => (
              <div key={a.approval_id} className="rounded-xl border border-slate-200 bg-white p-4 space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-indigo-600">{a.approval_id}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                        {a.request_type}
                      </span>
                    </div>
                    <p className="text-sm font-medium text-slate-900 mt-0.5">{a.title}</p>
                    <p className="text-xs text-slate-500">
                      Requested by {a.requester_name || a.requester_id} ({a.requester_id})
                    </p>
                  </div>
                </div>
                <p className="text-xs text-slate-700 bg-slate-50 rounded-lg p-2.5">{a.justification}</p>
                <div className="flex flex-col sm:flex-row gap-2">
                  <input
                    type="text"
                    placeholder="Optional comment..."
                    value={comments[a.approval_id] || ''}
                    onChange={(e) => setComments((prev) => ({ ...prev, [a.approval_id]: e.target.value }))}
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <button
                    disabled={busyId === a.approval_id}
                    onClick={() => handleDecision(a.approval_id, 'APPROVED')}
                    className="inline-flex items-center justify-center gap-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                  </button>
                  <button
                    disabled={busyId === a.approval_id}
                    onClick={() => handleDecision(a.approval_id, 'REJECTED')}
                    className="inline-flex items-center justify-center gap-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                  >
                    <XCircle className="h-3.5 w-3.5" /> Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* All / My Requests */}
      <section className="space-y-3">
        <h3 className="text-sm font-medium text-slate-700">Requests &amp; History ({myHistory.length})</h3>
        {myHistory.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs text-slate-500">
            No approval history yet.
          </div>
        ) : (
          <div className="rounded-xl border border-slate-200 bg-white overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">ID</th>
                  <th className="px-4 py-2 font-medium">Title</th>
                  <th className="px-4 py-2 font-medium">Requester</th>
                  <th className="px-4 py-2 font-medium">Approver</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Comment</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {myHistory.map((a) => (
                  <tr key={a.approval_id}>
                    <td className="px-4 py-2 font-mono text-indigo-600">{a.approval_id}</td>
                    <td className="px-4 py-2 font-medium text-slate-800">{a.title}</td>
                    <td className="px-4 py-2 text-slate-600">{a.requester_id}</td>
                    <td className="px-4 py-2 text-slate-600">{a.approver_id}</td>
                    <td className="px-4 py-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          a.status === 'APPROVED'
                            ? 'bg-emerald-100 text-emerald-700'
                            : a.status === 'REJECTED'
                              ? 'bg-rose-100 text-rose-700'
                              : 'bg-amber-100 text-amber-700'
                        }`}
                      >
                        {a.status}
                      </span>
                    </td>
                    <td className="px-4 py-2 text-slate-500">{a.decision_comment || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}