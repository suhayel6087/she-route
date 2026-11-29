import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { ErrorBanner } from '../components/UI'

const CURRENCIES   = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD']
const TRAVEL_STYLES = ['Solo Explorer', 'Budget Traveler', 'Backpacker', 'Luxury Traveler', 'Business Traveler', 'Adventure Seeker', 'Cultural Explorer']

export default function Register() {
  const { register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm]       = useState({
    full_name: '', email: '', password: '', confirm_password: '',
    phone: '', emergency_contact: '', home_city: '',
    preferred_currency: 'INR', travel_style: 'Solo Explorer',
  })
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')

  function set(k) { return e => setForm(f => ({ ...f, [k]: e.target.value })) }

  async function handleSubmit(e) {
    e.preventDefault()
    if (form.password !== form.confirm_password) {
      return setError('Passwords do not match.')
    }
    if (form.password.length < 6) {
      return setError('Password must be at least 6 characters.')
    }
    setError('')
    setLoading(true)
    try {
      const { confirm_password, ...payload } = form
      await register(payload)
      navigate('/dashboard', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-dvh bg-navy flex flex-col">
      <div className="flex-1 overflow-y-auto px-6 pt-12 pb-8">
        <div className="mb-6 text-center">
          <span className="text-4xl">🛡️</span>
          <h1 className="text-2xl font-extrabold text-white mt-2">Create Account</h1>
          <p className="text-teal-light/70 text-sm mt-1">Your personal safety travel profile</p>
        </div>

        <div className="bg-white/5 backdrop-blur rounded-3xl p-5 border border-white/10">
          <ErrorBanner message={error} onDismiss={() => setError('')} />

          <form onSubmit={handleSubmit} className="space-y-4 mt-4">
            <Field label="Full Name" dark>
              <input className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="Priya Sharma" value={form.full_name} onChange={set('full_name')} required autoComplete="name" />
            </Field>
            <Field label="Email" dark>
              <input type="email" className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="you@example.com" value={form.email} onChange={set('email')} required autoComplete="email" />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Password" dark>
                <input type="password" className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                  placeholder="Min 6 chars" value={form.password} onChange={set('password')} required />
              </Field>
              <Field label="Confirm" dark>
                <input type="password" className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                  placeholder="Repeat" value={form.confirm_password} onChange={set('confirm_password')} required />
              </Field>
            </div>
            <Field label="Phone (optional)" dark>
              <input type="tel" className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="+91 98765 43210" value={form.phone} onChange={set('phone')} autoComplete="tel" />
            </Field>
            <Field label="Emergency Contact (optional)" dark>
              <input type="tel" className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="+91 98765 43210" value={form.emergency_contact} onChange={set('emergency_contact')} />
            </Field>
            <Field label="Home City (optional)" dark>
              <input className="input bg-white/10 border-white/20 text-white placeholder-white/40 focus:border-teal"
                placeholder="Mumbai" value={form.home_city} onChange={set('home_city')} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Currency" dark>
                <select className="select bg-white/10 border-white/20 text-white focus:border-teal"
                  value={form.preferred_currency} onChange={set('preferred_currency')}>
                  {CURRENCIES.map(c => <option key={c} className="text-navy">{c}</option>)}
                </select>
              </Field>
              <Field label="Travel Style" dark>
                <select className="select bg-white/10 border-white/20 text-white focus:border-teal"
                  value={form.travel_style} onChange={set('travel_style')}>
                  {TRAVEL_STYLES.map(s => <option key={s} className="text-navy">{s}</option>)}
                </select>
              </Field>
            </div>

            <button type="submit" disabled={loading}
              className="btn-primary mt-2 disabled:opacity-60 disabled:cursor-not-allowed flex items-center justify-center gap-2">
              {loading
                ? <><div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" /> Creating account…</>
                : 'Create Account'}
            </button>
          </form>

          <p className="text-center text-sm text-white/50 mt-5">
            Already have an account?{' '}
            <Link to="/login" className="text-teal-light font-semibold hover:underline">Sign in</Link>
          </p>
        </div>
      </div>
    </div>
  )
}

function Field({ label, children, dark }) {
  return (
    <div>
      <label className={`label ${dark ? 'text-white/60' : ''}`}>{label}</label>
      {children}
    </div>
  )
}
