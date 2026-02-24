import { useState, useEffect } from 'react'
import { api } from '../api'
import {
  Server, Plus, Trash2, Wifi, WifiOff, RefreshCw, Eye, EyeOff,
  Key, FileText, ArrowRight, CheckCircle2, AlertTriangle, X, Search, LogOut
} from 'lucide-react'

export default function ClustersPage({ onSelectCluster, tenantName, onLogout }) {
  const [clusters, setClusters] = useState([])
  const [loading, setLoading] = useState(true)
  const [showAdd, setShowAdd] = useState(false)

  useEffect(() => { loadClusters() }, [])

  async function loadClusters() {
    setLoading(true)
    try {
      const data = await api.listClusters()
      setClusters(data || [])
    } catch (e) {
      console.error('Failed to load clusters:', e)
    } finally {
      setLoading(false)
    }
  }

  async function handleDelete(id) {
    if (!confirm('Delete this cluster?')) return
    await api.deleteCluster(id)
    loadClusters()
  }

  async function handleTest(id) {
    const result = await api.testCluster(id)
    setClusters(prev => prev.map(c => c.id === id ? { ...c, _testResult: result } : c))
  }

  return (
    <div className="min-h-screen bg-gray-950">
      <div className="max-w-4xl mx-auto py-10 px-6">
        {/* Header */}
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-2xl font-bold text-white flex items-center gap-3">
              <Server size={28} className="text-blue-400" />
              Your Clusters
            </h1>
            <p className="text-gray-500 text-sm mt-1">
              {tenantName ? `Organization: ${tenantName}` : 'Manage your Kubernetes clusters'}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button onClick={() => setShowAdd(true)}
              className="flex items-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg font-medium transition-colors">
              <Plus size={16} /> Add Cluster
            </button>
            {onLogout && (
              <button onClick={onLogout}
                className="flex items-center gap-2 px-3 py-2.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-gray-400 hover:text-red-400 rounded-lg text-sm transition-colors"
                title="Logout">
                <LogOut size={16} />
              </button>
            )}
          </div>
        </div>

        {/* Cluster list */}
        {loading ? (
          <div className="text-center py-20 text-gray-500"><RefreshCw size={24} className="animate-spin mx-auto mb-3" />Loading...</div>
        ) : clusters.length === 0 ? (
          <div className="text-center py-20 border-2 border-dashed border-gray-800 rounded-2xl">
            <Server size={48} className="text-gray-700 mx-auto mb-4" />
            <p className="text-gray-400 text-lg mb-2">No clusters yet</p>
            <p className="text-gray-600 text-sm mb-6">Add your first Kubernetes cluster to get started</p>
            <button onClick={() => setShowAdd(true)}
              className="px-5 py-2.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg font-medium transition-colors inline-flex items-center gap-2">
              <Plus size={16} /> Add Cluster
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            {clusters.map(c => (
              <div key={c.id} className="bg-gray-900 border border-gray-800 rounded-xl p-5 hover:border-gray-700 transition-colors">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-4">
                    <div className="w-10 h-10 bg-blue-500/10 rounded-lg flex items-center justify-center">
                      <Server size={20} className="text-blue-400" />
                    </div>
                    <div>
                      <h3 className="text-white font-semibold">{c.name}</h3>
                      <p className="text-gray-500 text-xs font-mono">{c.api_server || 'kubeconfig'}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className={`text-xs px-2 py-1 rounded-full ${c.has_token || c.has_kubeconfig ? 'bg-green-900/30 text-green-400' : 'bg-yellow-900/30 text-yellow-400'}`}>
                      {c.connection_type === 'kubeconfig' ? 'Kubeconfig' : 'Token'}
                    </span>
                    {c.namespace_filter && (
                      <span className="text-xs px-2 py-1 rounded-full bg-purple-900/30 text-purple-400">
                        {c.namespace_filter.split(',').length} ns
                      </span>
                    )}
                    <button onClick={() => handleTest(c.id)}
                      className="p-2 text-gray-500 hover:text-blue-400 transition-colors" title="Test connection">
                      <Wifi size={16} />
                    </button>
                    <button onClick={() => handleDelete(c.id)}
                      className="p-2 text-gray-500 hover:text-red-400 transition-colors" title="Delete">
                      <Trash2 size={16} />
                    </button>
                    <button onClick={() => onSelectCluster(c)}
                      className="flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm rounded-lg transition-colors ml-2">
                      Monitor <ArrowRight size={14} />
                    </button>
                  </div>
                </div>
                {c._testResult && (
                  <div className={`mt-3 rounded-lg p-3 text-sm border ${c._testResult.status === 'connected' ? 'bg-green-900/20 border-green-800' : 'bg-red-900/20 border-red-800'}`}>
                    <div className="flex items-center gap-2">
                      {c._testResult.status === 'connected' ? (
                        <><CheckCircle2 size={14} className="text-green-400" /><span className="text-green-300">Connected — {c._testResult.namespaces?.length || 0} namespaces</span></>
                      ) : (
                        <><WifiOff size={14} className="text-red-400" /><span className="text-red-300">Failed: {c._testResult.detail}</span></>
                      )}
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add Cluster Modal */}
      {showAdd && (
        <AddClusterModal
          onClose={() => setShowAdd(false)}
          onAdded={(cluster) => { loadClusters(); setShowAdd(false) }}
        />
      )}
    </div>
  )
}


function AddClusterModal({ onClose, onAdded }) {
  const [step, setStep] = useState(1) // 1: info, 2: auth
  const [name, setName] = useState('')
  const [apiServer, setApiServer] = useState('')
  const [nsInput, setNsInput] = useState('')
  const [namespaces, setNamespaces] = useState([])
  const [watchAll, setWatchAll] = useState(true)
  const [testing, setTesting] = useState(false)
  const [reachResult, setReachResult] = useState(null)

  // Step 2
  const [connType, setConnType] = useState('token')
  const [bearerToken, setBearerToken] = useState('')
  const [kubeconfigData, setKubeconfigData] = useState('')
  const [skipTls, setSkipTls] = useState(true)
  const [showToken, setShowToken] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [testResult, setTestResult] = useState(null)

  const handleTestReachability = async () => {
    if (!apiServer) return
    setTesting(true)
    setReachResult(null)
    try {
      const server = apiServer.startsWith('http') ? apiServer : `https://${apiServer}`
      const result = await api.testReachability(server)
      setReachResult(result)
    } catch (e) {
      setReachResult({ status: 'unreachable', detail: e.message })
    } finally {
      setTesting(false)
    }
  }

  const addNs = (val) => {
    if (!val.trim()) return
    setNamespaces(prev => [...new Set([...prev, val.trim()])])
    setNsInput('')
  }

  const handleSave = async () => {
    setSaving(true)
    setError('')
    setTestResult(null)
    try {
      const server = apiServer.startsWith('http') ? apiServer : `https://${apiServer}`
      const payload = {
        name, api_server: server, connection_type: connType,
        skip_tls_verify: skipTls,
        watch_all_namespaces: watchAll,
        namespace_filter: watchAll ? '' : namespaces.join(','),
      }
      if (connType === 'token') payload.bearer_token = bearerToken
      else payload.kubeconfig_data = kubeconfigData

      const result = await api.addCluster(payload)
      if (result.connection_test) {
        setTestResult(result.connection_test)
        if (result.connection_test.status === 'connected') {
          setTimeout(() => onAdded(result.cluster), 1200)
          return
        }
      }
      onAdded(result.cluster)
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  const canProceed = name && apiServer
  const canSave = connType === 'token' ? !!bearerToken : !!kubeconfigData

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm px-4">
      <div className="w-full max-w-lg bg-gray-900 border border-gray-800 rounded-2xl p-6 max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-lg font-bold text-white">
            {step === 1 ? 'Add Cluster — Details' : 'Add Cluster — Authentication'}
          </h2>
          <button onClick={onClose} className="text-gray-500 hover:text-white"><X size={20} /></button>
        </div>

        {step === 1 ? (
          <div className="space-y-4">
            <div>
              <label className="block text-sm text-gray-400 mb-1">Cluster Name</label>
              <input type="text" placeholder="production-cluster" autoFocus
                value={name} onChange={e => setName(e.target.value)}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-4 py-2.5 text-gray-100 placeholder-gray-600 focus:outline-none focus:border-blue-500" />
            </div>
            <div>
              <label className="block text-sm text-gray-400 mb-1">API Server</label>
              <div className="flex gap-2">
                <input type="text" placeholder="X.X.X.X:<PORT>"
                  value={apiServer} onChange={e => setApiServer(e.target.value)}
                  className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-4 py-2.5 text-gray-100 placeholder-gray-600 focus:outline-none focus:border-blue-500 font-mono text-sm" />
                <button onClick={handleTestReachability} disabled={testing || !apiServer}
                  className="flex items-center gap-2 px-4 py-2.5 bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 disabled:text-gray-600 text-white text-sm rounded-lg transition-colors">
                  {testing ? <RefreshCw size={14} className="animate-spin" /> : <Wifi size={14} />} Test
                </button>
              </div>
              <p className="text-xs text-gray-600 mt-1">https:// added automatically</p>
            </div>
            {reachResult && (
              <div className={`rounded-lg p-3 border text-sm ${reachResult.status === 'reachable' ? 'bg-green-900/20 border-green-800' : 'bg-red-900/20 border-red-800'}`}>
                {reachResult.status === 'reachable' ? (
                  <span className="text-green-300 flex items-center gap-2"><CheckCircle2 size={14} /> Reachable — K8s {reachResult.k8s_version}</span>
                ) : (
                  <span className="text-red-300 flex items-center gap-2"><WifiOff size={14} /> Unreachable</span>
                )}
              </div>
            )}
            <div>
              <label className="block text-sm text-gray-400 mb-1">Namespaces</label>
              <div className="flex gap-3 mb-2">
                <label className="flex items-center gap-1.5 text-sm text-gray-300 cursor-pointer">
                  <input type="radio" checked={watchAll} onChange={() => setWatchAll(true)} className="text-blue-500" /> All
                </label>
                <label className="flex items-center gap-1.5 text-sm text-gray-300 cursor-pointer">
                  <input type="radio" checked={!watchAll} onChange={() => setWatchAll(false)} className="text-blue-500" /> Selected
                </label>
              </div>
              {!watchAll && (
                <>
                  <div className="relative mb-2">
                    <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
                    <input type="text" placeholder="Type namespace + Enter"
                      value={nsInput} onChange={e => setNsInput(e.target.value)}
                      onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addNs(nsInput) } }}
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg pl-9 pr-4 py-2 text-gray-100 placeholder-gray-600 focus:outline-none focus:border-blue-500 text-sm" />
                  </div>
                  {namespaces.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {namespaces.map(ns => (
                        <span key={ns} className="flex items-center gap-1 px-2.5 py-1 bg-blue-600/20 border border-blue-500/30 text-blue-300 text-xs rounded-full">
                          {ns}
                          <button onClick={() => setNamespaces(p => p.filter(n => n !== ns))} className="hover:text-red-400"><X size={12} /></button>
                        </span>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
            <button onClick={() => setStep(2)} disabled={!canProceed}
              className="w-full py-3 bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white rounded-lg font-semibold transition-colors flex items-center justify-center gap-2">
              Next — Authentication <ArrowRight size={16} />
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex bg-gray-800 rounded-lg p-1">
              <button onClick={() => setConnType('token')}
                className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-md text-sm font-medium transition-colors ${connType === 'token' ? 'bg-blue-600 text-white' : 'text-gray-400'}`}>
                <Key size={14} /> Token
              </button>
              <button onClick={() => setConnType('kubeconfig')}
                className={`flex-1 flex items-center justify-center gap-2 py-2 rounded-md text-sm font-medium transition-colors ${connType === 'kubeconfig' ? 'bg-blue-600 text-white' : 'text-gray-400'}`}>
                <FileText size={14} /> Kubeconfig
              </button>
            </div>

            {connType === 'token' ? (
              <>
                <div>
                  <label className="block text-sm text-gray-400 mb-1">Bearer Token</label>
                  <div className="relative">
                    <textarea rows={3} placeholder="eyJhbGciOiJSUzI1NiIs..."
                      value={bearerToken} onChange={e => setBearerToken(e.target.value)}
                      className="w-full bg-gray-800 border border-gray-700 rounded-lg px-4 py-2.5 pr-10 text-gray-100 placeholder-gray-600 focus:outline-none focus:border-blue-500 font-mono text-xs"
                      style={showToken ? {} : { WebkitTextSecurity: 'disc' }} />
                    <button onClick={() => setShowToken(!showToken)} className="absolute right-3 top-3 text-gray-500 hover:text-white">
                      {showToken ? <EyeOff size={14} /> : <Eye size={14} />}
                    </button>
                  </div>
                  <p className="text-xs text-gray-600 mt-1">
                    <code className="bg-gray-800 px-1 rounded text-gray-500">kubectl create token cluster-insight -n default --duration=8760h</code>
                  </p>
                </div>
                <label className="flex items-center gap-2 text-sm text-gray-300 cursor-pointer">
                  <input type="checkbox" checked={skipTls} onChange={e => setSkipTls(e.target.checked)} className="text-blue-500" />
                  Skip TLS verification
                </label>
              </>
            ) : (
              <div>
                <label className="block text-sm text-gray-400 mb-1">Kubeconfig YAML</label>
                <textarea rows={8} placeholder="Paste kubeconfig YAML..."
                  value={kubeconfigData} onChange={e => setKubeconfigData(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-4 py-2.5 text-gray-100 placeholder-gray-600 focus:outline-none focus:border-blue-500 font-mono text-xs" />
              </div>
            )}

            {error && (
              <div className="flex items-center gap-2 text-red-400 text-sm bg-red-900/20 border border-red-800 rounded-lg p-3">
                <AlertTriangle size={14} /> {error}
              </div>
            )}

            {testResult && (
              <div className={`rounded-lg p-3 border text-sm ${testResult.status === 'connected' ? 'bg-green-900/20 border-green-800' : 'bg-red-900/20 border-red-800'}`}>
                {testResult.status === 'connected' ? (
                  <span className="text-green-300 flex items-center gap-2"><CheckCircle2 size={14} /> Connected! {testResult.namespaces?.length} namespaces found</span>
                ) : (
                  <span className="text-red-300 flex items-center gap-2"><WifiOff size={14} /> {testResult.detail}</span>
                )}
              </div>
            )}

            <div className="flex gap-3">
              <button onClick={() => setStep(1)}
                className="px-4 py-2.5 bg-gray-700 hover:bg-gray-600 text-gray-300 rounded-lg text-sm transition-colors">
                Back
              </button>
              <button onClick={handleSave} disabled={saving || !canSave}
                className="flex-1 py-2.5 bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white rounded-lg font-semibold transition-colors flex items-center justify-center gap-2">
                {saving ? <><RefreshCw size={14} className="animate-spin" /> Connecting...</> : <>Save & Connect</>}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
