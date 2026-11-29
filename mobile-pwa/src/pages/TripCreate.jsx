import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { ErrorBanner } from '../components/UI'
import TopBar from '../components/TopBar'

const MODES = ['Flight', 'Train', 'Bus', 'Car', 'Taxi', 'Bike', 'Mixed']
const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD']

export default function TripCreate() {
  const navigate = useNavigate()
  const today = new Date().toISOString().slice(0, 10)
  const [form, setForm] = useState({
    title: '', origin_name: '', destination_name: '',
    departure_date: today, return_date: today,
    num_travellers: 1,
    travel_preferences: 'Solo Explorer', available_budget: '', preferred_currency: 'INR', notes: '',
  })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  function set(k) { return e => setForm(f => ({ ...f, [k]: e.target.value })) }
  function setNum(k) { return e => setForm(f => ({ ...f, [k]: Number(e.target.value) })) }

  async function handleSubmit(e) {
    e.preventDefault()
    if (!form.title.trim() || !form.origin_name.trim() || !form.destination_name.trim() || !form.departure_date || !form.return_date) {
      return setError('Title, origin, destination, departure date and return date are required.')
    }
    setError('')
    setLoading(true)
    try {
      const trip = await api.post('/api/trips', {
        ...form,
        available_budget: form.available_budget ? parseFloat(form.available_budget) : 0,
      })
      navigate(`/trips/${trip.id}`, { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="page bg-cream">
      <TopBar title="New Trip" back />
      <div className="page-content">
        <ErrorBanner message={error} onDismiss={() => setError('')} />
        <form onSubmit={handleSubmit} className="space-y-5 mt-3">
          <section className="card space-y-4">
            <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Trip Details</p>
            <Field label="Trip Title *">
              <input className="input" placeholder="Weekend Getaway to Coorg" value={form.title} onChange={set('title')} required />
            </Field>
            <Field label="Origin *">
              <input className="input" placeholder="Mumbai" value={form.origin_name} onChange={set('origin_name')} required />
            </Field>
            <Field label="Destination *">
              <input className="input" placeholder="Goa" value={form.destination_name} onChange={set('destination_name')} required />
            </Field>
          </section>

          <section className="card space-y-4">
            <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Dates &amp; Travellers</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Departure Date *">
                <input type="date" className="input" value={form.departure_date} onChange={set('departure_date')} required />
              </Field>
              <Field label="Return Date *">
                <input type="date" className="input" value={form.return_date} onChange={set('return_date')} required />
              </Field>
            </div>
            <Field label="Travellers">
              <input type="number" className="input" min={1} max={20} value={form.num_travellers} onChange={setNum('num_travellers')} />
            </Field>
          </section>

          <section className="card space-y-4">
            <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Style &amp; Budget</p>
            <Field label="Travel Style">
              <select className="select" value={form.travel_preferences} onChange={set('travel_preferences')}>
                {['Solo Explorer', 'Budget Backpacker', 'Group / Family', 'Business Traveler', 'Comfort / Luxury'].map(m => <option key={m}>{m}</option>)}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Budget">
                <input type="number" className="input" placeholder="20000" value={form.available_budget} onChange={set('available_budget')} min={0} />
              </Field>
              <Field label="Currency">
                <select className="select" value={form.preferred_currency} onChange={set('preferred_currency')}>
                  {CURRENCIES.map(c => <option key={c}>{c}</option>)}
                </select>
              </Field>
            </div>
          </section>

          <section className="card">
            <Field label="Notes (optional)">
              <textarea className="textarea" rows={3} placeholder="Allergies, accessibility needs, special requirements…"
                value={form.notes} onChange={set('notes')} />
            </Field>
          </section>

          <button type="submit" disabled={loading}
            className="btn-primary flex items-center justify-center gap-2 disabled:opacity-60">
            {loading
              ? <><div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" /> Creating trip…</>
              : '🧳 Create Trip'}
          </button>
        </form>
      </div>
    </div>
  )
}

function Field({ label, children }) {
  return (
    <div>
      <label className="label">{label}</label>
      {children}
    </div>
  )
}
