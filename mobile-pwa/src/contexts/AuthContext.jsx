import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, tokenStore } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser]         = useState(null)
  const [loading, setLoading]   = useState(true)
  const [error, setError]       = useState('')

  // On mount: validate existing token
  useEffect(() => {
    const token = tokenStore.get()
    if (!token) { setLoading(false); return }
    api.get('/api/auth/me')
      .then(u => setUser(u))
      .catch(() => { tokenStore.clear(); setUser(null) })
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email, password) => {
    setError('')
    const data = await api.post('/api/auth/login', { email, password })
    tokenStore.set(data.token)
    setUser(data.user)
    return data.user
  }, [])

  const register = useCallback(async (fields) => {
    setError('')
    const data = await api.post('/api/auth/register', fields)
    tokenStore.set(data.token)
    setUser(data.user)
    return data.user
  }, [])

  const logout = useCallback(async () => {
    try { await api.post('/api/auth/logout', {}) } catch { /* ignore */ }
    tokenStore.clear()
    setUser(null)
  }, [])

  const updateUser = useCallback((u) => setUser(u), [])

  return (
    <AuthContext.Provider value={{ user, loading, error, login, register, logout, updateUser }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
