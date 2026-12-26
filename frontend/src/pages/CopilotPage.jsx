import { useState, useEffect, useRef, useCallback } from 'react'
import { copilotAPI, inventoryAPI } from '../services/api'
import toast from 'react-hot-toast'
import {
  Bot, Send, Trash2, Loader2, Sparkles, RefreshCw,
  Package, AlertTriangle, Archive, FileText, ChevronRight,
  Copy, Check, Zap, X
} from 'lucide-react'
import { format } from 'date-fns'
import { useNavigate } from 'react-router-dom'

// ── Quick Prompt Suggestions ─────────────────────────────────
const QUICK_PROMPTS = [
  { icon: Package,       label: 'Stock summary',       text: 'Give me a full summary of current stock levels and highlight any low-stock items.' },
  { icon: AlertTriangle, label: 'Expiry alerts',        text: 'Which products are expiring soon or already expired? What should I prioritize?' },
  { icon: Archive,       label: 'Dead stock report',    text: 'Identify all dead stock items and suggest actions to clear them.' },
  { icon: FileText,      label: 'Pending invoices',     text: 'Are there any pending invoices that need verification? Summarize them.' },
  { icon: Zap,           label: 'Run full analysis',    text: 'Run a complete inventory health check and give me actionable recommendations.' },
  { icon: RefreshCw,     label: 'Reorder suggestions',  text: 'Which products need restocking based on current stock levels? Suggest reorder quantities.' },
]

// ── Markdown-lite renderer (bold, inline code, numbered lists) ─
function MessageContent({ content }) {
  const lines = content.split('\n')
  return (
    <div className="space-y-1">
      {lines.map((line, i) => {
        if (!line.trim()) return <div key={i} className="h-2" />

        // Numbered list
        const numbered = line.match(/^(\d+)\.\s(.+)/)
        if (numbered) {
          return (
            <div key={i} className="flex gap-2 text-sm">
              <span className="text-brand-400 font-mono font-bold flex-shrink-0">{numbered[1]}.</span>
              <span>{renderInline(numbered[2])}</span>
            </div>
          )
        }

        // Bullet list
        if (line.match(/^[-*]\s/)) {
          return (
            <div key={i} className="flex gap-2 text-sm">
              <span className="text-brand-400 flex-shrink-0 mt-1">•</span>
              <span>{renderInline(line.slice(2))}</span>
            </div>
          )
        }

        // Heading (## or ###)
        const heading = line.match(/^#{2,3}\s(.+)/)
        if (heading) {
          return (
            <p key={i} className="text-xs font-semibold uppercase tracking-wider text-ink-muted mt-3 mb-1">
              {heading[1]}
            </p>
          )
        }

        return <p key={i} className="text-sm leading-relaxed">{renderInline(line)}</p>
      })}
    </div>
  )
}

function renderInline(text) {
  // Bold: **text**
  // Inline code: `code`
  const parts = []
  const regex = /(\*\*(.+?)\*\*|`([^`]+)`)/g
  let last = 0, match

  while ((match = regex.exec(text)) !== null) {
    if (match.index > last) parts.push(text.slice(last, match.index))
    if (match[0].startsWith('**')) {
      parts.push(<strong key={match.index} className="font-semibold text-ink">{match[2]}</strong>)
    } else {
      parts.push(
        <code key={match.index} className="font-mono text-xs bg-surface-4 text-brand-300 px-1 py-0.5 rounded">
          {match[3]}
        </code>
      )
    }
    last = match.index + match[0].length
  }

  if (last < text.length) parts.push(text.slice(last))
  return parts.length ? parts : text
}

// ── Copy button for assistant messages ───────────────────────
function CopyButton({ text }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    })
  }
  return (
    <button
      onClick={copy}
      className="opacity-0 group-hover:opacity-100 transition-opacity text-ink-muted hover:text-ink p-1 rounded"
      title="Copy response"
    >
      {copied ? <Check size={12} className="text-brand-400" /> : <Copy size={12} />}
    </button>
  )
}

// ── Single message bubble ────────────────────────────────────
function MessageBubble({ message }) {
  const isUser = message.role === 'user'

  if (isUser) {
    return (
      <div className="flex justify-end mb-4">
        <div className="max-w-[75%] bg-brand-600/20 border border-brand-600/30 rounded-2xl rounded-tr-sm px-4 py-3">
          <p className="text-sm text-ink leading-relaxed">{message.content}</p>
          <p className="text-[10px] text-ink-muted mt-1 text-right">
            {message.timestamp ? format(new Date(message.timestamp), 'HH:mm') : ''}
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex gap-3 mb-4 group">
      <div className="w-7 h-7 rounded-lg bg-brand-600/20 border border-brand-600/30 flex items-center justify-center flex-shrink-0 mt-0.5">
        <Bot size={14} className="text-brand-400" />
      </div>
      <div className="flex-1 min-w-0">
        <div className="bg-surface-3 border border-surface-4 rounded-2xl rounded-tl-sm px-4 py-3">
          <MessageContent content={message.content} />
          {message.suggested_actions?.length > 0 && (
            <div className="mt-3 pt-3 border-t border-surface-4 flex flex-wrap gap-2">
              {message.suggested_actions.map((action, i) => (
                <button
                  key={i}
                  onClick={action.onClick}
                  className="text-xs px-2.5 py-1 rounded-lg bg-brand-600/10 border border-brand-600/20
                             text-brand-400 hover:bg-brand-600/20 transition-all flex items-center gap-1"
                >
                  <ChevronRight size={10} />
                  {action.label}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="flex items-center gap-1 mt-1 ml-1">
          <p className="text-[10px] text-ink-muted">
            {message.timestamp ? format(new Date(message.timestamp), 'HH:mm') : ''}
          </p>
          <CopyButton text={message.content} />
        </div>
      </div>
    </div>
  )
}

// ── Typing indicator ──────────────────────────────────────────
function TypingIndicator() {
  return (
    <div className="flex gap-3 mb-4">
      <div className="w-7 h-7 rounded-lg bg-brand-600/20 border border-brand-600/30 flex items-center justify-center flex-shrink-0">
        <Bot size={14} className="text-brand-400" />
      </div>
      <div className="bg-surface-3 border border-surface-4 rounded-2xl rounded-tl-sm px-4 py-3 flex items-center gap-1.5">
        {[0, 1, 2].map(i => (
          <span
            key={i}
            className="w-1.5 h-1.5 rounded-full bg-ink-muted animate-bounce"
            style={{ animationDelay: `${i * 0.15}s` }}
          />
        ))}
      </div>
    </div>
  )
}

// ── Main CopilotPage component ────────────────────────────────
export default function CopilotPage() {
  const [messages, setMessages]     = useState([])
  const [input, setInput]           = useState('')
  const [loading, setLoading]       = useState(false)
  const [ctxLoading, setCtxLoading] = useState(true)
  const [context, setContext]       = useState(null)
  const [clearing, setClearing]     = useState(false)
  const bottomRef = useRef(null)
  const inputRef  = useRef(null)
  const navigate  = useNavigate()

  // ── Load inventory context and history on mount ───────────
  useEffect(() => {
    loadContext()
    loadHistory()
  }, [])

  // ── Auto-scroll to latest message ─────────────────────────
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const loadContext = async () => {
    setCtxLoading(true)
    try {
      const { data } = await copilotAPI.getContext()
      setContext(data)
    } catch {
      // Context enrichment is optional; silently degrade
      setContext(null)
    } finally {
      setCtxLoading(false)
    }
  }

  const loadHistory = async () => {
    try {
      const { data } = await copilotAPI.getHistory()
      if (Array.isArray(data) && data.length > 0) {
        setMessages(data)
      } else {
        setMessages([welcomeMessage()])
      }
    } catch {
      setMessages([welcomeMessage()])
    }
  }

  const welcomeMessage = () => ({
    role: 'assistant',
    content: `Hello! I'm your **SmartInventory AI Copilot**. I have full visibility into your inventory system and can help you with:

- **Stock level analysis** — identify low stock, overstock, and reorder needs
- **Expiry management** — flag products nearing or past expiry dates
- **Dead stock detection** — surface products with no movement
- **Invoice verification** — review pending and completed delivery checks
- **Operational decisions** — answer questions about your inventory in plain language

How can I assist you today?`,
    timestamp: new Date().toISOString(),
  })

  // ── Build API messages array (role + content only) ─────────
  const buildApiMessages = (history) =>
    history
      .filter(m => m.role === 'user' || m.role === 'assistant')
      .map(m => ({ role: m.role, content: m.content }))

  // ── Send a message ─────────────────────────────────────────
  const send = useCallback(async (text) => {
    const content = (text || input).trim()
    if (!content || loading) return

    const userMsg = { role: 'user', content, timestamp: new Date().toISOString() }
    const newHistory = [...messages, userMsg]
    setMessages(newHistory)
    setInput('')
    setLoading(true)
    inputRef.current?.focus()

    try {
      const { data } = await copilotAPI.chat(buildApiMessages(newHistory), context)
      const assistantMsg = {
        role: 'assistant',
        content: data.reply || data.message || 'Sorry, I could not generate a response.',
        timestamp: new Date().toISOString(),
        suggested_actions: buildSuggestedActions(data.intent, navigate),
      }
      setMessages(prev => [...prev, assistantMsg])
    } catch (err) {
      const errMsg = {
        role: 'assistant',
        content: `I encountered an error: ${err.response?.data?.detail || 'Unable to reach the Copilot service. Please check that the backend is running.'}`,
        timestamp: new Date().toISOString(),
      }
      setMessages(prev => [...prev, errMsg])
      toast.error('Copilot request failed')
    } finally {
      setLoading(false)
    }
  }, [input, messages, loading, context, navigate])

  // ── Clear conversation ─────────────────────────────────────
  const clearConversation = async () => {
    setClearing(true)
    try {
      await copilotAPI.clearHistory()
    } catch {
      // Best-effort; clear locally regardless
    } finally {
      setMessages([welcomeMessage()])
      setClearing(false)
      toast.success('Conversation cleared')
    }
  }

  // ── Key handler: Enter to send, Shift+Enter for newline ────
  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  const isEmpty = messages.length === 0 || (messages.length === 1 && messages[0].role === 'assistant')

  return (
    <div className="flex flex-col h-[calc(100vh-3rem)] max-h-[900px]">
      {/* ── Header ─────────────────────────────────────────── */}
      <div className="page-header flex items-center justify-between mb-4 flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-brand-600/20 border border-brand-600/30 flex items-center justify-center">
            <Bot size={18} className="text-brand-400" />
          </div>
          <div>
            <h1 className="page-title flex items-center gap-2">
              AI Copilot
              <span className="text-xs font-sans font-normal px-2 py-0.5 rounded-full bg-brand-600/20 text-brand-400 border border-brand-600/30">
                <span className="live-dot mr-1.5" />
                Live
              </span>
            </h1>
            <p className="page-subtitle">
              Inventory-aware AI assistant — ask anything about your stock, alerts, and operations
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadContext}
            disabled={ctxLoading}
            className="btn-secondary text-xs"
            title="Refresh inventory context"
          >
            <RefreshCw size={13} className={ctxLoading ? 'animate-spin' : ''} />
            Sync Context
          </button>
          <button
            onClick={clearConversation}
            disabled={clearing}
            className="btn-secondary text-xs text-red-400 hover:text-red-300"
            title="Clear conversation"
          >
            {clearing ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
            Clear
          </button>
        </div>
      </div>

      {/* ── Context status bar ─────────────────────────────── */}
      {context && (
        <div className="flex items-center gap-3 mb-3 px-4 py-2.5 rounded-xl bg-surface-2 border border-surface-4 flex-shrink-0 flex-wrap">
          <span className="text-xs text-ink-muted font-medium uppercase tracking-wider">Context:</span>
          <ContextPill label="Products" value={context.total_products} color="blue" />
          <ContextPill label="Low Stock" value={context.low_stock_count} color="amber" />
          <ContextPill label="Expiring" value={context.expiring_soon_count} color="yellow" />
          <ContextPill label="Expired" value={context.expired_count} color="red" />
          <ContextPill label="Dead Stock" value={context.dead_stock_count} color="orange" />
          <ContextPill label="Pending Invoices" value={context.pending_invoices} color="purple" />
        </div>
      )}

      {/* ── Chat area ──────────────────────────────────────── */}
      <div className="flex-1 overflow-y-auto rounded-xl border border-surface-4 bg-surface-2 p-4 mb-3 min-h-0">
        {messages.map((msg, i) => (
          <MessageBubble key={i} message={msg} />
        ))}
        {loading && <TypingIndicator />}
        <div ref={bottomRef} />
      </div>

      {/* ── Quick prompts ───────────────────────────────────── */}
      {isEmpty && !loading && (
        <div className="mb-3 flex-shrink-0">
          <p className="text-xs text-ink-muted mb-2 font-medium uppercase tracking-wider">Quick starts</p>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
            {QUICK_PROMPTS.map(({ icon: Icon, label, text }) => (
              <button
                key={label}
                onClick={() => send(text)}
                className="flex items-center gap-2 px-3 py-2.5 rounded-xl bg-surface-2 border border-surface-4
                           hover:border-brand-600/40 hover:bg-brand-600/5 transition-all text-left group"
              >
                <Icon size={13} className="text-brand-400 flex-shrink-0" />
                <span className="text-xs text-ink-muted group-hover:text-ink transition-colors">{label}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* ── Input bar ──────────────────────────────────────── */}
      <div className="flex gap-2 flex-shrink-0">
        <div className="flex-1 relative">
          <textarea
            ref={inputRef}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask about stock levels, expiry alerts, dead stock, or anything inventory-related…"
            rows={1}
            disabled={loading}
            className="w-full bg-surface-3 border border-surface-4 text-ink placeholder-ink-muted rounded-xl
                       px-4 py-3 pr-12 focus:outline-none focus:ring-2 focus:ring-brand-600 focus:border-brand-600
                       resize-none transition-all text-sm leading-relaxed disabled:opacity-50"
            style={{ minHeight: '48px', maxHeight: '120px' }}
            onInput={e => {
              e.target.style.height = 'auto'
              e.target.style.height = Math.min(e.target.scrollHeight, 120) + 'px'
            }}
          />
          {input && (
            <button
              onClick={() => setInput('')}
              className="absolute right-12 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink transition-colors"
            >
              <X size={14} />
            </button>
          )}
        </div>
        <button
          onClick={() => send()}
          disabled={!input.trim() || loading}
          className="btn-primary px-4 self-end rounded-xl flex-shrink-0 disabled:opacity-40"
          style={{ height: '48px' }}
        >
          {loading
            ? <Loader2 size={16} className="animate-spin" />
            : <Send size={16} />
          }
        </button>
      </div>

      <p className="text-center text-[11px] text-ink-muted mt-2 flex-shrink-0">
        <Sparkles size={10} className="inline mr-1 text-brand-400" />
        Copilot has full access to your live inventory context. Responses may take a moment.
        Press <kbd className="font-mono bg-surface-4 px-1 rounded">Enter</kbd> to send.
      </p>
    </div>
  )
}

// ── Context pill chip ─────────────────────────────────────────
function ContextPill({ label, value, color }) {
  const colorMap = {
    blue:   'bg-blue-500/10 text-blue-400 border-blue-500/20',
    amber:  'bg-amber-500/10 text-amber-400 border-amber-500/20',
    yellow: 'bg-yellow-500/10 text-yellow-400 border-yellow-500/20',
    red:    'bg-red-500/10 text-red-400 border-red-500/20',
    orange: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
    purple: 'bg-purple-500/10 text-purple-400 border-purple-500/20',
  }
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border text-xs font-medium ${colorMap[color] || ''}`}>
      <span className="font-mono font-bold">{value ?? '—'}</span>
      <span className="opacity-70">{label}</span>
    </span>
  )
}

// ── Map backend intent → suggested navigation actions ─────────
function buildSuggestedActions(intent, navigate) {
  if (!intent) return []
  const map = {
    view_products:    [{ label: 'Open Products',    onClick: () => navigate('/products') }],
    view_expiry:      [{ label: 'View Expiry Alerts', onClick: () => navigate('/expiry') }],
    view_dead_stock:  [{ label: 'View Dead Stock',  onClick: () => navigate('/dead-stock') }],
    view_invoices:    [{ label: 'Open Invoices',    onClick: () => navigate('/invoices') }],
    view_reports:     [{ label: 'View Reports',     onClick: () => navigate('/reports') }],
    view_barcode:     [{ label: 'Open Barcode Scanner', onClick: () => navigate('/barcode') }],
    run_analysis:     [
      { label: 'View Expiry',    onClick: () => navigate('/expiry') },
      { label: 'View Dead Stock', onClick: () => navigate('/dead-stock') },
    ],
  }
  return map[intent] || []
}
