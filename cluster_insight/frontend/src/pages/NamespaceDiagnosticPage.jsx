import React, { useState, useEffect, useCallback } from 'react'
import {
  Activity, AlertTriangle, CheckCircle2, XCircle, Server,
  Container, RefreshCw, Cpu, MemoryStick, ChevronDown, ChevronUp,
  Zap, Brain, Bell, Database, Search, Stethoscope, ArrowLeft,
  Clock, Shield, FileText, ExternalLink, HardDrive
} from 'lucide-react'
import { api } from '../api'

function HealthBadge({ health }) {
  const config = {
    healthy: { bg: 'bg-emerald-500/20', text: 'text-emerald-400', border: 'border-emerald-500/30', label: 'HEALTHY', icon: CheckCircle2 },
    degraded: { bg: 'bg-yellow-500/20', text: 'text-yellow-400', border: 'border-yellow-500/30', label: 'DEGRADED', icon: AlertTriangle },
    warning: { bg: 'bg-orange-500/20', text: 'text-orange-400', border: 'border-orange-500/30', label: 'WARNING', icon: AlertTriangle },
    critical: { bg: 'bg-red-500/20', text: 'text-red-400', border: 'border-red-500/30', label: 'CRITICAL', icon: XCircle },
    unknown: { bg: 'bg-gray-500/20', text: 'text-gray-400', border: 'border-gray-500/30', label: 'UNKNOWN', icon: Search },
  }
  const c = config[health] || config.unknown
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
    <div className={`bg-gradient-to-br ${colors[color]} border rounded-xl p-4`}>
      <div className="flex items-center gap-2 mb-1">
        <Icon size={16} className="text-gray-400" />
        <span className="text-xs text-gray-400">{label}</span>
      </div>
      <div className="text-2xl font-bold text-gray-100">{value}</div>
      {subValue && <div className="text-xs text-gray-500 mt-0.5">{subValue}</div>}
    </div>
  )
}

function RemedyCard({ remedy, index, clusterId, onRemediated }) {
  const [expanded, setExpanded] = useState(false)
  const [actions, setActions] = useState(null)
  const [loadingActions, setLoadingActions] = useState(false)
  const [executing, setExecuting] = useState(null)
  const [result, setResult] = useState(null)
  const [confirmAction, setConfirmAction] = useState(null)

  const RISK_COLORS = {
    low: 'bg-emerald-600/80 hover:bg-emerald-500 border-emerald-500/30',
    medium: 'bg-yellow-600/80 hover:bg-yellow-500 border-yellow-500/30',
    high: 'bg-red-600/80 hover:bg-red-500 border-red-500/30',
  }

  const loadActions = async () => {
    if (actions || !remedy.resource_kind || !remedy.resource_name) return
    setLoadingActions(true)
    try {
      // Build a pseudo-incident to fetch actions
      const res = await api.executeRemediation('suggest', {
        resource_kind: remedy.resource_kind,
        resource_name: remedy.resource_name,
        namespace: remedy.namespace,
        severity: remedy.severity,
        title: remedy.title,
      }, clusterId).catch(() => null)
      // Fallback: build actions from remedy data
      const builtActions = []
      if (remedy.resource_kind === 'Pod') {
        builtActions.push({ action: 'delete_pod', label: 'Restart Pod', risk: 'low', params: { name: remedy.resource_name, namespace: remedy.namespace } })
      }
      if (remedy.resource_kind === 'Deployment') {
        builtActions.push({ action: 'restart_deployment', label: 'Rolling Restart', risk: 'medium', params: { name: remedy.resource_name, namespace: remedy.namespace } })
        builtActions.push({ action: 'scale_deployment', label: 'Scale to 1', risk: 'medium', params: { name: remedy.resource_name, namespace: remedy.namespace, replicas: 1 } })
      }
      if (remedy.resource_kind === 'PersistentVolumeClaim') {
        builtActions.push({ action: 'delete_pvc', label: 'Delete & Recreate PVC', risk: 'high', params: { name: remedy.resource_name, namespace: remedy.namespace } })
      }
      setActions(builtActions)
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

  return (
    <div className="bg-gray-800/50 border border-gray-700/50 rounded-lg overflow-hidden">
      <button
        onClick={handleExpand}
        className="w-full flex items-center justify-between px-4 py-3 hover:bg-gray-800/80 transition-colors"
      >
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center w-6 h-6 rounded-full bg-blue-500/20 text-blue-400 text-xs font-bold">
            {index + 1}
          </div>
          <SeverityBadge severity={remedy.severity} />
          <span className="font-medium text-gray-200 text-sm text-left">{remedy.title}</span>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-gray-500">
            {remedy.resource_kind}/{remedy.resource_name}
          </span>
          {expanded ? <ChevronUp size={16} className="text-gray-500" /> : <ChevronDown size={16} className="text-gray-500" />}
        </div>
      </button>
      {expanded && (
        <div className="px-4 pb-4 space-y-3 border-t border-gray-700/50 pt-3">
          <div>
            <h5 className="text-xs font-semibold text-gray-500 uppercase mb-1">Description</h5>
            <p className="text-sm text-gray-300">{remedy.description}</p>
          </div>
          {remedy.root_cause && (
            <div>
              <h5 className="text-xs font-semibold text-red-400/80 uppercase mb-1 flex items-center gap-1">
                <Search size={12} /> Root Cause Analysis
              </h5>
              <p className="text-sm text-gray-300 whitespace-pre-wrap bg-red-500/5 border border-red-500/10 rounded p-3">{remedy.root_cause}</p>
            </div>
          )}
          {remedy.recommended_fix && (
            <div>
              <h5 className="text-xs font-semibold text-emerald-400/80 uppercase mb-1 flex items-center gap-1">
                <Zap size={12} /> Recommended Fix
              </h5>
              <pre className="text-sm text-gray-300 whitespace-pre-wrap bg-emerald-500/5 border border-emerald-500/10 rounded p-3 font-mono text-xs">{remedy.recommended_fix}</pre>
            </div>
          )}
          {/* Quick Actions */}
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
              <div className="text-xs text-gray-500">No automated actions available.</div>
            ) : null}

            {result && (
              <div className={`mt-2 text-xs px-3 py-2 rounded-lg border ${result.success ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' : 'bg-red-500/10 border-red-500/30 text-red-400'}`}>
                {result.success ? `\u2713 ${result.message}` : `\u2717 ${result.error}`}
              </div>
            )}
          </div>

          <div className="flex items-center gap-4 text-xs text-gray-500">
            <span>Namespace: {remedy.namespace || 'N/A'}</span>
            <span className="px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 border border-blue-500/20">
              Status: {remedy.status}
            </span>
          </div>
        </div>
      )}
    </div>
  )
}

function DiagnosticReportPanel({ report, clusterId, onRemediated }) {
  if (!report) return null
  return (
    <div className="space-y-6">
      {/* Summary */}
      <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-200 flex items-center gap-2">
            <Brain size={20} className="text-purple-400" />
            Diagnostic Summary
          </h3>
          <HealthBadge health={report.overall_health} />
        </div>
        <div className="bg-gray-800/50 rounded-lg p-4 mb-4">
          <p className="text-gray-300 leading-relaxed">{report.summary}</p>
        </div>
        {report.recommendations?.length > 0 && (
          <div>
            <h4 className="text-sm font-semibold text-gray-400 uppercase tracking-wide mb-3">Recommendations</h4>
            <ul className="space-y-2">
              {report.recommendations.map((rec, i) => (
                <li key={i} className="flex items-start gap-2 text-sm text-gray-300">
                  <Zap size={14} className="text-yellow-400 mt-0.5 flex-shrink-0" />
                  <span>{rec}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex items-center gap-4 mt-4 text-xs text-gray-500">
          <span className="flex items-center gap-1"><Clock size={12} /> {new Date(report.created_at).toLocaleString()}</span>
          <span className="flex items-center gap-1"><FileText size={12} /> Report ID: {report.id?.slice(0, 8)}...</span>
        </div>
      </div>

      {/* Resource snapshot stats */}
      {report.resource_snapshot && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard icon={Container} label="Pods" value={`${report.resource_snapshot.running_pods || 0}/${report.resource_snapshot.total_pods || 0}`} subValue="Running" color="green" />
          <StatCard icon={XCircle} label="Failing" value={report.resource_snapshot.failing_pods || 0} color={report.resource_snapshot.failing_pods > 0 ? 'red' : 'green'} />
          <StatCard icon={Server} label="Deployments" value={report.resource_snapshot.total_deployments || 0} subValue={report.resource_snapshot.degraded_deployments > 0 ? `${report.resource_snapshot.degraded_deployments} degraded` : 'All healthy'} color={report.resource_snapshot.degraded_deployments > 0 ? 'yellow' : 'blue'} />
          <StatCard icon={HardDrive} label="PVCs" value={report.resource_snapshot.total_pvcs || 0} subValue={report.resource_snapshot.pending_pvcs > 0 ? `${report.resource_snapshot.pending_pvcs} pending` : 'All bound'} color={report.resource_snapshot.pending_pvcs > 0 ? 'yellow' : 'blue'} />
        </div>
      )}

      {/* Remedies */}
      {report.remedies?.length > 0 && (
        <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
          <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
            <Shield size={20} className="text-emerald-400" />
            RCA & Remedies
            <span className="ml-auto text-sm font-normal text-gray-500">{report.remedies.length} found</span>
          </h3>
          <div className="space-y-2">
            {report.remedies.map((remedy, i) => (
              <RemedyCard key={i} remedy={remedy} index={i} clusterId={clusterId} onRemediated={onRemediated} />
            ))}
          </div>
        </div>
      )}

      {report.remedies?.length === 0 && (
        <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5 text-center">
          <CheckCircle2 size={32} className="text-emerald-400 mx-auto mb-2" />
          <p className="text-gray-400">No issues found in this namespace. All resources are healthy.</p>
        </div>
      )}
    </div>
  )
}

function PastDiagnosticsList({ diagnostics, onSelect }) {
  if (!diagnostics?.length) return null
  return (
    <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
      <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
        <FileText size={20} className="text-blue-400" />
        Past Diagnostics
      </h3>
      <div className="space-y-2">
        {diagnostics.map((d) => (
          <button
            key={d.id}
            onClick={() => onSelect(d)}
            className="w-full flex items-center justify-between bg-gray-800/50 rounded-lg px-4 py-3 hover:bg-gray-800/80 transition-colors text-left"
          >
            <div className="flex items-center gap-3">
              <HealthBadge health={d.overall_health} />
              <div>
                <div className="text-sm text-gray-300">{d.remedies?.length || 0} remedies</div>
                <div className="text-xs text-gray-500">{new Date(d.created_at).toLocaleString()}</div>
              </div>
            </div>
            <ExternalLink size={14} className="text-gray-500" />
          </button>
        ))}
      </div>
    </div>
  )
}

export default function NamespaceDiagnosticPage({ clusterId, clusterName, onBack }) {
  const [namespaces, setNamespaces] = useState([])
  const [selectedNs, setSelectedNs] = useState('')
  const [nsDashboard, setNsDashboard] = useState(null)
  const [diagnosticReport, setDiagnosticReport] = useState(null)
  const [pastDiagnostics, setPastDiagnostics] = useState([])
  const [loading, setLoading] = useState(true)
  const [diagLoading, setDiagLoading] = useState(false)
  const [error, setError] = useState(null)

  // Load namespaces on mount
  useEffect(() => {
    async function load() {
      try {
        setLoading(true)
        const data = await api.listNamespaces(clusterId)
        setNamespaces(data.namespaces || [])
        if (data.namespaces?.length > 0) {
          setSelectedNs(data.namespaces[0])
        }
      } catch (e) {
        setError(e.message)
      } finally {
        setLoading(false)
      }
    }
    load()
  }, [])

  // Load namespace dashboard when selection changes
  useEffect(() => {
    if (!selectedNs) return
    async function loadNs() {
      try {
        const [dashboard, diagnostics] = await Promise.all([
          api.nsDashboard(selectedNs, clusterId),
          api.nsDiagnostics(selectedNs, 10),
        ])
        setNsDashboard(dashboard)
        setPastDiagnostics(diagnostics)
        setDiagnosticReport(null)
      } catch (e) {
        setError(e.message)
      }
    }
    loadNs()
  }, [selectedNs])

  const handleRunDiagnostic = async () => {
    if (!selectedNs) return
    setDiagLoading(true)
    setError(null)
    try {
      const report = await api.runDiagnostic(selectedNs, clusterId)
      setDiagnosticReport(report)
      // Refresh past diagnostics
      const diagnostics = await api.nsDiagnostics(selectedNs, 10)
      setPastDiagnostics(diagnostics)
    } catch (e) {
      setError(e.message)
    } finally {
      setDiagLoading(false)
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-center">
          <div className="w-16 h-16 border-4 border-blue-500/30 border-t-blue-500 rounded-full animate-spin mx-auto mb-4" />
          <h2 className="text-xl font-semibold text-gray-300">Loading Namespaces</h2>
          <p className="text-gray-500 mt-2">Fetching cluster data...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-gray-950">
      {/* Header */}
      <header className="border-b border-gray-800 bg-gray-900/80 backdrop-blur-sm sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <button
              onClick={onBack}
              className="flex items-center gap-1 px-3 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-sm text-gray-300 transition-colors"
            >
              <ArrowLeft size={16} />
              Back
            </button>
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 bg-gradient-to-br from-blue-500 to-purple-600 rounded-xl flex items-center justify-center">
                <Stethoscope size={22} className="text-white" />
              </div>
              <div>
                <h1 className="text-xl font-bold text-gray-100">Namespace Diagnostics</h1>
                <p className="text-xs text-gray-500">{clusterName || 'Cluster'}</p>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            {/* Namespace selector */}
            <select
              value={selectedNs}
              onChange={(e) => setSelectedNs(e.target.value)}
              className="bg-gray-800 border border-gray-700 text-gray-300 text-sm rounded-lg px-3 py-2 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              {namespaces.map(ns => (
                <option key={ns} value={ns}>{ns}</option>
              ))}
            </select>
            {/* Run Diagnostic button */}
            <button
              onClick={handleRunDiagnostic}
              disabled={diagLoading || !selectedNs}
              className="flex items-center gap-2 px-4 py-2 bg-gradient-to-r from-blue-600 to-purple-600 hover:from-blue-700 hover:to-purple-700 text-white rounded-lg text-sm font-medium transition-all disabled:opacity-50 shadow-lg shadow-blue-500/20"
            >
              {diagLoading ? (
                <>
                  <RefreshCw size={16} className="animate-spin" />
                  Running Diagnostic...
                </>
              ) : (
                <>
                  <Stethoscope size={16} />
                  Run Diagnostic
                </>
              )}
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-6 space-y-6">
        {error && (
          <div className="bg-red-500/10 border border-red-500/30 rounded-lg px-4 py-3 text-red-400 text-sm flex items-center gap-2">
            <AlertTriangle size={16} />
            {error}
            <button onClick={() => setError(null)} className="ml-auto text-red-400 hover:text-red-300">
              <XCircle size={16} />
            </button>
          </div>
        )}

        {/* Namespace stats overview */}
        {nsDashboard && !diagnosticReport && (
          <>
            <div className="flex items-center gap-3 mb-2">
              <h2 className="text-lg font-semibold text-gray-200">
                Namespace: <span className="text-blue-400">{selectedNs}</span>
              </h2>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <StatCard icon={Container} label="Pods" value={`${nsDashboard.stats.running_pods}/${nsDashboard.stats.total_pods}`} subValue="Running" color="green" />
              <StatCard icon={XCircle} label="Failing" value={nsDashboard.stats.failing_pods} color={nsDashboard.stats.failing_pods > 0 ? 'red' : 'green'} />
              <StatCard icon={Server} label="Deployments" value={nsDashboard.stats.total_deployments} subValue={nsDashboard.stats.degraded_deployments > 0 ? `${nsDashboard.stats.degraded_deployments} degraded` : 'All healthy'} color={nsDashboard.stats.degraded_deployments > 0 ? 'yellow' : 'blue'} />
              <StatCard icon={AlertTriangle} label="Incidents" value={nsDashboard.stats.open_incidents} color={nsDashboard.stats.open_incidents > 0 ? 'yellow' : 'green'} />
            </div>

            {/* Pods table */}
            {nsDashboard.pods?.length > 0 && (
              <div className="bg-gray-900/50 border border-gray-800 rounded-xl p-5">
                <h3 className="text-lg font-semibold text-gray-200 mb-4 flex items-center gap-2">
                  <Container size={20} className="text-blue-400" />
                  Pods
                </h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-gray-500 text-xs uppercase tracking-wide border-b border-gray-800">
                        <th className="pb-2 pr-4">Name</th>
                        <th className="pb-2 pr-4">Status</th>
                        <th className="pb-2 pr-4">Ready</th>
                        <th className="pb-2 pr-4">Restarts</th>
                        <th className="pb-2">Node</th>
                      </tr>
                    </thead>
                    <tbody>
                      {nsDashboard.pods.map((p, i) => (
                        <tr key={p.name || i} className="border-b border-gray-800/50">
                          <td className="py-2 pr-4 text-gray-300 font-medium">{p.name}</td>
                          <td className="py-2 pr-4">
                            <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                              p.status === 'Running' ? 'bg-emerald-500/20 text-emerald-400' :
                              p.status === 'Pending' ? 'bg-yellow-500/20 text-yellow-400' :
                              'bg-red-500/20 text-red-400'
                            }`}>{p.status}</span>
                          </td>
                          <td className="py-2 pr-4 text-gray-400">{p.ready}</td>
                          <td className="py-2 pr-4 text-gray-400">{p.restarts}</td>
                          <td className="py-2 text-gray-500">{p.node || '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Call to action */}
            <div className="bg-gradient-to-r from-blue-500/5 to-purple-500/5 border border-blue-500/20 rounded-xl p-8 text-center">
              <Stethoscope size={40} className="text-blue-400 mx-auto mb-3" />
              <h3 className="text-lg font-semibold text-gray-200 mb-2">Run a Diagnostic</h3>
              <p className="text-gray-400 text-sm mb-4 max-w-md mx-auto">
                Analyze all resources in the <span className="text-blue-400 font-medium">{selectedNs}</span> namespace
                to identify issues, perform root cause analysis, and get actionable remediation steps.
              </p>
              <button
                onClick={handleRunDiagnostic}
                disabled={diagLoading}
                className="inline-flex items-center gap-2 px-6 py-3 bg-gradient-to-r from-blue-600 to-purple-600 hover:from-blue-700 hover:to-purple-700 text-white rounded-lg font-medium transition-all disabled:opacity-50 shadow-lg shadow-blue-500/20"
              >
                {diagLoading ? (
                  <><RefreshCw size={18} className="animate-spin" /> Analyzing...</>
                ) : (
                  <><Stethoscope size={18} /> Run Diagnostic Now</>
                )}
              </button>
            </div>
          </>
        )}

        {/* Diagnostic Report */}
        {diagnosticReport && (
          <>
            <div className="flex items-center gap-3 mb-2">
              <h2 className="text-lg font-semibold text-gray-200">
                Diagnostic Report: <span className="text-blue-400">{selectedNs}</span>
              </h2>
              <button
                onClick={() => setDiagnosticReport(null)}
                className="text-xs text-gray-500 hover:text-gray-300 px-2 py-1 bg-gray-800 rounded"
              >
                View Dashboard
              </button>
            </div>
            <DiagnosticReportPanel report={diagnosticReport} clusterId={clusterId} onRemediated={handleRunDiagnostic} />
          </>
        )}

        {/* Past diagnostics */}
        <PastDiagnosticsList
          diagnostics={pastDiagnostics}
          onSelect={(d) => setDiagnosticReport(d)}
        />
      </main>

      <footer className="border-t border-gray-800 mt-12 py-6 text-center text-xs text-gray-600">
        ClusterInsight- AI-Powered Kubernetes Cluster Monitoring & Diagnostics
      </footer>
    </div>
  )
}
