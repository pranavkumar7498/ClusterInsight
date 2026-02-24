const BASE = '/api'

function getToken() {
  return localStorage.getItem('ci_token')
}

async function request(path, options = {}) {
  const token = getToken()
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch(`${BASE}${path}`, { ...options, headers })

  if (res.status === 401 && !path.includes('/auth/')) {
    localStorage.removeItem('ci_token')
    localStorage.removeItem('ci_user')
    window.dispatchEvent(new Event('ci_logout'))
    return
  }

  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
  return data
}

export const api = {
  // Auth
  register: (data) =>
    request('/auth/register', { method: 'POST', body: JSON.stringify(data) }),
  login: (email, password) =>
    request('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  me: () => request('/auth/me'),
  logout: () => { localStorage.removeItem('ci_token'); localStorage.removeItem('ci_user') },

  // Clusters (multi-cluster per tenant)
  listClusters: () => request('/clusters'),
  addCluster: (data) => request('/clusters', { method: 'POST', body: JSON.stringify(data) }),
  updateCluster: (id, data) => request(`/clusters/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteCluster: (id) => request(`/clusters/${id}`, { method: 'DELETE' }),
  testCluster: (id) => request(`/clusters/${id}/test`, { method: 'POST' }),
  testReachability: (api_server) =>
    request('/clusters/test-reachability', { method: 'POST', body: JSON.stringify({ api_server }) }),

  // Dashboard
  dashboard: () => request('/dashboard'),

  // Namespace diagnostics
  listNamespaces: () => request('/namespaces'),
  nsDashboard: (ns) => request(`/namespaces/${ns}/dashboard`),
  runDiagnostic: (ns) => request(`/namespaces/${ns}/diagnose`, { method: 'POST' }),
  nsDiagnostics: (ns, limit = 20) => request(`/namespaces/${ns}/diagnostics?limit=${limit}`),
  getDiagnostic: (reportId) => request(`/diagnostics/${reportId}`),

  // Incidents export
  exportIncidents: (params = {}) => {
    const qs = new URLSearchParams(params).toString()
    return request(`/incidents/export${qs ? '?' + qs : ''}`)
  },

  health: () => request('/health'),
}
