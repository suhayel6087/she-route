import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const ACTIVITY_TYPES = ['attraction', 'accommodation', 'transport', 'meal', 'other']
const TYPE_ICONS = {
  attraction:    '🏛️',
  accommodation: '🏨',
  transport:     '🚆',
  meal:          '🍽️',
  other:         '📍',
}

export default function Itinerary() {
  const [searchParams] = useSearchParams()
  const tripParam = searchParams.get('trip')

  const { data: trips, loading: tLoad, error: tErr } = useApi(() => api.get('/api/trips'))
  const [selectedTripId, setSelectedTripId] = useState(tripParam ? Number(tripParam) : null)
  const [itin, setItin]       = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState('')
  const [activeDay, setActiveDay] = useState(1)
  const [showAdd, setShowAdd] = useState(false)

  useEffect(() => {
    if (!trips?.length) return
    if (tripParam && trips.some(t => t.id === Number(tripParam))) {
      setSelectedTripId(Number(tripParam))
    } else if (!selectedTripId || !trips.some(t => t.id === selectedTripId)) {
      setSelectedTripId(trips[0].id)
    }
  }, [trips, tripParam, selectedTripId])

  useEffect(() => {
    if (!selectedTripId) { setItin(null); return }
    let cancelled = false
    setLoading(true)
    setError('')
    api.get(`/api/trips/${selectedTripId}/itinerary`)
      .then(d => {
        if (cancelled) return
        setItin(d)
        setActiveDay(1)
      })
      .catch(e => { if (!cancelled) setError(e.message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [selectedTripId])

  async function moveActivity(dayObj, idx, dir) {
    const acts = [...dayObj.activities]
    const target = idx + dir
    if (target < 0 || target >= acts.length) return
    ;[acts[idx], acts[target]] = [acts[target], acts[idx]]
    try {
      const updated = await api.post(`/api/itineraries/${itin.id}/reorder`, {
        day_number: dayObj.day_number,
        ordered_ids: acts.map(a => a.id),
      })
      setItin(updated)
    } catch (e) {
      setError(e.message)
    }
  }

  if (tLoad) return <PageLoader />

  const days = itin?.days ?? []
  const currentDay = days.find(d => d.day_number === activeDay) ?? days[0]

  return (
    <div className="page">
      <TopBar
        title="Itinerary Planner"
        subtitle={itin ? `${itin.destination_name} · ${itin.num_days} days` : 'Day-wise schedule'}
        action={
          itin && (
            <button
              onClick={() => setShowAdd(v => !v)}
              className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors"
            >
              {showAdd ? 'Close' : '+ Activity'}
            </button>
          )
        }
      />

      <div className="page-content">
        <ErrorBanner message={tErr || error} onDismiss={() => setError('')} />

        {!trips?.length ? (
          <EmptyState
            icon="📅"
            title="No trips available"
            body="Create a trip first to build your day-wise itinerary."
            action={<Link to="/trips/new" className="btn-primary block text-center">Plan a Trip</Link>}
          />
        ) : (
          <>
            <div className="mt-3">
              <label className="label">Select Trip</label>
              <select
                className="select"
                value={selectedTripId ?? ''}
                onChange={e => setSelectedTripId(Number(e.target.value))}
              >
                {trips.map(t => (
                  <option key={t.id} value={t.id}>
                    {t.title} ({t.origin_name} → {t.destination_name})
                  </option>
                ))}
              </select>
            </div>

            {loading && !itin ? (
              <div className="py-12 text-center text-sm text-gray-400">Loading itinerary…</div>
            ) : itin && (
              <>
                <ItineraryMetaCard itin={itin} onUpdated={setItin} onError={setError} />

                {showAdd && (
                  <AddActivityForm
                    itineraryId={itin.id}
                    numDays={itin.num_days}
                    defaultDay={activeDay}
                    onAdded={(upd) => { setItin(upd); setShowAdd(false) }}
                    onError={setError}
                  />
                )}

                {/* Day selector pills */}
                <div className="flex gap-2 overflow-x-auto no-scrollbar py-3">
                  {days.map(d => (
                    <button
                      key={d.day_number}
                      onClick={() => setActiveDay(d.day_number)}
                      className={`shrink-0 px-3.5 py-2 rounded-xl text-xs font-bold transition-colors border ${
                        activeDay === d.day_number
                          ? 'bg-navy text-white border-navy shadow-sm'
                          : 'bg-white text-navy-lighter border-gray-200 hover:border-teal'
                      }`}
                    >
                      Day {d.day_number} ({d.activities.length})
                    </button>
                  ))}
                </div>

                {currentDay && (
                  <>
                    <div className="flex items-center justify-between mb-2">
                      <SectionTitle>
                        Day {currentDay.day_number} {currentDay.date ? `· ${currentDay.date}` : ''}
                      </SectionTitle>
                      <span className="text-xs font-semibold text-teal-dark">
                        Est. {itin.preferred_currency} {Number(currentDay.total_estimated_cost).toLocaleString()}
                      </span>
                    </div>

                    {!currentDay.activities.length ? (
                      <div className="card text-center py-8 text-sm text-gray-500">
                        No activities scheduled for Day {currentDay.day_number}.
                        <button
                          onClick={() => setShowAdd(true)}
                          className="block mx-auto mt-3 text-teal font-semibold hover:underline"
                        >
                          + Add activity to Day {currentDay.day_number}
                        </button>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {currentDay.activities.map((act, idx) => (
                          <ActivityCard
                            key={act.id}
                            activity={act}
                            currency={itin.preferred_currency}
                            numDays={itin.num_days}
                            canMoveUp={idx > 0}
                            canMoveDown={idx < currentDay.activities.length - 1}
                            onMoveUp={() => moveActivity(currentDay, idx, -1)}
                            onMoveDown={() => moveActivity(currentDay, idx, 1)}
                            onUpdated={setItin}
                            onError={setError}
                          />
                        ))}
                      </div>
                    )}
                  </>
                )}
              </>
            )}
          </>
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function ItineraryMetaCard({ itin, onUpdated, onError }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle]     = useState(itin.title)
  const [notes, setNotes]     = useState(itin.notes ?? '')
  const [saving, setSaving]   = useState(false)

  useEffect(() => {
    setTitle(itin.title)
    setNotes(itin.notes ?? '')
  }, [itin])

  if (editing) {
    return (
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          setSaving(true)
          try {
            const upd = await api.put(`/api/itineraries/${itin.id}`, { title, notes })
            setEditing(false)
            onUpdated(upd)
          } catch (err) {
            onError(err.message)
          } finally {
            setSaving(false)
          }
        }}
        className="card mt-3 space-y-2.5"
      >
        <input className="input" value={title} onChange={e => setTitle(e.target.value)} required />
        <textarea className="textarea" rows={2} placeholder="Itinerary notes…" value={notes} onChange={e => setNotes(e.target.value)} />
        <div className="flex gap-2">
          <button type="submit" disabled={saving} className="btn-primary py-2 text-xs flex-1">Save</button>
          <button type="button" onClick={() => setEditing(false)} className="btn-ghost text-xs">Cancel</button>
        </div>
      </form>
    )
  }

  return (
    <div className="card mt-3 flex items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="font-bold text-sm text-navy truncate">{itin.title}</p>
        <p className="text-xs text-gray-500 mt-0.5">
          {itin.activities?.length ?? 0} total activities · Est. {itin.preferred_currency} {Number(itin.total_estimated_cost).toLocaleString()}
        </p>
        {itin.notes && <p className="text-xs text-gray-400 mt-1">{itin.notes}</p>}
      </div>
      <button onClick={() => setEditing(true)} className="text-xs font-semibold text-teal shrink-0 hover:underline">
        Edit
      </button>
    </div>
  )
}

function AddActivityForm({ itineraryId, numDays, defaultDay, onAdded, onError }) {
  const [form, setForm] = useState({
    title: '', day_number: defaultDay, activity_type: 'attraction',
    start_time: '09:00', end_time: '11:00', location_name: '',
    estimated_cost: 0, notes: '',
  })
  const [saving, setSaving] = useState(false)
  const set = k => e => setForm(f => ({ ...f, [k]: e.target.value }))

  useEffect(() => {
    setForm(f => ({ ...f, day_number: defaultDay }))
  }, [defaultDay])

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    try {
      const upd = await api.post(`/api/itineraries/${itineraryId}/activities`, {
        ...form,
        day_number: Number(form.day_number),
        estimated_cost: Number(form.estimated_cost || 0),
      })
      onAdded(upd)
    } catch (err) {
      onError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="card mt-3 space-y-3 border-teal/30">
      <p className="text-xs font-bold text-teal-dark uppercase tracking-wider">Add Activity</p>
      <input className="input" placeholder="Activity title *" value={form.title} onChange={set('title')} required />
      <div className="grid grid-cols-2 gap-2">
        <select className="select" value={form.day_number} onChange={set('day_number')}>
          {Array.from({ length: numDays }, (_, i) => i + 1).map(d => (
            <option key={d} value={d}>Day {d}</option>
          ))}
        </select>
        <select className="select" value={form.activity_type} onChange={set('activity_type')}>
          {ACTIVITY_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="label">Start Time</label>
          <input type="time" className="input" value={form.start_time} onChange={set('start_time')} />
        </div>
        <div>
          <label className="label">End Time</label>
          <input type="time" className="input" value={form.end_time} onChange={set('end_time')} />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <input className="input" placeholder="Location" value={form.location_name} onChange={set('location_name')} />
        <input type="number" className="input" placeholder="Est. cost" min={0} value={form.estimated_cost} onChange={set('estimated_cost')} />
      </div>
      <input className="input" placeholder="Notes (optional)" value={form.notes} onChange={set('notes')} />
      <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
        {saving ? 'Adding…' : '+ Add Activity'}
      </button>
    </form>
  )
}

function ActivityCard({ activity, currency, numDays, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onUpdated, onError }) {
  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState({
    title: activity.title,
    day_number: activity.day_number,
    activity_type: activity.activity_type,
    start_time: activity.start_time,
    end_time: activity.end_time,
    location_name: activity.location_name,
    estimated_cost: activity.estimated_cost,
    notes: activity.notes,
  })
  const [saving, setSaving] = useState(false)
  const set = k => e => setForm(f => ({ ...f, [k]: e.target.value }))

  if (editing) {
    return (
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          setSaving(true)
          try {
            const upd = await api.put(`/api/activities/${activity.id}`, {
              ...form,
              day_number: Number(form.day_number),
              estimated_cost: Number(form.estimated_cost || 0),
            })
            setEditing(false)
            onUpdated(upd)
          } catch (err) {
            onError(err.message)
          } finally {
            setSaving(false)
          }
        }}
        className="card space-y-2.5"
      >
        <input className="input" value={form.title} onChange={set('title')} required />
        <div className="grid grid-cols-3 gap-2">
          <select className="select" value={form.day_number} onChange={set('day_number')}>
            {Array.from({ length: numDays }, (_, i) => i + 1).map(d => <option key={d} value={d}>Day {d}</option>)}
          </select>
          <input type="time" className="input" value={form.start_time} onChange={set('start_time')} />
          <input type="time" className="input" value={form.end_time} onChange={set('end_time')} />
        </div>
        <div className="grid grid-cols-2 gap-2">
          <input className="input" placeholder="Location" value={form.location_name} onChange={set('location_name')} />
          <input type="number" className="input" min={0} value={form.estimated_cost} onChange={set('estimated_cost')} />
        </div>
        <div className="flex gap-2">
          <button type="submit" disabled={saving} className="btn-primary py-2 text-xs flex-1">Save</button>
          <button type="button" onClick={() => setEditing(false)} className="btn-ghost text-xs">Cancel</button>
        </div>
      </form>
    )
  }

  return (
    <div className="card py-3">
      <div className="flex items-start gap-3">
        <div className="w-9 h-9 rounded-xl bg-teal/10 flex items-center justify-center text-lg shrink-0">
          {TYPE_ICONS[activity.activity_type] ?? '📍'}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <p className="font-semibold text-sm text-navy truncate">{activity.title}</p>
            <Badge variant="teal">{activity.activity_type}</Badge>
          </div>
          <p className="text-xs text-gray-500 mt-0.5">
            {activity.start_time} – {activity.end_time}
            {activity.location_name ? ` · ${activity.location_name}` : ''}
          </p>
          {activity.notes && <p className="text-[11px] text-gray-400 mt-1">{activity.notes}</p>}
          <div className="flex items-center justify-between mt-2 pt-2 border-t border-gray-100">
            <span className="text-xs font-bold text-navy">
              {activity.estimated_cost > 0 ? `${currency} ${Number(activity.estimated_cost).toLocaleString()}` : 'Free / Included'}
            </span>
            <div className="flex items-center gap-2 text-xs">
              {canMoveUp && <button onClick={onMoveUp} className="px-1.5 py-0.5 rounded bg-gray-100 hover:bg-gray-200">↑</button>}
              {canMoveDown && <button onClick={onMoveDown} className="px-1.5 py-0.5 rounded bg-gray-100 hover:bg-gray-200">↓</button>}
              <button onClick={() => setEditing(true)} className="font-semibold text-teal hover:underline">Edit</button>
              <button
                onClick={async () => {
                  try {
                    const upd = await api.delete(`/api/activities/${activity.id}`)
                    onUpdated(upd)
                  } catch (e) { onError(e.message) }
                }}
                className="font-semibold text-risk hover:underline"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
