import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { ErrorBanner } from '../components/UI'

export default function Login() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail]       = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading]   = useState(false)
  const [error, setError]       = useState('')

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await login(email.trim(), password)
      navigate('/dashboard', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-dvh flex flex-col bg-navy">
      {/* Gradient hero */}
      <div className="flex-1 flex flex-col items-center justify-center px-6 pb-6">
        <div className="mb-8 text-center">
          <div className="inline-flex items-center justify-center w-20 h-20 rounded-3xl bg-teal/20 mb-4">
            <span className="text-4xl">🛡️</span>
          </div>
          <h1 className="text-3xl font-extrabold text-white tracking-tight">SHE-Route</h1>
          <p className="text-teal-light/80 mt-1 text-sm">Women's Safety-Aware Travel</p>
        </div>

        <div className="w-full max-w-sm bg-white/5 backdrop-blur rounded-3xl p-6 border border-white/10">
          <h2 className="text-xl font-bold text-white mb-5">Sign In</h2>

          <ErrorBanner message={error} onDismiss={() => setError('')} />

          <form onSubmit={handleSubmit} className="space-y-4 mt-4">
            <div>
              <label className="label text-white/60">Email</label>
              <input
                type="email"
                className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="you@example.com"
                value={email}
                onChange={e => setEmail(e.target.value)}
                required
                autoComplete="email"
              />
            </div>
            <div>
              <label className="label text-white/60">Password</label>
              <input
                type="password"
                className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="••••••••"
                value={password}
                onChange={e => setPassword(e.target.value)}
                required
                autoComplete="current-password"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="btn-primary mt-2 disabled:opacity-60 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              {loading ? (
                <><div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" /> Signing in…</>
              ) : 'Sign In'}
            </button>
          </form>

          <p className="text-center text-sm text-white/50 mt-5">
            New to SHE-Route?{' '}
            <Link to="/register" className="text-teal-light font-semibold hover:underline">
              Create account
            </Link>
          </p>
        </div>
      </div>

      <p className="text-center text-xs text-white/20 pb-6 px-4">
        Your safety data is stored locally and never shared without your consent.
      </p>
    </div>
  )
}
