import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const ACCOM_TIERS = ['', 'Hostel / Women-Friendly Stay', 'Budget Friendly', 'Mid-Range Safe Stay', 'Comfort / Boutique']
const TRANS_MODES = ['', 'Train', 'Bus', 'Flight', 'Car', 'Cab']

export default function Simulator() {
  const [searchParams] = useSearchParams()
  const tripParam = searchParams.get('trip')

  const { data: trips, loading: tLoad, error: tErr } = useApi(() => api.get('/api/trips'))
  const [selectedTripId, setSelectedTripId] = useState(tripParam ? Number(tripParam) : null)

  const [inputs, setInputs] = useState({
    budget_delta: 0,
    extra_days: 0,
    travellers_delta: 0,
    departure_date_shift_days: 0,
    new_destination_name: '',
    new_accommodation_type: '',
    accommodation_pct_change: 0,
    new_transport_mode: '',
    transport_cost_delta: 0,
    emergency_expense: 0,
    economical_meals: false,
    weather_disruption: false,
    replace_expensive_activity: false,
    route_unavailable: false,
  })

  const [simResult, setSimResult] = useState(null)
  const [scenarios, setScenarios] = useState([])
  const [versions, setVersions]   = useState([])
  const [running, setRunning]     = useState(false)
  const [applying, setApplying]   = useState(false)
  const [scenName, setScenName]   = useState('')
  const [notice, setNotice]       = useState('')
  const [error, setError]         = useState('')

  useEffect(() => {
    if (!trips?.length) return
    if (tripParam && trips.some(t => t.id === Number(tripParam))) {
      setSelectedTripId(Number(tripParam))
    } else if (!selectedTripId || !trips.some(t => t.id === selectedTripId)) {
      setSelectedTripId(trips[0].id)
    }
  }, [trips, tripParam, selectedTripId])

  useEffect(() => {
    if (!selectedTripId) return
    setSimResult(null)
    Promise.all([
      api.get(`/api/trips/${selectedTripId}/scenarios`).catch(() => []),
      api.get(`/api/trips/${selectedTripId}/versions`).catch(() => []),
    ]).then(([sc, vr]) => {
      setScenarios(sc ?? [])
      setVersions(vr ?? [])
    })
  }, [selectedTripId])

  async function refreshHistory() {
    if (!selectedTripId) return
    const [sc, vr] = await Promise.all([
      api.get(`/api/trips/${selectedTripId}/scenarios`).catch(() => []),
      api.get(`/api/trips/${selectedTripId}/versions`).catch(() => []),
    ])
    setScenarios(sc ?? [])
    setVersions(vr ?? [])
  }

  async function handleSimulate(optimize = false) {
    if (!selectedTripId) return
    setError('')
    setNotice('')
    setRunning(true)
    try {
      const endpoint = optimize ? '/api/simulator/optimize' : '/api/simulator/run'
      const payload = {
        trip_id: selectedTripId,
        ...inputs,
        budget_delta: Number(inputs.budget_delta || 0),
        extra_days: Number(inputs.extra_days || 0),
        travellers_delta: Number(inputs.travellers_delta || 0),
        departure_date_shift_days: Number(inputs.departure_date_shift_days || 0),
        accommodation_pct_change: Number(inputs.accommodation_pct_change || 0),
        transport_cost_delta: Number(inputs.transport_cost_delta || 0),
        emergency_expense: Number(inputs.emergency_expense || 0),
        include_optimization_preview: true,
      }
      const res = await api.post(endpoint, payload)
      setSimResult(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setRunning(false)
    }
  }

  async function handleSaveScenario() {
    if (!simResult || !selectedTripId) return
    setError('')
    try {
      await api.post(`/api/trips/${selectedTripId}/scenarios`, {
        name: scenName.trim() || `Scenario (${new Date().toLocaleTimeString()})`,
        inputs,
        result: simResult,
      })
      setScenName('')
      setNotice('Scenario saved.')
      await refreshHistory()
    } catch (e) {
      setError(e.message)
    }
  }

  async function handleApply(useOptimized = false, scenarioId = null) {
    if (!selectedTripId) return
    setError('')
    setNotice('')
    setApplying(true)
    try {
      const payload = scenarioId
        ? { trip_id: selectedTripId, scenario_id: scenarioId, use_optimized: useOptimized }
        : { trip_id: selectedTripId, simulated_result: simResult, use_optimized: useOptimized }
      const res = await api.post('/api/simulator/apply', payload)
      setNotice(`Scenario applied! Version snapshot v${res.applied_version ?? '?'} created (actual expenses preserved).`)
      await refreshHistory()
    } catch (e) {
      setError(e.message)
    } finally {
      setApplying(false)
    }
  }

  if (tLoad) return <PageLoader />

  const setNum = k => e => setInputs(f => ({ ...f, [k]: Number(e.target.value) }))
  const setStr = k => e => setInputs(f => ({ ...f, [k]: e.target.value }))
  const setBool = k => e => setInputs(f => ({ ...f, [k]: e.target.checked }))

  return (
    <div className="page">
      <TopBar title="What-If Simulator" subtitle="Test trip & budget changes safely" />
      <div className="page-content">
        <ErrorBanner message={tErr || error} onDismiss={() => setError('')} />
        {notice && <div className="mt-3"><InfoBox variant="success">{notice}</InfoBox></div>}

        {!trips?.length ? (
          <EmptyState
            icon="🔮"
            title="No trips to simulate"
            body="Create a trip first to test budget, date, or disruption scenarios."
            action={<Link to="/trips/new" className="btn-primary block text-center">Plan a Trip</Link>}
          />
        ) : (
          <>
            <div className="mt-3">
              <label className="label">Trip to Simulate</label>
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

            {/* Simulator Inputs */}
            <div className="card mt-3 space-y-3">
              <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Scenario Parameters</p>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label">Budget Delta</label>
                  <input type="number" className="input" value={inputs.budget_delta} onChange={setNum('budget_delta')} />
                </div>
                <div>
                  <label className="label">Extra Days (+/-)</label>
                  <input type="number" className="input" value={inputs.extra_days} onChange={setNum('extra_days')} />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label">Travellers (+/-)</label>
                  <input type="number" className="input" value={inputs.travellers_delta} onChange={setNum('travellers_delta')} />
                </div>
                <div>
                  <label className="label">Shift Start (days)</label>
                  <input type="number" className="input" value={inputs.departure_date_shift_days} onChange={setNum('departure_date_shift_days')} />
                </div>
              </div>

              <div>
                <label className="label">Alternate Destination (optional)</label>
                <input className="input" placeholder="Leave blank to keep current" value={inputs.new_destination_name} onChange={setStr('new_destination_name')} />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label">Stay Tier</label>
                  <select className="select" value={inputs.new_accommodation_type} onChange={setStr('new_accommodation_type')}>
                    <option value="">Keep current</option>
                    {ACCOM_TIERS.filter(Boolean).map(t => <option key={t} value={t}>{t}</option>)}
                  </select>
                </div>
                <div>
                  <label className="label">Transport Mode</label>
                  <select className="select" value={inputs.new_transport_mode} onChange={setStr('new_transport_mode')}>
                    <option value="">Keep current</option>
                    {TRANS_MODES.filter(Boolean).map(m => <option key={m} value={m}>{m}</option>)}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label">Stay Cost % Change</label>
                  <input type="number" className="input" value={inputs.accommodation_pct_change} onChange={setNum('accommodation_pct_change')} />
                </div>
                <div>
                  <label className="label">Emergency Expense</label>
                  <input type="number" className="input" min={0} value={inputs.emergency_expense} onChange={setNum('emergency_expense')} />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-1 text-xs text-navy">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={inputs.economical_meals} onChange={setBool('economical_meals')} />
                  Economical meals
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={inputs.weather_disruption} onChange={setBool('weather_disruption')} />
                  Rain / indoor shift
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={inputs.replace_expensive_activity} onChange={setBool('replace_expensive_activity')} />
                  Budget attractions
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={inputs.route_unavailable} onChange={setBool('route_unavailable')} />
                  Route disruption
                </label>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-2">
                <button
                  onClick={() => handleSimulate(false)}
                  disabled={running}
                  className="btn-primary py-2.5 text-sm"
                >
                  {running ? 'Running…' : '🔮 Run What-If'}
                </button>
                <button
                  onClick={() => handleSimulate(true)}
                  disabled={running}
                  className="btn-secondary py-2.5 text-sm"
                >
                  ✨ Optimize
                </button>
              </div>
            </div>

            {/* Simulation Result */}
            {simResult && (
              <div className="mt-4 space-y-3">
                <SectionTitle>Simulation Impact</SectionTitle>
                <div className="grid grid-cols-2 gap-3">
                  <div className="card">
                    <p className="text-xs text-gray-500">Original Planned</p>
                    <p className="text-base font-bold text-navy mt-0.5">
                      {simResult.currency} {Number(simResult.baseline?.total_planned_expenses ?? 0).toLocaleString()}
                    </p>
                  </div>
                  <div className="card">
                    <p className="text-xs text-gray-500">Simulated Planned</p>
                    <p className={`text-base font-bold mt-0.5 ${
                      (simResult.deltas?.planned_expenses_diff ?? 0) > 0 ? 'text-risk' : 'text-safe'
                    }`}>
                      {simResult.currency} {Number(simResult.simulated?.total_planned_expenses ?? 0).toLocaleString()}
                    </p>
                    <p className="text-[11px] text-gray-400">
                      Delta: {(simResult.deltas?.planned_expenses_diff ?? 0) >= 0 ? '+' : ''}
                      {Number(simResult.deltas?.planned_expenses_diff ?? 0).toLocaleString()}
                    </p>
                  </div>
                </div>

                {simResult.applied_changes?.length > 0 && (
                  <div className="card space-y-1">
                    <p className="text-xs font-bold uppercase text-navy-lighter">Applied Changes</p>
                    {simResult.applied_changes.map((c, i) => (
                      <p key={i} className="text-xs text-navy">• {c}</p>
                    ))}
                  </div>
                )}

                {simResult.comparison?.length > 0 && (
                  <div className="card overflow-x-auto">
                    <p className="text-xs font-bold uppercase text-navy-lighter mb-2">Comparison</p>
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="text-left text-gray-400 border-b border-gray-100">
                          <th className="py-1.5 pr-2">Metric</th>
                          <th className="py-1.5 pr-2">Original</th>
                          <th className="py-1.5">Modified</th>
                        </tr>
                      </thead>
                      <tbody>
                        {simResult.comparison.map((row, idx) => (
                          <tr key={idx} className="border-b border-gray-50">
                            <td className="py-1.5 pr-2 font-medium text-navy">{row.Metric}</td>
                            <td className="py-1.5 pr-2 text-gray-500">{row.Original}</td>
                            <td className="py-1.5 font-semibold text-teal-dark">{row.Modified}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {simResult.optimized_alternative && (
                  <InfoBox variant="info">
                    <strong>Optimized Alternative Available:</strong> {simResult.currency}{' '}
                    {Number(simResult.optimized_alternative.budget_breakdown?.total_estimated_cost ?? 0).toLocaleString()}
                    {' '}({simResult.optimized_alternative.optimization_log?.join('; ')})
                  </InfoBox>
                )}

                {/* Save & Apply Actions */}
                <div className="card space-y-2">
                  <div className="flex gap-2">
                    <input
                      className="input flex-1"
                      placeholder="Scenario name…"
                      value={scenName}
                      onChange={e => setScenName(e.target.value)}
                    />
                    <button onClick={handleSaveScenario} className="btn-secondary w-auto px-4 py-2 text-xs">
                      Save
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      onClick={() => handleApply(false)}
                      disabled={applying}
                      className="btn-primary py-2.5 text-xs"
                    >
                      {applying ? 'Applying…' : 'Apply Simulated'}
                    </button>
                    {simResult.optimized_alternative && (
                      <button
                        onClick={() => handleApply(true)}
                        disabled={applying}
                        className="btn-secondary py-2.5 text-xs"
                      >
                        Apply Optimized
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Saved Scenarios */}
            {scenarios.length > 0 && (
              <>
                <SectionTitle>Saved Scenarios ({scenarios.length})</SectionTitle>
                <div className="space-y-2">
                  {scenarios.map(sc => (
                    <div key={sc.id} className="card py-3 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="font-semibold text-sm text-navy truncate">{sc.name}</p>
                        <div className="flex items-center gap-2 mt-0.5">
                          <Badge variant={sc.status === 'applied' ? 'safe' : 'teal'}>{sc.status}</Badge>
                          <span className="text-[11px] text-gray-400">{sc.created_at?.slice(0, 10)}</span>
                        </div>
                      </div>
                      <div className="flex gap-2 shrink-0">
                        <button
                          onClick={() => handleApply(false, sc.id)}
                          disabled={applying}
                          className="text-xs font-semibold text-teal hover:underline"
                        >
                          Apply
                        </button>
                        <button
                          onClick={async () => {
                            await api.delete(`/api/scenarios/${sc.id}`)
                            await refreshHistory()
                          }}
                          className="text-xs font-semibold text-risk hover:underline"
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}

            {/* Version Snapshots & Rollback */}
            {versions.length > 0 && (
              <>
                <SectionTitle>Trip Version Snapshots ({versions.length})</SectionTitle>
                <div className="space-y-2 mb-4">
                  {versions.map(v => (
                    <div key={v.id} className="card py-3 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="font-semibold text-sm text-navy truncate">v{v.version_number}: {v.label}</p>
                        <p className="text-[11px] text-gray-400">{v.created_at?.slice(0, 19).replace('T', ' ')}</p>
                      </div>
                      <button
                        onClick={async () => {
                          try {
                            await api.post(`/api/trips/${selectedTripId}/versions/${v.id}/restore`, {})
                            setNotice(`Restored version v${v.version_number}.`)
                            await refreshHistory()
                          } catch (e) { setError(e.message) }
                        }}
                        className="text-xs font-semibold text-lavender-dark hover:underline shrink-0"
                      >
                        Restore
                      </button>
                    </div>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </div>
      <BottomNav />
    </div>
  )
}
