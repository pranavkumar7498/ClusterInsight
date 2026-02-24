import React, { useState, useRef, useEffect } from 'react'
import { MessageCircle, Send, X, Bot, User, Loader2, Server, AlertTriangle, Database, HardDrive, ChevronDown, ChevronUp } from 'lucide-react'
import { api } from '../api'

function ResultCard({ result, type }) {
  if (type === 'pods') {
    return (
      <div className="flex items-center justify-between bg-gray-800/60 rounded px-3 py-2 text-xs">
        <div className="flex items-center gap-2">
          <div className={`w-2 h-2 rounded-full ${result.status === 'Running' ? 'bg-emerald-400' : result.is_crashlooping ? 'bg-red-400 animate-pulse' : 'bg-yellow-400'}`} />
          <span className="text-gray-200 font-medium">{result.name}</span>
        </div>
        <div className="flex items-center gap-3 text-gray-400">
          <span>{result.namespace}</span>
          <span className={result.status === 'Running' ? 'text-emerald-400' : 'text-red-400'}>{result.status}</span>
          {result.restarts > 0 && <span className="text-yellow-400">{result.restarts}↻</span>}
        </div>
      </div>
    )
  }
  if (type === 'nodes') {
    return (
      <div className="flex items-center justify-between bg-gray-800/60 rounded px-3 py-2 text-xs">
        <div className="flex items-center gap-2">
          <Server size={12} className="text-blue-400" />
          <span className="text-gray-200 font-medium">{result.name}</span>
        </div>
        <div className="flex items-center gap-3 text-gray-400">
          <span>{(result.roles || []).join(', ')}</span>
          <span className={result.status === 'Ready' ? 'text-emerald-400' : 'text-red-400'}>{result.status}</span>
        </div>
      </div>
    )
  }
  if (type === 'events') {
    return (
      <div className="bg-gray-800/60 rounded px-3 py-2 text-xs">
        <div className="flex items-center gap-2 mb-1">
          <AlertTriangle size={12} className="text-yellow-400" />
          <span className="text-yellow-400 font-medium">{result.reason}</span>
          <span className="text-gray-500">{result.kind}/{result.name}</span>
          <span className="text-gray-600 ml-auto">{result.count}x</span>
        </div>
        <div className="text-gray-400 truncate">{result.message}</div>
      </div>
    )
  }
  if (type === 'incidents' || type === 'rca' || type === 'analysis') {
    return (
      <div className="bg-gray-800/60 rounded px-3 py-2 text-xs space-y-1">
        <div className="flex items-center gap-2">
          <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${result.severity === 'critical' ? 'bg-red-500/20 text-red-400' : 'bg-yellow-500/20 text-yellow-400'}`}>
            {(result.severity || '').toUpperCase()}
          </span>
          <span className="text-gray-200 font-medium">{result.title}</span>
        </div>
        {result.root_cause && <div className="text-gray-400"><span className="text-gray-500">RCA:</span> {result.root_cause}</div>}
        {result.recommendation && <div className="text-blue-400/80"><span className="text-gray-500">Fix:</span> {result.recommendation.slice(0, 200)}</div>}
      </div>
    )
  }
  if (type === 'namespaces') {
    return (
      <span className="inline-block bg-gray-800/60 rounded px-2 py-1 text-xs text-gray-300 mr-1 mb-1">{result}</span>
    )
  }
  // Generic
  return (
    <div className="bg-gray-800/60 rounded px-3 py-2 text-xs text-gray-300">
      <pre className="whitespace-pre-wrap">{JSON.stringify(result, null, 2)}</pre>
    </div>
  )
}

function ChatMessage({ msg }) {
  const [expanded, setExpanded] = useState(false)
  const hasResults = msg.results && msg.results.length > 0
  const showToggle = hasResults && msg.results.length > 5

  return (
    <div className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
      {msg.role === 'assistant' && (
        <div className="w-7 h-7 rounded-lg bg-purple-500/20 border border-purple-500/30 flex items-center justify-center flex-shrink-0 mt-1">
          <Bot size={14} className="text-purple-400" />
        </div>
      )}
      <div className={`max-w-[85%] rounded-xl px-4 py-3 ${msg.role === 'user' ? 'bg-blue-600/30 border border-blue-500/30 text-blue-100' : 'bg-gray-800/80 border border-gray-700/50 text-gray-200'}`}>
        {msg.title && <div className="text-xs font-semibold text-gray-400 mb-1">{msg.title}</div>}
        <div className="text-sm whitespace-pre-wrap leading-relaxed">{msg.text}</div>
        {hasResults && (
          <div className="mt-2 space-y-1">
            {(expanded ? msg.results : msg.results.slice(0, 5)).map((r, i) => (
              <ResultCard key={i} result={r} type={msg.resultType} />
            ))}
            {showToggle && (
              <button onClick={() => setExpanded(!expanded)}
                className="text-xs text-blue-400 hover:text-blue-300 flex items-center gap-1 mt-1">
                {expanded ? <><ChevronUp size={12} /> Show less</> : <><ChevronDown size={12} /> Show all {msg.results.length} results</>}
              </button>
            )}
          </div>
        )}
        {msg.count !== undefined && msg.count > 0 && (
          <div className="text-[10px] text-gray-500 mt-2">{msg.count} result(s)</div>
        )}
      </div>
      {msg.role === 'user' && (
        <div className="w-7 h-7 rounded-lg bg-blue-500/20 border border-blue-500/30 flex items-center justify-center flex-shrink-0 mt-1">
          <User size={14} className="text-blue-400" />
        </div>
      )}
    </div>
  )
}

export default function NLQueryChat({ clusterId }) {
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState([
    { role: 'assistant', text: 'Ask me anything about your cluster. Try:\n• "Show crashlooping pods"\n• "Why is my deployment failing?"\n• "What are the pending PVCs?"\n• "Show cluster health"', title: 'ClusterInsight AI' }
  ])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const messagesEndRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    if (open) inputRef.current?.focus()
  }, [open])

  const handleSend = async () => {
    const q = input.trim()
    if (!q || loading) return
    setInput('')
    setMessages(prev => [...prev, { role: 'user', text: q }])
    setLoading(true)
    try {
      const res = await api.nlQuery(q, clusterId)
      setMessages(prev => [...prev, {
        role: 'assistant',
        text: res.answer || 'No results found.',
        title: res.title,
        results: res.results,
        resultType: res.result_type,
        count: res.count,
      }])
    } catch (e) {
      setMessages(prev => [...prev, { role: 'assistant', text: `Error: ${e.message}` }])
    } finally {
      setLoading(false)
    }
  }

  if (!open) {
    return (
      <button onClick={() => setOpen(true)}
        className="fixed bottom-6 right-6 z-50 w-14 h-14 bg-gradient-to-br from-purple-600 to-blue-600 hover:from-purple-500 hover:to-blue-500 rounded-full shadow-2xl shadow-purple-500/30 flex items-center justify-center transition-all hover:scale-110"
        title="Ask AI about your cluster">
        <MessageCircle size={24} className="text-white" />
      </button>
    )
  }

  return (
    <div className="fixed bottom-6 right-6 z-50 w-[440px] h-[600px] bg-gray-900 border border-gray-700/80 rounded-2xl shadow-2xl shadow-black/50 flex flex-col overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 bg-gradient-to-r from-purple-600/20 to-blue-600/20 border-b border-gray-700/50">
        <div className="flex items-center gap-2">
          <Bot size={18} className="text-purple-400" />
          <span className="font-semibold text-gray-200 text-sm">Cluster AI Assistant</span>
        </div>
        <button onClick={() => setOpen(false)} className="text-gray-400 hover:text-white transition-colors">
          <X size={18} />
        </button>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.map((msg, i) => (
          <ChatMessage key={i} msg={msg} />
        ))}
        {loading && (
          <div className="flex gap-3">
            <div className="w-7 h-7 rounded-lg bg-purple-500/20 border border-purple-500/30 flex items-center justify-center flex-shrink-0">
              <Loader2 size={14} className="text-purple-400 animate-spin" />
            </div>
            <div className="bg-gray-800/80 border border-gray-700/50 rounded-xl px-4 py-3 text-sm text-gray-400">
              Analyzing cluster data...
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input */}
      <div className="px-4 py-3 border-t border-gray-700/50 bg-gray-900/80">
        <div className="flex items-center gap-2">
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSend()}
            placeholder="Ask about your cluster..."
            className="flex-1 bg-gray-800/60 border border-gray-700/50 rounded-lg px-3 py-2 text-sm text-gray-200 placeholder-gray-500 focus:outline-none focus:border-purple-500/50"
            disabled={loading}
          />
          <button onClick={handleSend} disabled={loading || !input.trim()}
            className="w-9 h-9 bg-purple-600 hover:bg-purple-500 disabled:bg-gray-700 rounded-lg flex items-center justify-center transition-colors">
            <Send size={16} className="text-white" />
          </button>
        </div>
      </div>
    </div>
  )
}
