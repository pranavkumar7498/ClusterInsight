import { useState } from 'react'
import { Activity, Eye, EyeOff, AlertCircle, LogIn, Building2, UserPlus, ArrowRight } from 'lucide-react'
import { api } from '../api'

export default function LoginPage({ onLogin }) {
  const [mode, setMode] = useState('login') // login | register
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [showPw, setShowPw] = useState(false)

  // Login fields
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  // Register fields
  const [regOrgName, setRegOrgName] = useState('')
  const [regOrgSlug, setRegOrgSlug] = useState('')
  const [regName, setRegName] = useState('')
  const [regEmail, setRegEmail] = useState('')
  const [regPassword, setRegPassword] = useState('')

  const handleLogin = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const data = await api.login(email, password)
      localStorage.setItem('ci_token', data.token)
      localStorage.setItem('ci_user', JSON.stringify(data.user))
      onLogin(data)
    } catch (err) {
      setError(err.message || 'Invalid credentials')
    } finally {
      setLoading(false)
    }
  }

  const handleRegister = async (e) => {
    e.preventDefault()
    setError('')
    if (regPassword.length < 6) { setError('Password must be at least 6 characters'); return }
    setLoading(true)
    try {
      const data = await api.register({
        org_name: regOrgName,
        org_slug: regOrgSlug,
        email: regEmail,
        password: regPassword,
        display_name: regName,
      })
      localStorage.setItem('ci_token', data.token)
      localStorage.setItem('ci_user', JSON.stringify(data.user))
      onLogin(data)
    } catch (err) {
      setError(err.message || 'Registration failed')
    } finally {
      setLoading(false)
    }
  }

  const inputCls = "w-full bg-gray-800/80 border border-gray-700 rounded-lg px-4 py-2.5 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/30 transition-colors"

  return (
    <div className="min-h-screen bg-gray-950 flex">
      {/* Left panel — branding */}
      <div className="hidden lg:flex lg:w-[45%] bg-gradient-to-br from-blue-600 via-blue-700 to-purple-800 relative overflow-hidden">
        <div className="absolute inset-0 bg-[url('data:image/svg+xml,...')] opacity-10" />
        <div className="relative z-10 flex flex-col justify-center px-16">
          <div className="w-16 h-16 bg-white/10 backdrop-blur rounded-2xl flex items-center justify-center mb-8">
            <Activity size={36} className="text-white" />
          </div>
          <h1 className="text-4xl font-bold text-white mb-4">ClusterInsight</h1>
          <p className="text-blue-100 text-lg leading-relaxed mb-8">
            AI-Powered Kubernetes Monitoring & Diagnostics for your entire organization.
          </p>
          <div className="space-y-4 text-blue-100/80 text-sm">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 bg-white/10 rounded-lg flex items-center justify-center"><Building2 size={16} /></div>
              Multi-cluster monitoring with AI-driven insights
            </div>
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 bg-white/10 rounded-lg flex items-center justify-center"><Activity size={16} /></div>
              Automated root cause analysis & one-click remediation
            </div>
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 bg-white/10 rounded-lg flex items-center justify-center"><ArrowRight size={16} /></div>
              Natural language queries & incident timeline correlation
            </div>
          </div>
        </div>
      </div>

      {/* Right panel — form */}
      <div className="flex-1 flex items-center justify-center px-6">
        <div className="w-full max-w-md">
          {/* Mobile logo */}
          <div className="lg:hidden text-center mb-8">
            <div className="w-14 h-14 bg-gradient-to-br from-blue-500 to-purple-600 rounded-2xl flex items-center justify-center mx-auto mb-3">
              <Activity size={28} className="text-white" />
            </div>
            <h1 className="text-2xl font-bold text-gray-100">ClusterInsight</h1>
          </div>

          {/* Tabs */}
          <div className="flex bg-gray-800/60 rounded-xl p-1 mb-6">
            <button onClick={() => { setMode('login'); setError('') }}
              className={`flex-1 flex items-center justify-center gap-2 py-2.5 rounded-lg text-sm font-medium transition-all ${mode === 'login' ? 'bg-gray-700 text-white shadow-sm' : 'text-gray-400 hover:text-gray-300'}`}>
              <LogIn size={15} /> Sign In
            </button>
            <button onClick={() => { setMode('register'); setError('') }}
              className={`flex-1 flex items-center justify-center gap-2 py-2.5 rounded-lg text-sm font-medium transition-all ${mode === 'register' ? 'bg-gray-700 text-white shadow-sm' : 'text-gray-400 hover:text-gray-300'}`}>
              <UserPlus size={15} /> Register
            </button>
          </div>

          {error && (
            <div className="flex items-center gap-2 bg-red-500/10 border border-red-500/30 text-red-400 rounded-lg px-4 py-3 mb-4 text-sm">
              <AlertCircle size={16} className="shrink-0" /> {error}
            </div>
          )}

          {mode === 'login' ? (
            <form onSubmit={handleLogin} className="space-y-4">
              <div>
                <label className="block text-sm text-gray-400 mb-1.5">Email</label>
                <input type="email" required autoFocus placeholder="you@company.com"
                  value={email} onChange={e => setEmail(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label className="block text-sm text-gray-400 mb-1.5">Password</label>
                <div className="relative">
                  <input type={showPw ? 'text' : 'password'} required placeholder="••••••••"
                    value={password} onChange={e => setPassword(e.target.value)}
                    className={inputCls + ' pr-10'} />
                  <button type="button" onClick={() => setShowPw(!showPw)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300">
                    {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </div>
              <button type="submit" disabled={loading}
                className="w-full py-3 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-lg font-semibold transition-colors flex items-center justify-center gap-2 mt-2">
                {loading ? (
                  <>
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Authenticating & loading clusters...
                  </>
                ) : <><LogIn size={16} /> Sign In</>}
              </button>
              <p className="text-center text-xs text-gray-600 mt-3">
                Don't have an account? <button type="button" onClick={() => setMode('register')} className="text-blue-400 hover:underline">Register your organization</button>
              </p>
            </form>
          ) : (
            <form onSubmit={handleRegister} className="space-y-3.5">
              <div className="bg-gray-800/40 rounded-lg p-3 border border-gray-700/50 mb-1">
                <p className="text-xs text-gray-400">Register your organization to start monitoring Kubernetes clusters. You'll be the admin.</p>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-gray-400 mb-1">Organization Name</label>
                  <input type="text" required placeholder="Dell Technologies"
                    value={regOrgName} onChange={e => setRegOrgName(e.target.value)} className={inputCls} />
                </div>
                <div>
                  <label className="block text-xs text-gray-400 mb-1">Org Slug</label>
                  <input type="text" required placeholder="dell"
                    value={regOrgSlug}
                    onChange={e => setRegOrgSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ''))}
                    className={inputCls + ' font-mono'} />
                </div>
              </div>
              <div>
                <label className="block text-xs text-gray-400 mb-1">Your Name</label>
                <input type="text" placeholder="John Doe"
                  value={regName} onChange={e => setRegName(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label className="block text-xs text-gray-400 mb-1">Email</label>
                <input type="email" required placeholder="admin@dell.com"
                  value={regEmail} onChange={e => setRegEmail(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label className="block text-xs text-gray-400 mb-1">Password</label>
                <div className="relative">
                  <input type={showPw ? 'text' : 'password'} required placeholder="Min 6 characters"
                    value={regPassword} onChange={e => setRegPassword(e.target.value)}
                    className={inputCls + ' pr-10'} />
                  <button type="button" onClick={() => setShowPw(!showPw)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300">
                    {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </div>
              <button type="submit" disabled={loading}
                className="w-full py-3 bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-white rounded-lg font-semibold transition-colors flex items-center justify-center gap-2 mt-1">
                {loading ? (
                  <>
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Setting up your organization...
                  </>
                ) : <><Building2 size={16} /> Create Organization</>}
              </button>
              <p className="text-center text-xs text-gray-600 mt-2">
                Already have an account? <button type="button" onClick={() => setMode('login')} className="text-blue-400 hover:underline">Sign in</button>
              </p>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
