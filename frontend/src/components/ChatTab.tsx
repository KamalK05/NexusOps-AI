import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  CalendarCheck,
  CalendarPlus,
  ChevronDown,
  ChevronUp,
  Cpu,
  FileText,
  GitBranch,
  Receipt,
  Send,
  ShieldCheck,
  SquarePen,
  ThumbsDown,
  ThumbsUp,
  Ticket as TicketIcon,
  UserMinus,
  UserPlus,
  Wrench,
} from 'lucide-react'
import { normalizeKbPath } from '../lib/ops'
import type { AuthUser } from '../lib/auth'
import {
  streamChatMessage,
  submitChatFeedback,
  type EvidenceArticle,
  type FlowStep,
  type TokenSummary,
  type ToolEvent,
} from '../lib/chat'
import { getQuickActionsForUser, type QuickActionIcon } from '../lib/quickActions'
import type { SessionTurnMetric } from './ObservabilityDashboard'

export interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
  intent?: string | null
  toolsUsed?: string[]
  tokenUsage?: TokenSummary
  evidence?: EvidenceArticle[]
  toolEvents?: ToolEvent[]
  flowSteps?: FlowStep[]
}

const PROMPT_COST_PER_M = 0.15
const COMPLETION_COST_PER_M = 0.6

const ACTION_ICONS: Record<QuickActionIcon, React.ComponentType<{ className?: string }>> = {
  ticket: TicketIcon,
  'calendar-check': CalendarCheck,
  'calendar-plus': CalendarPlus,
  receipt: Receipt,
  'file-text': FileText,
  'shield-check': ShieldCheck,
  'user-plus': UserPlus,
  'user-minus': UserMinus,
}

interface ChatTabProps {
  user: AuthUser
  threadId: string
  messages: ChatMsg[]
  setMessages: React.Dispatch<React.SetStateAction<ChatMsg[]>>
  setSessionMetrics: React.Dispatch<React.SetStateAction<SessionTurnMetric[]>>
  onOpenKbDoc: (hrefOrPath: string) => void
  onOpenTicket?: () => void
  onNewChat?: () => void
}

export default function ChatTab({
  user,
  threadId,
  messages,
  setMessages,
  setSessionMetrics,
  onOpenKbDoc,
  onOpenTicket,
  onNewChat,
}: ChatTabProps) {
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [liveSteps, setLiveSteps] = useState<{ label: string; detail?: string }[]>([])
  const [expandedTrace, setExpandedTrace] = useState<Record<number, boolean>>({})
  const [feedbackByIdx, setFeedbackByIdx] = useState<Record<number, 1 | -1>>({})
  const [toastMsg, setToastMsg] = useState<string | null>(null)
  const toastTimerRef = useRef<number | null>(null)
  const chatEndRef = useRef<HTMLDivElement | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)

  const quickActions = getQuickActionsForUser(user)
  const isEmpty = messages.length === 0
  const firstName = (user.full_name || 'there').trim().split(/\s+/)[0]

  useEffect(() => {
    if (!isEmpty) {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages, sending, liveSteps, isEmpty])

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    if (input) {
      el.style.height = `${Math.min(el.scrollHeight, 180)}px`
    }
  }, [input])

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) {
        window.clearTimeout(toastTimerRef.current)
      }
    }
  }, [])

  function showToast(msg: string) {
    setToastMsg(msg)
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current)
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg(null)
    }, 2500)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend(e as unknown as React.FormEvent)
    }
  }

  async function handleFeedback(idx: number, rating: 1 | -1) {
    const assistantMsg = messages[idx]
    const prevUserMsg = [...messages.slice(0, idx)]
      .reverse()
      .find((m) => m.role === 'user')
    if (!assistantMsg || !prevUserMsg) return

    setFeedbackByIdx((prev) => ({ ...prev, [idx]: rating }))
    try {
      await submitChatFeedback({
        thread_id: threadId,
        message_index: idx,
        user_query: prevUserMsg.content,
        assistant_response: assistantMsg.content,
        last_intent: assistantMsg.intent ?? undefined,
        rating,
      })
      showToast(
        rating === 1
          ? 'Thanks for the feedback!'
          : 'Feedback recorded — we will use this to improve.',
      )
    } catch (err) {
      console.error('Failed to save feedback', err)
      showToast('Could not save feedback. Please try again.')
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault()
    const text = input.trim()
    if (!text || sending) return
    setMessages((prev) => [...prev, { role: 'user', content: text }])
    setInput('')
    setSending(true)
    setLiveSteps([{ label: 'Starting workflow' }])

    try {
      const res = await streamChatMessage(threadId, text, (ev) => {
        if (ev.event === 'node' && ev.label) {
          setLiveSteps((prev) =>
            prev[prev.length - 1]?.label === ev.label
              ? prev
              : [...prev, { label: ev.label!, detail: ev.detail }],
          )
        }
      })
      const usage = res.token_usage || res.token_info
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: res.reply,
          intent: res.last_intent,
          toolsUsed: res.tools_used,
          tokenUsage: usage,
          evidence: res.evidence,
          toolEvents: res.new_tool_events,
          flowSteps: res.flow_steps,
        },
      ])
      if (usage) {
        const costUsd =
          (usage.prompt_tokens / 1_000_000) * PROMPT_COST_PER_M +
          (usage.completion_tokens / 1_000_000) * COMPLETION_COST_PER_M
        setSessionMetrics((prev) => [
          ...prev,
          {
            turn: `T${prev.length + 1}`,
            promptTokens: usage.prompt_tokens,
            completionTokens: usage.completion_tokens,
            totalTokens: usage.total_tokens,
            costUsd,
            tools: res.tools_used || [],
            intent: res.last_intent,
          },
        ])
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: `Error: ${err instanceof Error ? err.message : 'Request failed'}`,
        },
      ])
    } finally {
      setSending(false)
      setLiveSteps([])
    }
  }

  return (
    <div className="flex-1 flex flex-col h-full min-h-0 bg-slate-50/60">
      <header className="px-6 py-4 bg-white border-b border-slate-200 flex items-center justify-between shrink-0">
        <h2 className="font-semibold text-slate-800">Ops Assistant</h2>
        {onNewChat && (
          <button
            type="button"
            onClick={() => {
              setFeedbackByIdx({})
              setExpandedTrace({})
              setToastMsg(null)
              onNewChat()
            }}
            disabled={isEmpty || sending}
            title={`Thread: ${threadId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-40 transition"
          >
            <SquarePen className="h-3.5 w-3.5" />
            <span>New Chat</span>
          </button>
        )}
      </header>

      <div className="flex-1 overflow-y-auto px-6 py-6 flex flex-col">
        {isEmpty ? (
          <div className="flex-1 flex flex-col items-center justify-center max-w-2xl mx-auto w-full text-center space-y-6 py-8">
            <div className="space-y-2">
              <div className="mx-auto h-12 w-12 rounded-2xl bg-indigo-600 text-white flex items-center justify-center shadow-sm">
                <span className="text-lg font-bold">N</span>
              </div>
              <h3 className="text-2xl font-semibold text-slate-900 tracking-tight">
                Hi {firstName}, how can I help today?
              </h3>
              <p className="text-sm text-slate-500 max-w-md mx-auto">
                Check leave balances, raise IT/HR requests, search policies, or manage tickets.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5 w-full">
              {quickActions.map((action) => {
                const Icon = ACTION_ICONS[action.icon]
                return (
                  <button
                    key={action.label}
                    type="button"
                    onClick={() => {
                      setInput(action.prompt)
                      textareaRef.current?.focus()
                    }}
                    className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left text-xs font-medium text-slate-700 shadow-sm hover:border-indigo-300 hover:bg-indigo-50/60 hover:text-indigo-700 hover:shadow transition-all"
                  >
                    <div className="h-7 w-7 rounded-lg bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                      <Icon className="h-4 w-4" />
                    </div>
                    <span className="truncate">{action.label}</span>
                  </button>
                )
              })}
            </div>
          </div>
        ) : (
          <div className="max-w-4xl mx-auto w-full space-y-4">
            {messages.map((m, i) => {
              const hasTelemetry =
                m.role === 'assistant' &&
                Boolean(
                  m.intent ||
                    (m.toolsUsed && m.toolsUsed.length > 0) ||
                    (m.tokenUsage && m.tokenUsage.total_tokens > 0) ||
                    (m.flowSteps && m.flowSteps.length > 0),
                )
              const isExpanded = Boolean(expandedTrace[i])

              return (
                <div
                  key={i}
                  className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-3xl rounded-2xl px-4 py-3 text-sm shadow-sm ${
                      m.role === 'user'
                        ? 'bg-indigo-600 text-white whitespace-pre-wrap'
                        : 'bg-white border border-slate-200 text-slate-800'
                    }`}
                  >
                    {m.role === 'user' ? (
                      m.content
                    ) : (
                      <>
                        <div className="space-y-2 leading-relaxed">
                          <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                              a: ({ href, children }) => {
                                const url = href || ''
                                if (url.includes('kb_doc=')) {
                                  return (
                                    <button
                                      type="button"
                                      onClick={() => onOpenKbDoc(url)}
                                      className="inline-flex items-center text-indigo-600 hover:text-indigo-800 underline underline-offset-2 font-medium"
                                    >
                                      {children}
                                    </button>
                                  )
                                }
                                if (url.includes('tab=tickets') && onOpenTicket) {
                                  return (
                                    <button
                                      type="button"
                                      onClick={() => onOpenTicket()}
                                      className="inline-flex items-center text-indigo-600 hover:text-indigo-800 underline underline-offset-2 font-medium"
                                    >
                                      {children}
                                    </button>
                                  )
                                }
                                return (
                                  <a
                                    href={url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-indigo-600 hover:text-indigo-800 underline"
                                  >
                                    {children}
                                  </a>
                                )
                              },
                              strong: ({ children }) => (
                                <strong className="font-semibold text-slate-900">{children}</strong>
                              ),
                              ul: ({ children }) => (
                                <ul className="list-disc pl-5 space-y-1">{children}</ul>
                              ),
                              ol: ({ children }) => (
                                <ol className="list-decimal pl-5 space-y-1">{children}</ol>
                              ),
                              code: ({ children }) => (
                                <code className="px-1 py-0.5 rounded bg-slate-100 text-slate-800 font-mono text-xs">
                                  {children}
                                </code>
                              ),
                            }}
                          >
                            {m.content}
                          </ReactMarkdown>
                        </div>

                        {m.evidence && m.evidence.length > 0 && (
                          <div className="mt-3 pt-2 border-t border-slate-100 flex flex-wrap gap-1.5">
                            {m.evidence.map((art, idx) => {
                              const raw = art.local_path || art.filename || ''
                              const { file, anchor } = normalizeKbPath(raw)
                              const label = anchor ? `${file} #${anchor}` : art.title || file
                              return (
                                <button
                                  key={idx}
                                  type="button"
                                  onClick={() => raw && onOpenKbDoc(raw)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-blue-50 hover:bg-blue-100 text-blue-700 text-[11px] font-medium transition max-w-full truncate"
                                  title={`Open ${file}`}
                                >
                                  <FileText className="h-3 w-3 shrink-0" />
                                  <span className="truncate">{label}</span>
                                </button>
                              )
                            })}
                          </div>
                        )}

                        {hasTelemetry && (
                          <div className="mt-3 pt-2 border-t border-slate-100 space-y-2">
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
                              {m.intent && (
                                <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-medium">
                                  Intent: {m.intent}
                                </span>
                              )}
                              {m.toolsUsed && m.toolsUsed.length > 0 && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                                  <Wrench className="h-3 w-3" /> {m.toolsUsed.join(', ')}
                                </span>
                              )}
                              {m.tokenUsage && m.tokenUsage.total_tokens > 0 && (
                                <span
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 font-mono"
                                  title={`Prompt: ${m.tokenUsage.prompt_tokens} | Completion: ${m.tokenUsage.completion_tokens}`}
                                >
                                  <Cpu className="h-3 w-3" />
                                  {m.tokenUsage.total_tokens} tok ({m.tokenUsage.prompt_tokens}↑ /{' '}
                                  {m.tokenUsage.completion_tokens}↓)
                                </span>
                              )}
                              {((m.flowSteps && m.flowSteps.length > 0) ||
                                (m.toolEvents && m.toolEvents.length > 0)) && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedTrace((prev) => ({ ...prev, [i]: !prev[i] }))
                                  }
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 hover:bg-emerald-100 text-emerald-700 font-medium transition ml-auto"
                                >
                                  <GitBranch className="h-3 w-3" />
                                  Process Trace
                                  {isExpanded ? (
                                    <ChevronUp className="h-3 w-3" />
                                  ) : (
                                    <ChevronDown className="h-3 w-3" />
                                  )}
                                </button>
                              )}
                            </div>

                            {isExpanded && (
                              <div className="rounded-xl bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 space-y-3 max-h-64 overflow-y-auto">
                                {m.flowSteps && m.flowSteps.length > 0 && (
                                  <div>
                                    <div className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider mb-2">
                                      Workflow Steps
                                    </div>
                                    <div className="relative space-y-2.5 pl-1">
                                      {m.flowSteps.map((step, sIdx) => {
                                        const isLast = sIdx === m.flowSteps!.length - 1
                                        const label = String(step.node || step.step || `Step ${sIdx + 1}`)
                                        const detail = step.message || step.detail
                                        return (
                                          <div key={sIdx} className="relative flex items-start gap-2.5">
                                            {!isLast && (
                                              <span
                                                aria-hidden="true"
                                                className="absolute left-[3.5px] top-3 bottom-[-12px] w-px bg-slate-200"
                                              />
                                            )}
                                            <span className="mt-1.5 h-2 w-2 rounded-full bg-emerald-500 shrink-0 z-10" />
                                            <div className="min-w-0 leading-snug">
                                              <div className="flex flex-wrap items-center gap-1.5">
                                                <span className="font-medium text-slate-800">{label}</span>
                                                {step.status && (
                                                  <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-emerald-50 text-emerald-700">
                                                    {step.status}
                                                  </span>
                                                )}
                                              </div>
                                              {detail && (
                                                <span className="block text-[11px] text-slate-500 mt-0.5">
                                                  {String(detail)}
                                                </span>
                                              )}
                                            </div>
                                          </div>
                                        )
                                      })}
                                    </div>
                                  </div>
                                )}
                                {m.toolEvents && m.toolEvents.length > 0 && (
                                  <div className="pt-2 border-t border-slate-200/80">
                                    <div className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider mb-1.5">
                                      Tool Events
                                    </div>
                                    <pre className="whitespace-pre-wrap break-all font-mono text-[11px] text-slate-600">
                                      {JSON.stringify(m.toolEvents, null, 2)}
                                    </pre>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        )}

                        <div className="mt-2 flex items-center gap-0.5">
                          <button
                            type="button"
                            onClick={() => handleFeedback(i, 1)}
                            title="Good response"
                            aria-label="Good response"
                            aria-pressed={feedbackByIdx[i] === 1}
                            className={`inline-flex h-7 w-7 items-center justify-center rounded-full transition-colors ${
                              feedbackByIdx[i] === 1
                                ? 'text-blue-600 bg-blue-50'
                                : 'text-slate-500 hover:bg-slate-100 hover:text-slate-800'
                            }`}
                          >
                            <ThumbsUp
                              className="h-4 w-4"
                              strokeWidth={1.75}
                              fill={feedbackByIdx[i] === 1 ? 'currentColor' : 'none'}
                            />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleFeedback(i, -1)}
                            title="Bad response"
                            aria-label="Bad response"
                            aria-pressed={feedbackByIdx[i] === -1}
                            className={`inline-flex h-7 w-7 items-center justify-center rounded-full transition-colors ${
                              feedbackByIdx[i] === -1
                                ? 'text-slate-600 bg-slate-200'
                                : 'text-slate-500 hover:bg-slate-100 hover:text-slate-800'
                            }`}
                          >
                            <ThumbsDown
                              className="h-4 w-4"
                              strokeWidth={1.75}
                              fill={feedbackByIdx[i] === -1 ? 'currentColor' : 'none'}
                            />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                </div>
              )
            })}
            {sending && (
              <div className="flex flex-col items-start">
                <div className="min-w-[240px] rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
                  <div className="relative space-y-2.5 pl-1">
                    {liveSteps.map((step, idx) => {
                      const isCurrent = idx === liveSteps.length - 1
                      const isLast = idx === liveSteps.length - 1
                      return (
                        <div key={idx} className="relative flex items-start gap-2.5 text-xs">
                          {!isLast && (
                            <span
                              aria-hidden="true"
                              className="absolute left-[3.5px] top-3 bottom-[-12px] w-px bg-slate-200"
                            />
                          )}
                          {isCurrent ? (
                            <span className="mt-1 h-2 w-2 rounded-full bg-indigo-500 animate-pulse shrink-0 z-10" />
                          ) : (
                            <span className="mt-1 h-2 w-2 rounded-full bg-emerald-500 shrink-0 z-10" />
                          )}
                          <div className="min-w-0">
                            <span
                              className={
                                isCurrent ? 'font-medium text-indigo-700' : 'text-slate-500'
                              }
                            >
                              {step.label}
                            </span>
                            {step.detail && (
                              <span className="block text-[11px] font-normal text-slate-400">
                                {step.detail}
                              </span>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>
        )}
      </div>

      {/* Centered Modern Composer */}
      <div className="relative bg-slate-50/80 backdrop-blur-sm border-t border-slate-200/70 px-6 py-4 shrink-0">
        {toastMsg && (
          <div
            role="status"
            aria-live="polite"
            className="absolute -top-12 left-1/2 -translate-x-1/2 z-50 rounded-full bg-indigo-900 border border-indigo-400/30 px-5 py-2 text-[13px] font-medium tracking-normal text-white shadow-lg whitespace-nowrap"
          >
            {toastMsg}
          </div>
        )}

        <div className="max-w-4xl mx-auto space-y-2.5">
          {!isEmpty && (
            <div className="flex flex-wrap items-center gap-2">
              {quickActions.map((action) => {
                const Icon = ACTION_ICONS[action.icon]
                return (
                  <button
                    key={action.label}
                    type="button"
                    disabled={sending}
                    onClick={() => {
                      setInput(action.prompt)
                      textareaRef.current?.focus()
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200/90 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 shadow-sm hover:border-indigo-300 hover:bg-indigo-50/70 hover:text-indigo-700 hover:shadow transition-all disabled:opacity-50"
                  >
                    <Icon className="h-3.5 w-3.5 text-indigo-500/80" />
                    <span>{action.label}</span>
                  </button>
                )
              })}
            </div>
          )}

          <form
            onSubmit={handleSend}
            className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-sm focus-within:border-indigo-400 focus-within:ring-4 focus-within:ring-indigo-500/10 transition-all"
          >
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask about VPN policy, leave balance, or open a ticket..."
              className="flex-1 resize-none overflow-y-auto min-h-[38px] max-h-[180px] bg-transparent px-3 py-2 text-sm text-slate-800 placeholder:text-slate-400 leading-relaxed focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="bg-indigo-600 hover:bg-indigo-700 disabled:bg-slate-200 disabled:text-slate-400 text-white h-[38px] px-4 rounded-xl flex items-center gap-1.5 text-sm font-medium shadow-sm transition shrink-0"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Send</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}