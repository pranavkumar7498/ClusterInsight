import React, { useState, useEffect } from 'react'
import { Clock, AlertTriangle, XCircle, HardDrive, ChevronDown, ChevronUp, GitBranch, Zap } from 'lucide-react'
import { api } from '../api'

const TYPE_CONFIG = {
  event: { color: 'yellow', icon: AlertTriangle, label: 'Event' },
  incident: { color: 'red', icon: XCircle, label: 'Incident' },
  pod_state: { color: 'orange', icon: Zap, label: 'Pod' },
  pvc_state: { color: 'purple', icon: HardDrive, label: 'PVC' },
}

const SEVERITY_COLORS = {
  critical: 'bg-red-500/20 text-red-400 border-red-500/30',
  warning: 'bg-yellow-500/20 text-yellow-400 border-yellow-500/30',
  info: 'bg-blue-500/20 text-blue-400 border-blue-500/30',
}

function TimelineEntry({ entry, isLast }) {
  const [expanded, setExpanded] = useState(false)
  const cfg = TYPE_CONFIG[entry.type] || TYPE_CONFIG.event
  const Icon = cfg.icon
  const sevClass = SEVERITY_COLORS[entry.severity] || SEVERITY_COLORS.warning

  const time = entry.timestamp ? new Date(entry.timestamp).toLocaleTimeString() : ''

  return (
    <div className="flex gap-3 group">
      {/* Timeline line + dot */}
      <div className="flex flex-col items-center">
        <div className={`w-8 h-8 rounded-full border flex items-center justify-center flex-shrink-0 ${sevClass}`}>
          <Icon size={14} />
        </div>
        {!isLast && <div className="w-px flex-1 bg-gray-700/60 min-h-[20px]" />}
      </div>

      {/* Content */}
      <div className="flex-1 pb-4 min-w-0">
        <button onClick={() => setExpanded(!expanded)}
          className="w-full text-left bg-gray-800/40 hover:bg-gray-800/70 border border-gray-700/40 rounded-lg px-4 py-2.5 transition-colors">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0 flex-1">
              <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold border ${sevClass}`}>
                {cfg.label}
              </span>
              <span className="text-sm font-medium text-gray-200 truncate">{entry.title}</span>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0">
              {entry.count > 1 && (
                <span className="text-[10px] bg-gray-700/60 text-gray-400 px-1.5 py-0.5 rounded">{entry.count}x</span>
              )}
              <span className="text-[10px] text-gray-500">{time}</span>
              {expanded ? <ChevronUp size={12} className="text-gray-500" /> : <ChevronDown size={12} className="text-gray-500" />}
            </div>
          </div>
          <div className="text-xs text-gray-400 mt-1">
            <span className="text-gray-500">{entry.resource}</span>
            {entry.namespace && <span className="text-gray-600 ml-2">ns: {entry.namespace}</span>}
          </div>
        </button>

        {expanded && (
          <div className="mt-2 ml-1 bg-gray-900/60 border border-gray-700/40 rounded-lg px-4 py-3 space-y-2">
            <div className="text-sm text-gray-300 whitespace-pre-wrap">{entry.detail}</div>
            {entry.recommendation && (
              <div className="text-xs text-blue-400/80 bg-blue-500/5 border border-blue-500/10 rounded p-2">
                <span className="font-semibold text-blue-400">Fix: </span>
                <span className="whitespace-pre-wrap">{entry.recommendation}</span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function CascadeChain({ name, entries }) {
  const [expanded, setExpanded] = useState(true)
  const hasCritical = entries.some(e => e.severity === 'critical')
  const hasIncident = entries.some(e => e.type === 'incident')

  return (
    <div className={`bg-gray-900/40 border rounded-xl p-4 ${hasCritical ? 'border-red-500/20' : hasIncident ? 'border-yellow-500/20' : 'border-gray-700/40'}`}>
      <button onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <GitBranch size={14} className={hasCritical ? 'text-red-400' : 'text-yellow-400'} />
          <span className="text-sm font-semibold text-gray-200">{name}</span>
          <span className="text-xs text-gray-500">{entries.length} event(s)</span>
        </div>
        {expanded ? <ChevronUp size={14} className="text-gray-500" /> : <ChevronDown size={14} className="text-gray-500" />}
      </button>
      {expanded && (
        <div>
          {entries.map((entry, i) => (
            <TimelineEntry key={i} entry={entry} isLast={i === entries.length - 1} />
          ))}
        </div>
      )}
    </div>
  )
}

export default function IncidentTimeline({ clusterId }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [view, setView] = useState('chains') // 'chains' or 'timeline'

  useEffect(() => {
    if (!clusterId) return
    setLoading(true)
    api.getTimeline(clusterId)
      .then(d => { setData(d); setError(null) })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [clusterId])

  if (loading) {
    return (
      <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
        <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
          <Clock size={20} className="text-blue-400" />
          Incident Timeline
        </h3>
        <div className="flex items-center gap-2 text-gray-500 text-sm">
          <div className="w-4 h-4 border-2 border-blue-500/30 border-t-blue-500 rounded-full animate-spin" />
          Loading timeline...
        </div>
      </div>
    )
  }

  if (error || !data) {
    return (
      <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
        <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
          <Clock size={20} className="text-blue-400" />
          Incident Timeline
        </h3>
        <p className="text-gray-500 text-sm">{error || 'No timeline data available.'}</p>
      </div>
    )
  }

  const { timeline, chains, total_entries, total_chains } = data

  if (total_entries === 0) {
    return (
      <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
        <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
          <Clock size={20} className="text-blue-400" />
          Incident Timeline
        </h3>
        <p className="text-gray-500 text-sm">No events or incidents to display. Cluster is clean!</p>
      </div>
    )
  }

  // Sort chains by severity (critical first)
  const sortedChainKeys = Object.keys(chains).sort((a, b) => {
    const aHasCritical = chains[a].some(e => e.severity === 'critical')
    const bHasCritical = chains[b].some(e => e.severity === 'critical')
    if (aHasCritical && !bHasCritical) return -1
    if (!aHasCritical && bHasCritical) return 1
    return chains[b].length - chains[a].length
  })

  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-lg font-semibold text-gray-200 flex items-center gap-2">
          <Clock size={20} className="text-blue-400" />
          Incident Timeline
          <span className="text-xs font-normal text-gray-500 ml-2">{total_entries} events, {total_chains} chains</span>
        </h3>
        <div className="flex bg-gray-800/60 rounded-lg p-0.5 border border-gray-700/50">
          <button onClick={() => setView('chains')}
            className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${view === 'chains' ? 'bg-blue-600/30 text-blue-300' : 'text-gray-400 hover:text-gray-200'}`}>
            Cascade Chains
          </button>
          <button onClick={() => setView('timeline')}
            className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${view === 'timeline' ? 'bg-blue-600/30 text-blue-300' : 'text-gray-400 hover:text-gray-200'}`}>
            Timeline
          </button>
        </div>
      </div>

      {view === 'chains' ? (
        <div className="space-y-3">
          {sortedChainKeys.map(key => (
            <CascadeChain key={key} name={key} entries={chains[key]} />
          ))}
        </div>
      ) : (
        <div>
          {timeline.map((entry, i) => (
            <TimelineEntry key={i} entry={entry} isLast={i === timeline.length - 1} />
          ))}
        </div>
      )}
    </div>
  )
}
