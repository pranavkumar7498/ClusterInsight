import React, { createContext, useContext, useState, useEffect } from 'react'
import { api } from './api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    try { return JSON.parse(localStorage.getItem('ci_user')) } catch { return null }
  })
  const [tenant, setTenant] = useState(() => {
    try { return JSON.parse(localStorage.getItem('ci_tenant')) } catch { return null }
  })
  const [loading, setLoading] = useState(false)

  const login = async (email, password, tenantSlug) => {
    const data = await api.login(email, password, tenantSlug)
    localStorage.setItem('ci_token', data.access_token)
    localStorage.setItem('ci_user', JSON.stringify(data.user))
    localStorage.setItem('ci_tenant', JSON.stringify(data.tenant))
    setUser(data.user)
    setTenant(data.tenant)
    return data
  }

  const logout = () => {
    localStorage.removeItem('ci_token')
    localStorage.removeItem('ci_user')
    localStorage.removeItem('ci_tenant')
    setUser(null)
    setTenant(null)
  }

  const isSuperAdmin = user?.role === 'super-admin'
  const isOrgAdmin = user?.role === 'org-admin' || isSuperAdmin
  const isEditor = user?.role === 'editor' || isOrgAdmin

  return (
    <AuthContext.Provider value={{ user, tenant, loading, login, logout, isSuperAdmin, isOrgAdmin, isEditor }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
