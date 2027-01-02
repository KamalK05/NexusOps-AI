import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, FlaskConical, RefreshCw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { fetchChatFeedback, promoteFeedbackToEval, type FeedbackItem } from '../lib/chat'

type FilterMode = 'all' | 'dislike' | 'like'

export default function FeedbackReviewPanel() {
  const [items, setItems] = useState<FeedbackItem[]>([])
  const [filter, setFilter] = useState<FilterMode>('all')
  const [loading, setLoading] = useState(false)
  const [promotingId, setPromotingId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [toastMsg, setToastMsg] = useState<string | null>(null)
  const toastTimerRef = useRef<number | null>(null)

  function showToast(msg: string) {
    setToastMsg(msg)
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current)
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg(null)
    }, 2800)
  }

  async function loadFeedback() {
    setLoading(true)
    setError(null)
    try {
      const data = await fetchChatFeedback({ limit: 100 })
      setItems(data.items || [])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load feedback')
    } finally {
      setLoading(false)
    }
  }

  async function handlePromote(feedbackId: number) {
    setPromotingId(feedbackId)
    setError(null)
    try {
      await promoteFeedbackToEval(feedbackId)
      setItems((prev) =>
        prev.map((item) =>
          item.feedback_id === feedbackId ? { ...item, promoted_to_eval: 1 } : item,
        ),
      )
      showToast('Promoted to evals/promoted_feedback_evals.jsonl')
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to promote feedback'
      setError(msg)
      showToast(msg)
    } finally {
      setPromotingId(null)
    }
  }

  useEffect(() => {
    loadFeedback()
    return () => {
      if (toastTimerRef.current) {
        window.clearTimeout(toastTimerRef.current)
      }
    }
  }, [])

  const likes = items.filter((i) => i.rating === 1).length
  const dislikes = items.filter((i) => i.rating === -1).length
  const unpromotedDislikes = items.filter((i) => i.rating === -1 && !i.promoted_to_eval).length

  const filtered = items.filter((item) => {
    if (filter === 'like') return item.rating === 1
    if (filter === 'dislike') return item.rating === -1
    return true
  })

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900">User Feedback</h3>
          <p className="text-xs text-slate-500">
            Ratings submitted from chat (one record per message per user).
          </p>
        </div>
        <button
          type="button"
          onClick={loadFeedback}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Summary KPI Row */}
      <div className="grid grid-cols-3 gap-3">
        <div className="rounded-xl bg-blue-50 px-4 py-3">
          <div className="text-[11px] font-medium text-blue-700">Likes</div>
          <div className="mt-1 text-xl font-semibold text-blue-900">{likes}</div>
        </div>
        <div className="rounded-xl bg-slate-100 px-4 py-3">
          <div className="text-[11px] font-medium text-slate-600">Dislikes</div>
          <div className="mt-1 text-xl font-semibold text-slate-900">{dislikes}</div>
        </div>
        <div className="rounded-xl bg-amber-50 px-4 py-3">
          <div className="text-[11px] font-medium text-amber-700">Unpromoted Dislikes</div>
          <div className="mt-1 text-xl font-semibold text-amber-900">{unpromotedDislikes}</div>
        </div>
      </div>

      {/* Filter Chips */}
      <div className="flex items-center gap-2">
        {(['all', 'dislike', 'like'] as FilterMode[]).map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setFilter(mode)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              filter === mode
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            {mode === 'all' ? 'All' : mode === 'like' ? 'Liked' : 'Disliked'}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>
      )}

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-500">
            <tr>
              <th className="py-2 pr-3">Rating</th>
              <th className="py-2 pr-3">Employee</th>
              <th className="py-2 pr-3">Intent</th>
              <th className="py-2 pr-3">User Query</th>
              <th className="py-2 pr-3">Assistant Reply</th>
              <th className="py-2 pr-3">Time</th>
              <th className="py-2 text-right">Eval Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-slate-700">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-6 text-center text-slate-400">
                  No feedback recorded yet.
                </td>
              </tr>
            ) : (
              filtered.map((row) => (
                <tr key={row.feedback_id} className="align-top">
                  <td className="py-2.5 pr-3">
                    {row.rating === 1 ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-blue-700 font-medium">
                        <ThumbsUp className="h-3 w-3" fill="currentColor" /> Like
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-slate-200 px-2 py-0.5 text-slate-700 font-medium">
                        <ThumbsDown className="h-3 w-3" fill="currentColor" /> Dislike
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 pr-3 font-mono">{row.employee_id}</td>
                  <td className="py-2.5 pr-3">{row.last_intent || '—'}</td>
                  <td className="py-2.5 pr-3 max-w-[200px] truncate" title={row.user_query}>
                    {row.user_query}
                  </td>
                  <td
                    className="py-2.5 pr-3 max-w-[260px] truncate text-slate-500"
                    title={row.assistant_response}
                  >
                    {row.assistant_response}
                  </td>
                  <td className="py-2.5 pr-3 whitespace-nowrap text-slate-400">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                  <td className="py-2.5 text-right whitespace-nowrap">
                    {row.rating === -1 ? (
                      row.promoted_to_eval ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700">
                          <CheckCircle2 className="h-3 w-3" />
                          Promoted
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handlePromote(row.feedback_id)}
                          disabled={promotingId === row.feedback_id}
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition"
                        >
                          <FlaskConical className="h-3 w-3" />
                          {promotingId === row.feedback_id ? 'Promoting…' : 'Promote to Eval'}
                        </button>
                      )
                    ) : (
                      <span className="text-slate-300">—</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {toastMsg && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 rounded-full bg-slate-900 px-4 py-2 text-xs font-medium text-white shadow-lg"
        >
          {toastMsg}
        </div>
      )}
    </div>
  )
}