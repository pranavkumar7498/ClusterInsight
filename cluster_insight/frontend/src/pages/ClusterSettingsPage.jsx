import { useState } from 'react'
import { api } from '../api'
import { Key, FileText, Eye, EyeOff, ArrowLeft, ArrowRight, Wifi, WifiOff, RefreshCw, AlertTriangle, CheckCircle2, Shield } from 'lucide-react'

export default function ClusterSettingsPage({ clusterInfo, onBack, onComplete }) {
  const [connType, setConnType] = useState('token')
  const [bearerToken, setBearerToken] = useState('')
  const [kubeconfigData, setKubeconfigData] = useState('')
  const [skipTls, setSkipTls] = useState(true)
  const [showToken, setShowToken] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testResult, setTestResult] = useState(null)
  const [error, setError] = useState('')

  async function handleSaveAndConnect() {
    setSaving(true)
    setError('')
    setTestResult(null)
    try {
      const payload = {
        cluster_name: clusterInfo.clusterName || '',
        connection_type: connType,
        api_server: clusterInfo.apiServer || '',
        skip_tls_verify: skipTls,
        watch_all_namespaces: clusterInfo.watchAll,
        namespace_filter: clusterInfo.namespaces || '',
      }
      if (connType === 'token') {
        payload.bearer_token = bearerToken
      } else {
        payload.kubeconfig_data = kubeconfigData
      }

      const result = await api.saveClusterConfig(payload)
      if (result.connection_test) {
        setTestResult(result.connection_test)
        if (result.connection_test.status === 'connected') {
          // Success — go to dashboard after short delay
          setTimeout(() => onComplete(), 1500)
        }
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  const canSave = connType === 'token' ? !!bearerToken : !!kubeconfigData

  return (
    <div className="min-h-screen bg-gray-950 flex items-center justify-center px-4">
      <div className="w-full max-w-lg">
        <div className="text-center mb-6">
          <div className="w-14 h-14 bg-gradient-to-br from-blue-500 to-purple-600 rounded-2xl flex items-center justify-center mx-auto mb-3">
            <Shield size={28} className="text-white" />
          </div>
          <h1 className="text-2xl font-bold text-gray-100">Authentication</h1>
          <p className="text-gray-500 text-sm mt-1">Step 2 of 2 — Provide credentials for <span className="text-gray-300">{clusterInfo.clusterName || clusterInfo.apiServer}</span></p>
        </div>

        <div className="bg-gray-900 border border-gray-800 rounded-2xl p-6 space-y-5">
          {/* Connection Type Tabs */}
          <div className="flex bg-gray-800 rounded-lg p-1">
            <button onClick={() => setConnType('token')}
              className={`flex-1 flex items-center justify-center gap-2 py-2.5 rounded-md text-sm font-medium transition-colors ${connType === 'token' ? 'bg-blue-600 text-white' : 'text-gray-400 hover:text-gray-200'}`}>
              <Key size={14} /> Bearer Token
            </button>
            <button onClick={() => setConnType('kubeconfig')}
              className={`flex-1 flex items-center justify-center gap-2 py-2.5 rounded-md text-sm font-medium transition-colors ${connType === 'kubeconfig' ? 'bg-blue-600 text-white' : 'text-gray-400 hover:text-gray-200'}`}>
              <FileText size={14} /> Kubeconfig
            </button>
          </div>

          {connType === 'token' ? (
            <>
              <div>
                <label className="block text-sm font-medium text-gray-300 mb-1">Bearer Token</label>
                <div className="relative">
                  <textarea
                    rows={3}
                    placeholder="eyJhbGciOiJSUzI1NiIs..."
                    value={bearerToken}
                    onChange={e => setBearerToken(e.target.value)}
                    className={`w-full px-4 py-2.5 pr-12 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-600 focus:border-blue-500 outline-none font-mono text-xs ${showToken ? '' : 'text-security-disc'}`}
                    style={showToken ? {} : { WebkitTextSecurity: 'disc' }}
                  />
                  <button onClick={() => setShowToken(!showToken)} className="absolute right-3 top-3 text-gray-400 hover:text-white">
                    {showToken ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
                <p className="text-xs text-gray-500 mt-1">
                  Generate: <code className="bg-gray-800 px-1.5 py-0.5 rounded text-gray-400">kubectl create token cluster-insight -n default --duration=8760h</code>
                </p>
              </div>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={skipTls} onChange={e => setSkipTls(e.target.checked)}
                  className="w-4 h-4 rounded border-gray-600 bg-gray-900 text-blue-500 focus:ring-blue-500" />
                <span className="text-sm text-gray-300">Skip TLS certificate verification</span>
              </label>
            </>
          ) : (
            <div>
              <label className="block text-sm font-medium text-gray-300 mb-1">Kubeconfig YAML</label>
              <textarea rows={10} placeholder="Paste your kubeconfig YAML here..."
                value={kubeconfigData} onChange={e => setKubeconfigData(e.target.value)}
                className="w-full px-4 py-2.5 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-600 focus:border-blue-500 outline-none font-mono text-xs leading-relaxed" />
              <p className="text-xs text-gray-500 mt-1">
                Get it with: <code className="bg-gray-800 px-1.5 py-0.5 rounded text-gray-400">cat ~/.kube/config</code>
              </p>
            </div>
          )}

          {/* Actions */}
          <div className="flex gap-3 pt-1">
            <button onClick={onBack}
              className="flex items-center gap-2 px-4 py-2.5 bg-gray-700 hover:bg-gray-600 text-gray-300 font-medium rounded-lg transition-colors text-sm">
              <ArrowLeft size={14} /> Back
            </button>
            <button onClick={handleSaveAndConnect} disabled={saving || !canSave}
              className="flex-1 flex items-center justify-center gap-2 py-2.5 bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white font-semibold rounded-lg transition-colors">
              {saving ? <><RefreshCw size={16} className="animate-spin" /> Connecting...</> : <>Save & Connect <ArrowRight size={16} /></>}
            </button>
          </div>

          {/* Error */}
          {error && (
            <div className="flex items-center gap-2 text-red-400 text-sm bg-red-900/20 border border-red-800 rounded-lg p-3">
              <AlertTriangle size={16} /> {error}
            </div>
          )}

          {/* Connection Result */}
          {testResult && (
            <div className={`rounded-xl p-4 border ${testResult.status === 'connected' ? 'bg-green-900/20 border-green-800' : 'bg-red-900/20 border-red-800'}`}>
              <div className="flex items-center gap-2 mb-2">
                {testResult.status === 'connected' ? (
                  <><CheckCircle2 size={16} className="text-green-400" /><span className="text-green-300 font-medium">Connected! Redirecting to dashboard...</span></>
                ) : (
                  <><WifiOff size={16} className="text-red-400" /><span className="text-red-300 font-medium">Connection Failed</span></>
                )}
              </div>
              {testResult.namespaces && (
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {testResult.namespaces.map(ns => (
                    <span key={ns} className="px-2 py-0.5 bg-green-800/40 text-green-300 text-xs rounded-full">{ns}</span>
                  ))}
                </div>
              )}
              {testResult.status === 'error' && (
                <div className="mt-3 text-xs text-gray-400 space-y-1.5">
                  <p className="text-red-300 text-sm mb-2">{testResult.detail}</p>
                  <p className="font-medium text-gray-300">Check the following:</p>
                  <p>- Bearer token is valid and not expired</p>
                  <p>- Service account has RBAC permissions (clusterrole: view)</p>
                  <p>- If using kubeconfig, ensure it's complete and has the correct context</p>
                  <p>- "Skip TLS verify" is enabled for self-signed certs</p>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
