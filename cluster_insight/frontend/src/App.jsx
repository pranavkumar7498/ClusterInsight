import React, { useState, useEffect, useCallback } from 'react'
import { Routes, Route, Navigate, useNavigate, useParams } from 'react-router-dom'
import {
  Activity, AlertTriangle, CheckCircle2, XCircle, Server,
  Container, HardDrive, RefreshCw, Cpu, MemoryStick, Clock,
  ChevronDown, ChevronUp, Zap, Brain, Bell, Database, Stethoscope, Settings,
  Download, LogOut, User, Search, Filter, Building2
} from 'lucide-react'
import NamespaceDiagnosticPage from './pages/NamespaceDiagnosticPage'
import ClustersPage from './pages/ClustersPage'
import LoginPage from './pages/LoginPage'
import NLQueryChat from './components/NLQueryChat'
import IncidentTimeline from './components/IncidentTimeline'
import { api } from './api'

const API_BASE = '/api'

function useDashboard(clusterId) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [lastRefresh, setLastRefresh] = useState(null)

  const fetchData = useCallback(async () => {
    if (!clusterId) return
    try {
      const token = localStorage.getItem('ci_token')
      const headers = token ? { 'Authorization': `Bearer ${token}` } : {}
      const res = await fetch(`${API_BASE}/dashboard?cluster_id=${clusterId}`, { headers })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const json = await res.json()
      setData(json)
      setError(null)
      setLastRefresh(new Date())
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [clusterId])

  useEffect(() => {
    if (!clusterId) return
    setLoading(true)
    setData(null)
    fetchData()
    const interval = setInterval(fetchData, 30000)
    return () => clearInterval(interval)
  }, [fetchData, clusterId])

  return { data, loading, error, refresh: fetchData, lastRefresh }
}

function HealthBadge({ health }) {
  const config = {
    healthy: { bg: 'bg-emerald-500/20', text: 'text-emerald-400', border: 'border-emerald-500/30', label: 'HEALTHY', icon: CheckCircle2 },
    degraded: { bg: 'bg-yellow-500/20', text: 'text-yellow-400', border: 'border-yellow-500/30', label: 'DEGRADED', icon: AlertTriangle },
    warning: { bg: 'bg-orange-500/20', text: 'text-orange-400', border: 'border-orange-500/30', label: 'WARNING', icon: AlertTriangle },
    critical: { bg: 'bg-red-500/20', text: 'text-red-400', border: 'border-red-500/30', label: 'CRITICAL', icon: XCircle },
  }
  const c = config[health] || config.healthy
  const Icon = c.icon
  return (
    <span className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-sm font-semibold ${c.bg} ${c.text} border ${c.border}`}>
      <Icon size={16} />
      {c.label}
    </span>
  )
}

function SeverityBadge({ severity }) {
  const config = {
    critical: { bg: 'bg-red-500/20', text: 'text-red-400', border: 'border-red-500/30' },
    warning: { bg: 'bg-yellow-500/20', text: 'text-yellow-400', border: 'border-yellow-500/30' },
    info: { bg: 'bg-blue-500/20', text: 'text-blue-400', border: 'border-blue-500/30' },
  }
  const c = config[severity] || config.info
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium ${c.bg} ${c.text} border ${c.border}`}>
      {severity?.toUpperCase()}
    </span>
  )
}

function StatCard({ icon: Icon, label, value, subValue, color = 'blue' }) {
  const colors = {
    blue: 'from-blue-500/10 to-blue-600/5 border-blue-500/20',
    green: 'from-emerald-500/10 to-emerald-600/5 border-emerald-500/20',
    red: 'from-red-500/10 to-red-600/5 border-red-500/20',
    yellow: 'from-yellow-500/10 to-yellow-600/5 border-yellow-500/20',
    purple: 'from-purple-500/10 to-purple-600/5 border-purple-500/20',
  }
  return (
    <div className={`bg-gradient-to-br ${colors[color]} border rounded-xl p-5`}>
      <div className="flex items-center gap-3 mb-2">
        <Icon size={20} className="text-gray-400" />
        <span className="text-sm text-gray-400">{label}</span>
      </div>
      <div className="text-3xl font-bold text-gray-100">{value}</div>
      {subValue && <div className="text-sm text-gray-500 mt-1">{subValue}</div>}
    </div>
  )
}

function NodeStatusPanel({ nodes }) {
  if (!nodes?.length) return null
  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
        <Server size={20} className="text-blue-400" />
        Node Status
      </h3>
      <div className="space-y-3">
        {nodes.map((node) => (
          <div key={node.name} className="flex items-center justify-between bg-gray-800/50 rounded-lg px-4 py-3">
            <div className="flex items-center gap-3">
              <div className={`w-2.5 h-2.5 rounded-full ${node.status === 'Ready' ? 'bg-emerald-400' : 'bg-red-400 animate-pulse-slow'}`} />
              <div>
                <div className="font-medium text-gray-200">{node.name}</div>
                <div className="text-xs text-gray-500">{node.roles?.join(', ') || 'worker'}</div>
              </div>
            </div>
            <div className="flex items-center gap-6 text-sm text-gray-400">
              <div className="flex items-center gap-1.5">
                <Cpu size={14} />
                <span>{node.cpu_capacity} CPU</span>
              </div>
              <div className="flex items-center gap-1.5">
                <MemoryStick size={14} />
                <span>{node.memory_capacity}</span>
              </div>
              <span className={`px-2 py-0.5 rounded text-xs font-medium ${node.status === 'Ready' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-red-500/20 text-red-400'}`}>
                {node.status}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function AISummaryPanel({ summary, recommendations }) {
  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
        <Brain size={20} className="text-purple-400" />
        AI Analysis
      </h3>
      <div className="bg-gray-800/50 rounded-lg p-4 mb-4">
        <p className="text-gray-300 leading-relaxed">{summary}</p>
      </div>
      {recommendations?.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-gray-400 uppercase tracking-wide mb-3">Recommendations</h4>
          <ul className="space-y-2">
            {recommendations.map((rec, i) => (
              <li key={i} className="flex items-start gap-2 text-sm text-gray-300">
                <Zap size={14} className="text-yellow-400 mt-0.5 flex-shrink-0" />
                <span>{rec}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function IncidentCard({ incident, clusterId, onRemediated }) {
  const [expanded, setExpanded] = useState(false)
  const [actions, setActions] = useState(null)
  const [loadingActions, setLoadingActions] = useState(false)
  const [executing, setExecuting] = useState(null)
  const [result, setResult] = useState(null)
  const [confirmAction, setConfirmAction] = useState(null)

  const loadActions = async () => {
    if (actions) return
    setLoadingActions(true)
    try {
      const res = await api.getIncidentActions(incident.id, clusterId)
      setActions(res.actions || [])
    } catch (e) {
      setActions([])
    } finally {
      setLoadingActions(false)
    }
  }

  const handleExpand = () => {
    const next = !expanded
    setExpanded(next)
    if (next) loadActions()
  }

  const executeAction = async (action) => {
    setConfirmAction(null)
    setExecuting(action.action)
    setResult(null)
    try {
      const res = await api.executeRemediation(action.action, action.params, clusterId)
      setResult(res.result)
      if (res.result?.success && onRemediated) {
        setTimeout(() => onRemediated(), 2000)
      }
    } catch (e) {
      setResult({ success: false, error: e.message })
    } finally {
      setExecuting(null)
    }
  }

  const RISK_COLORS = {
    low: 'bg-emerald-600/80 hover:bg-emerald-500 border-emerald-500/30',
    medium: 'bg-yellow-600/80 hover:bg-yellow-500 border-yellow-500/30',
    high: 'bg-red-600/80 hover:bg-red-500 border-red-500/30',
  }

  return (
    <div className="bg-gray-800/50 border border-gray-700/50 rounded-lg overflow-hidden">
      <button
        onClick={handleExpand}
        className="w-full flex items-center justify-between px-4 py-3 hover:bg-gray-800/80 transition-colors"
      >
        <div className="flex items-center gap-3">
          <SeverityBadge severity={incident.severity} />
          <span className="font-medium text-gray-200 text-sm text-left">{incident.title}</span>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-gray-500">
            {incident.resource_kind}/{incident.resource_name}
          </span>
          {expanded ? <ChevronUp size={16} className="text-gray-500" /> : <ChevronDown size={16} className="text-gray-500" />}
        </div>
      </button>
      {expanded && (
        <div className="px-4 pb-4 space-y-3 border-t border-gray-700/50 pt-3">
          <div>
            <h5 className="text-xs font-semibold text-gray-500 uppercase mb-1">Description</h5>
            <p className="text-sm text-gray-300">{incident.description || incident.ai_summary}</p>
          </div>
          {incident.ai_root_cause && (
            <div>
              <h5 className="text-xs font-semibold text-gray-500 uppercase mb-1">Root Cause</h5>
              <p className="text-sm text-gray-300 whitespace-pre-wrap">{incident.ai_root_cause}</p>
            </div>
          )}
          {incident.ai_recommendation && (
            <div>
              <h5 className="text-xs font-semibold text-gray-500 uppercase mb-1">Recommendation</h5>
              <pre className="text-sm text-gray-300 whitespace-pre-wrap bg-gray-900/50 rounded p-3 font-mono text-xs">{incident.ai_recommendation}</pre>
            </div>
          )}

          {/* Auto-Remediation Actions */}
          <div className="border-t border-gray-700/30 pt-3">
            <h5 className="text-xs font-semibold text-gray-500 uppercase mb-2 flex items-center gap-1">
              <Zap size={12} className="text-yellow-400" />
              Quick Actions
            </h5>
            {loadingActions ? (
              <div className="text-xs text-gray-500">Loading actions...</div>
            ) : actions && actions.length > 0 ? (
              <div className="space-y-2">
                {actions.map((action, i) => (
                  <div key={i} className="flex items-center gap-2">
                    {confirmAction === i ? (
                      <div className="flex items-center gap-2 bg-gray-900/60 border border-gray-700/50 rounded-lg px-3 py-2 flex-1">
                        <span className="text-xs text-yellow-400 flex-1">Confirm: {action.label}?</span>
                        <button onClick={() => executeAction(action)}
                          className="px-2 py-1 bg-red-600 hover:bg-red-500 text-white text-xs rounded font-medium">
                          Yes, Apply
                        </button>
                        <button onClick={() => setConfirmAction(null)}
                          className="px-2 py-1 bg-gray-700 hover:bg-gray-600 text-gray-300 text-xs rounded">
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        onClick={() => setConfirmAction(i)}
                        disabled={!!executing}
                        className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs text-white font-medium border transition-colors disabled:opacity-50 ${RISK_COLORS[action.risk] || RISK_COLORS.medium}`}
                      >
                        <Zap size={12} />
                        {executing === action.action ? 'Applying...' : action.label}
                        <span className="text-[10px] opacity-70">({action.risk} risk)</span>
                      </button>
                    )}
                  </div>
                ))}
              </div>
            ) : actions ? (
              <div className="text-xs text-gray-500">No automated actions available for this incident.</div>
            ) : null}

            {result && (
              <div className={`mt-2 text-xs px-3 py-2 rounded-lg border ${result.success ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' : 'bg-red-500/10 border-red-500/30 text-red-400'}`}>
                {result.success ? `\u2713 ${result.message}` : `\u2717 ${result.error}`}
              </div>
            )}
          </div>

          <div className="flex items-center gap-4 text-xs text-gray-500">
            <span>Namespace: {incident.namespace || 'N/A'}</span>
            <span>Status: {incident.status}</span>
          </div>
        </div>
      )}
    </div>
  )
}

function IncidentPanel({ incidents, clusterId, onRemediated }) {
  if (!incidents?.length) {
    return (
      <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
        <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
          <Bell size={20} className="text-yellow-400" />
          Active Incidents
        </h3>
        <p className="text-gray-500 text-sm">No active incidents detected.</p>
      </div>
    )
  }
  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
        <Bell size={20} className="text-yellow-400" />
        Active Incidents
        <span className="ml-auto text-sm font-normal text-gray-500">{incidents.length} total</span>
      </h3>
      <div className="space-y-2">
        {incidents.map((inc, i) => (
          <IncidentCard key={inc.id || i} incident={inc} clusterId={clusterId} onRemediated={onRemediated} />
        ))}
      </div>
    </div>
  )
}

function EventsPanel({ events }) {
  if (!events?.length) return null
  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
        <AlertTriangle size={20} className="text-orange-400" />
        Warning Events
      </h3>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 text-xs uppercase tracking-wide border-b border-gray-800">
              <th className="pb-2 pr-4">Resource</th>
              <th className="pb-2 pr-4">Reason</th>
              <th className="pb-2 pr-4">Message</th>
              <th className="pb-2">Count</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e, i) => (
              <tr key={e.uid || i} className="border-b border-gray-800/50">
                <td className="py-2 pr-4 text-gray-300 font-medium">{e.kind}/{e.name}</td>
                <td className="py-2 pr-4 text-yellow-400">{e.reason}</td>
                <td className="py-2 pr-4 text-gray-400 max-w-md truncate">{e.message}</td>
                <td className="py-2 text-gray-500">{e.count}x</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function LoadingScreen({ message }) {
  return (
    <div className="min-h-screen bg-gray-950 flex items-center justify-center">
      <div className="text-center">
        <div className="w-16 h-16 border-4 border-blue-500/30 border-t-blue-500 rounded-full animate-spin mx-auto mb-4" />
        <h2 className="text-xl font-semibold text-gray-300">{message || 'Loading...'}</h2>
        <p className="text-gray-500 mt-2">Collecting cluster telemetry...</p>
      </div>
    </div>
  )
}

function ErrorScreen({ message, onRetry, retryLabel }) {
  return (
    <div className="min-h-screen bg-gray-950 flex items-center justify-center">
      <div className="text-center">
        <XCircle size={48} className="text-red-400 mx-auto mb-4" />
        <h2 className="text-xl font-semibold text-gray-300">Error</h2>
        <p className="text-gray-500 mt-2">{message}</p>
        <button
          onClick={onRetry}
          className="mt-4 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors"
        >
          {retryLabel || 'Retry'}
        </button>
      </div>
    </div>
  )
}

// ---------- Auth helper ----------
function useAuth() {
  const [authenticated, setAuthenticated] = useState(!!localStorage.getItem('ci_token'))
  const [currentUser, setCurrentUser] = useState(() => {
    try { return JSON.parse(localStorage.getItem('ci_user') || '{}') } catch { return {} }
  })

  useEffect(() => {
    const onLogout = () => { setAuthenticated(false); setCurrentUser({}) }
    window.addEventListener('ci_logout', onLogout)
    return () => window.removeEventListener('ci_logout', onLogout)
  }, [])

  const login = (authData) => {
    setCurrentUser(authData.user || {})
    setAuthenticated(true)
  }

  const logout = () => {
    api.logout()
    setAuthenticated(false)
    setCurrentUser({})
  }

  return { authenticated, currentUser, login, logout }
}

// ---------- Cluster Monitor Page (reads :clusterName from URL) ----------
function ClusterMonitorPage({ currentUser, onLogout }) {
  const { clusterName } = useParams()
  const navigate = useNavigate()
  const [cluster, setCluster] = useState(null)
  const [clusterLoading, setClusterLoading] = useState(true)

  // Resolve cluster name → cluster object from API
  useEffect(() => {
    async function resolve() {
      setClusterLoading(true)
      try {
        const clusters = await api.listClusters()
        const found = (clusters || []).find(c => c.name === clusterName)
        if (found) {
          setCluster(found)
        } else {
          setCluster(null)
        }
      } catch (e) {
        console.error('Failed to resolve cluster:', e)
        setCluster(null)
      } finally {
        setClusterLoading(false)
      }
    }
    resolve()
  }, [clusterName])

  const { data, loading, error, refresh, lastRefresh } = useDashboard(cluster?.id)
  const [refreshing, setRefreshing] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [nsFilter, setNsFilter] = useState('')
  const [showTimeline, setShowTimeline] = useState(false)

  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      const token = localStorage.getItem('ci_token')
      await fetch(`${API_BASE}/analysis/trigger`, { method: 'POST', headers: token ? { 'Authorization': `Bearer ${token}` } : {} })
      await refresh()
    } finally {
      setRefreshing(false)
    }
  }

  const handleExport = async () => {
    setExporting(true)
    try {
      const [incidents, remedies, dashData] = await Promise.all([
        api.exportIncidents({ cluster_id: cluster.id }),
        api.getRemedies(cluster.id).catch(() => ({ remedies: [] })),
        api.dashboard(cluster.id).catch(() => null),
      ])
      const exportPayload = {
        export_timestamp: new Date().toISOString(),
        cluster_name: clusterName,
        cluster_id: cluster.id,
        cluster_health: dashData?.cluster_health || incidents?.cluster_health || 'unknown',
        ai_summary: dashData?.ai_summary || '',
        recommendations: dashData?.recommendations || incidents?.recommendations || [],
        nodes: dashData?.nodes || [],
        incidents: incidents?.live_incidents || [],
        stored_incidents: incidents?.stored_incidents || [],
        remedies: remedies?.remedies || [],
        warning_events: dashData?.warning_events || [],
      }
      const blob = new Blob([JSON.stringify(exportPayload, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `cluster_insight_${clusterName}_${new Date().toISOString().slice(0,10)}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      console.error('Export failed:', e)
    } finally {
      setExporting(false)
    }
  }

  // Loading states — don't render dashboard until data is available
  if (clusterLoading) return <LoadingScreen message="Resolving cluster..." />
  if (!cluster) {
    return (
      <ErrorScreen message={`Cluster "${clusterName}" not found`}
        onRetry={() => navigate('/clusters')} retryLabel="Back to Clusters" />
    )
  }
  if (loading) return <LoadingScreen message={`Connecting to ${cluster.name}...`} />
  if (error && !data) return <ErrorScreen message={error} onRetry={refresh} />
  if (!data) return <LoadingScreen message="Waiting for data..." />

  const h = data.cluster_health

  // Use all namespaces from the cluster snapshot (includes every namespace, not just those with incidents/events)
  const allNamespaces = data.all_namespaces || []

  // Apply namespace filter
  const matchNs = (ns) => {
    if (!nsFilter) return true
    return ns?.toLowerCase().includes(nsFilter.toLowerCase())
  }
  const filteredIncidents = (data.recent_incidents || []).filter(i => matchNs(i.namespace))
  const filteredEvents = (data.warning_events || []).filter(e => matchNs(e.namespace))

  // Filtered stat counts
  const filteredFailingPods = nsFilter
    ? filteredIncidents.filter(i => i.resource_kind === 'Pod').length
    : h.failing_pods
  const filteredOpenIncidents = nsFilter
    ? filteredIncidents.filter(i => i.status === 'open').length
    : h.open_incidents
  const filteredPvcIssues = nsFilter
    ? filteredEvents.filter(e => e.kind === 'PersistentVolumeClaim').length
    : (data.warning_events || []).filter(e => e.kind === 'PersistentVolumeClaim').length

  return (
    <div className="min-h-screen bg-gray-950">
      {/* Header */}
      <header className="border-b border-gray-800 bg-gray-900/80 backdrop-blur-sm sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-gradient-to-br from-blue-500 to-purple-600 rounded-xl flex items-center justify-center">
              <Activity size={22} className="text-white" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-gray-100">ClusterInsight</h1>
              <p className="text-xs text-gray-500">
                {cluster.name}
                {currentUser.tenant_name ? ` — ${currentUser.tenant_name}` : ''}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <HealthBadge health={h.health} />
            <div className="text-xs text-gray-500 flex items-center gap-1">
              <Clock size={12} />
              {lastRefresh?.toLocaleTimeString()}
            </div>
            <button onClick={() => navigate('/clusters')}
              className="flex items-center gap-2 px-3 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-sm text-gray-300 transition-colors">
              <Server size={14} /> Clusters
            </button>
            <button onClick={() => navigate(`/clusterinfo/monitor/${encodeURIComponent(clusterName)}/diagnostics`)}
              className="flex items-center gap-2 px-3 py-2 bg-gradient-to-r from-blue-600/80 to-purple-600/80 hover:from-blue-600 hover:to-purple-600 border border-blue-500/30 rounded-lg text-sm text-white transition-all shadow-lg shadow-blue-500/10">
              <Stethoscope size={14} /> Diagnostics
            </button>
            <button onClick={handleExport} disabled={exporting}
              className="flex items-center gap-2 px-3 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-sm text-gray-300 transition-colors disabled:opacity-50"
              title="Export incidents as JSON">
              <Download size={14} />
              {exporting ? '...' : 'Export'}
            </button>
            <button onClick={handleRefresh} disabled={refreshing}
              className="flex items-center gap-2 px-3 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-sm text-gray-300 transition-colors disabled:opacity-50">
              <RefreshCw size={14} className={refreshing ? 'animate-spin' : ''} />
              {refreshing ? '...' : 'Refresh'}
            </button>
            <div className="flex items-center gap-2 pl-2 border-l border-gray-700">
              <span className="text-xs text-gray-500 flex items-center gap-1">
                <User size={12} />{currentUser.display_name || currentUser.email || ''}
              </span>
              <button onClick={() => { onLogout(); navigate('/login') }}
                className="flex items-center gap-1 px-2 py-1.5 text-gray-500 hover:text-red-400 text-xs transition-colors"
                title="Logout">
                <LogOut size={14} />
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-7xl mx-auto px-6 py-6 space-y-6">
        {/* Namespace Filter Bar */}
        <div className="bg-gray-900/60 border border-gray-800 rounded-xl px-4 py-3 space-y-2">
          <div className="flex items-center gap-3">
            <Filter size={16} className="text-gray-500" />
            <select
              value={nsFilter}
              onChange={e => setNsFilter(e.target.value)}
              className="bg-gray-800/80 border border-gray-700/50 rounded-lg px-3 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500 min-w-[200px]"
            >
              <option value="">All Namespaces</option>
              {allNamespaces.map(ns => (
                <option key={ns} value={ns}>{ns}</option>
              ))}
            </select>
            <div className="relative flex-1">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
              <input type="text" placeholder="Search namespace..."
                value={nsFilter} onChange={e => setNsFilter(e.target.value)}
                className="w-full bg-gray-800/60 border border-gray-700/50 rounded-lg pl-9 pr-4 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:outline-none focus:border-blue-500" />
            </div>
            {nsFilter && (
              <button onClick={() => setNsFilter('')}
                className="text-xs text-gray-400 hover:text-white px-2 py-1 bg-gray-800 rounded-md border border-gray-700">
                Clear
              </button>
            )}
            <span className="text-xs text-gray-500 border-l border-gray-700 pl-3 whitespace-nowrap">{cluster.name}</span>
          </div>
          {nsFilter && (
            <div className="text-xs text-blue-400 pl-7">
              Filtering by: <span className="font-semibold">{nsFilter}</span>
              {' '} — showing {filteredIncidents.length} incident(s), {filteredEvents.length} event(s)
            </div>
          )}
        </div>

        {/* Stat Cards */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
          <StatCard icon={Server} label="Nodes" value={`${h.healthy_nodes}/${h.total_nodes}`} subValue="Healthy" color="blue" />
          <StatCard icon={Container} label="Pods" value={`${h.running_pods}/${h.total_pods}`} subValue="Running" color="green" />
          <StatCard icon={XCircle} label="Failing Pods" value={filteredFailingPods} color={filteredFailingPods > 0 ? 'red' : 'green'} />
          <StatCard icon={AlertTriangle} label="Incidents" value={filteredOpenIncidents} color={filteredOpenIncidents > 0 ? 'yellow' : 'green'} />
          <StatCard icon={Database} label="PVCs" value={filteredPvcIssues} subValue="Issues" color="purple" />
        </div>

        <AISummaryPanel summary={data.ai_summary} recommendations={data.recommendations} />

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <IncidentPanel incidents={filteredIncidents} clusterId={cluster.id} onRemediated={refresh} />
          <NodeStatusPanel nodes={data.nodes} />
        </div>

        {showTimeline && <IncidentTimeline clusterId={cluster.id} />}
        <button
          onClick={() => setShowTimeline(v => !v)}
          className="w-full flex items-center justify-center gap-2 py-2 text-xs text-gray-400 hover:text-gray-200 bg-gray-900/30 border border-gray-800 rounded-lg transition-colors"
        >
          <Clock size={14} />
          {showTimeline ? 'Hide Incident Timeline' : 'Show Incident Timeline'}
          {showTimeline ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>

        <EventsPanel events={filteredEvents} />
      </main>

      <NLQueryChat clusterId={cluster.id} />

      <footer className="border-t border-gray-800 mt-12 py-6 text-center text-xs text-gray-600">
        ClusterInsight — AI-Powered Kubernetes Cluster Monitoring & Diagnostics
      </footer>
    </div>
  )
}

// ---------- Cluster Diagnostics Page wrapper ----------
function ClusterDiagnosticsPage() {
  const { clusterName } = useParams()
  const navigate = useNavigate()
  const [cluster, setCluster] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function resolve() {
      try {
        const clusters = await api.listClusters()
        const found = (clusters || []).find(c => c.name === clusterName)
        setCluster(found || null)
      } catch (e) { setCluster(null) }
      finally { setLoading(false) }
    }
    resolve()
  }, [clusterName])

  if (loading) return <LoadingScreen message="Loading..." />
  if (!cluster) return <ErrorScreen message="Cluster not found" onRetry={() => navigate('/clusters')} retryLabel="Back" />

  return (
    <NamespaceDiagnosticPage
      clusterId={cluster.id}
      clusterName={cluster.name}
      onBack={() => navigate(`/clusterinfo/monitor/${encodeURIComponent(clusterName)}`)}
    />
  )
}

// ---------- Clusters Page wrapper (with navigation) ----------
function ClustersPageWrapper({ currentUser, onLogout }) {
  const navigate = useNavigate()
  return (
    <ClustersPage
      onSelectCluster={(cluster) => navigate(`/clusterinfo/monitor/${encodeURIComponent(cluster.name)}`)}
      tenantName={currentUser.tenant_name || ''}
      onLogout={() => { onLogout(); navigate('/login') }}
    />
  )
}

// ---------- Main App with Routes ----------
export default function App() {
  const { authenticated, currentUser, login, logout } = useAuth()
  const navigate = useNavigate()

  const handleLogin = (authData) => {
    login(authData)
    navigate('/clusters')
  }

  if (!authenticated) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage onLogin={handleLogin} />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    )
  }

  return (
    <Routes>
      <Route path="/clusters" element={<ClustersPageWrapper currentUser={currentUser} onLogout={logout} />} />
      <Route path="/clusterinfo/monitor/:clusterName" element={<ClusterMonitorPage currentUser={currentUser} onLogout={logout} />} />
      <Route path="/clusterinfo/monitor/:clusterName/diagnostics" element={<ClusterDiagnosticsPage />} />
      <Route path="/login" element={<Navigate to="/clusters" replace />} />
      <Route path="*" element={<Navigate to="/clusters" replace />} />
    </Routes>
  )
}
