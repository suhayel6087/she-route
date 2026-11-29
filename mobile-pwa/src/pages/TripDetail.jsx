import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { PageLoader, ErrorBanner, Badge, SectionTitle, InfoBox } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

export default function TripDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: trip, loading, error, run } = useApi(() => api.get(`/api/trips/${id}`), { deps: [id] })
  const { data: planBundle, run: reloadPlan } = useApi(() => api.get(`/api/trips/${id}/plan`), { deps: [id] })
  const [deleting, setDeleting] = useState(false)
  const [planning, setPlanning] = useState(false)
  const [planErr, setPlanErr]   = useState('')

  async function handleAutoPlan() {
    setPlanErr('')
    setPlanning(true)
    try {
      await api.post('/api/trips/auto-plan', { trip_id: Number(id) })
      await Promise.all([run(), reloadPlan()])
    } catch (e) {
      setPlanErr(e.message)
    } finally {
      setPlanning(false)
    }
  }

  async function handleDelete() {
    if (!confirm('Delete this trip and all its data? This cannot be undone.')) return
    setDeleting(true)
    try {
      await api.delete(`/api/trips/${id}`)
      navigate('/trips', { replace: true })
    } catch (e) {
      alert(e.message)
      setDeleting(false)
    }
  }

  if (loading) return <PageLoader />

  const itin = trip?.itinerary ?? {}
  const acts = itin.activities ?? []

  return (
    <div className="page">
      <TopBar title={trip?.title ?? 'Trip'} subtitle={`${trip?.origin_name ?? '—'} → ${trip?.destination_name ?? '—'}`} back
        action={
          <button onClick={handleDelete} disabled={deleting}
            className="text-xs font-bold text-risk/80 hover:text-risk px-2 py-1 transition-colors">
            {deleting ? '…' : 'Delete'}
          </button>
        }
      />
      <div className="page-content">
        <ErrorBanner message={error} />
        <ErrorBanner message={planErr} onDismiss={() => setPlanErr('')} />

        {/* Trip meta */}
        <div className="card mt-3">
          <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <Meta icon="📅" label="Departure" value={trip?.departure_date ?? 'TBD'} />
            <Meta icon="🔄" label="Return"    value={trip?.return_date    ?? 'TBD'} />
            <Meta icon="🌙" label="Days"      value={trip?.num_days ?? '?'} />
            <Meta icon="👥" label="Travellers" value={trip?.num_travellers ?? 1} />
            <Meta icon="🧭" label="Style"     value={trip?.travel_preferences || 'Solo Explorer'} />
            <Meta icon="💰" label="Budget"    value={trip?.available_budget != null ? `${trip.preferred_currency ?? 'INR'} ${Number(trip.available_budget).toLocaleString()}` : 'Not set'} />
          </div>
          {trip?.notes && (
            <p className="mt-3 text-xs text-gray-500 border-t border-gray-100 pt-3">{trip.notes}</p>
          )}
        </div>

        {/* Auto-plan section */}
        <SectionTitle>AI Auto-Plan</SectionTitle>
        {planBundle?.has_auto_plan ? (
          <InfoBox variant="success">
            ✅ Auto-plan generated. View your Itinerary for the full day-by-day schedule.
          </InfoBox>
        ) : (
          <div className="card">
            <p className="text-sm text-gray-600 mb-3">
              Generate a complete hotel, restaurant, attraction and safety-aware itinerary automatically.
            </p>
            <button onClick={handleAutoPlan} disabled={planning}
              className="btn-primary flex items-center justify-center gap-2 disabled:opacity-60">
              {planning
                ? <><div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" /> Generating plan…</>
                : '✨ Generate Auto-Plan'}
            </button>
            {planning && <p className="text-xs text-gray-400 text-center mt-2">This may take up to 25 seconds…</p>}
          </div>
        )}

        {/* Quick links */}
        <SectionTitle>Trip Sections</SectionTitle>
        <div className="grid grid-cols-4 gap-2 mb-4">
          {[
            { label: 'Map',       icon: '🗺️', to: `/map?trip=${id}` },
            { label: 'Guardian',  icon: '🛡️', to: `/guardian?trip=${id}` },
            { label: 'Itinerary', icon: '📅', to: `/itinerary?trip=${id}` },
            { label: 'Budget',    icon: '💰', to: `/budget?trip=${id}` },
          ].map(({ label, icon, to }) => (
            <Link key={to} to={to} className="card flex flex-col items-center gap-1 py-3 px-1 hover:shadow-card-hover transition-shadow">
              <span className="text-xl">{icon}</span>
              <span className="font-semibold text-[11px] text-navy">{label}</span>
            </Link>
          ))}
        </div>

        {/* Recent activities */}
        {acts.length > 0 && (
          <>
            <SectionTitle>Recent Itinerary Activities</SectionTitle>
            <div className="space-y-2 mb-4">
              {acts.slice(0, 4).map(a => (
                <div key={a.id} className="card py-3">
                  <div className="flex items-start gap-2">
                    <span className="text-xs font-bold text-teal bg-teal/10 rounded-lg px-2 py-1 shrink-0">Day {a.day_number}</span>
                    <div>
                      <p className="font-medium text-navy text-sm">{a.title}</p>
                      <p className="text-xs text-gray-500 mt-0.5">{a.start_time ?? ''}{a.start_time && a.end_time ? ' – ' : ''}{a.end_time ?? ''} {a.location_name ? `· ${a.location_name}` : ''}</p>
                    </div>
                  </div>
                </div>
              ))}
              {acts.length > 4 && (
                <Link to={`/itinerary?trip=${id}`} className="text-sm font-semibold text-teal block text-center py-2 hover:underline">
                  View all {acts.length} activities →
                </Link>
              )}
            </div>
          </>
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function Meta({ icon, label, value }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-base">{icon}</span>
      <div>
        <p className="text-xs text-gray-400 leading-none">{label}</p>
        <p className="font-medium text-navy text-sm">{value}</p>
      </div>
    </div>
  )
}
