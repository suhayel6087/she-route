import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'
import LeafletMap from '../components/LeafletMap'

const SAFEZONE_CATEGORIES = [
  { key: 'police_stations',        label: '🚓 Police',             countKey: 'police' },
  { key: 'medical_and_pharmacies', label: '🏥 Medical & Pharma',   countKey: 'medical_and_pharmacies' },
  { key: 'assistance_centres',     label: '🏛️ Assistance & Civic', countKey: 'assistance_centres' },
  { key: 'transport_hubs',         label: '🚉 Transit Hubs',       countKey: 'transport_hubs' },
  { key: 'busy_public_places',     label: '📍 Busy Public Places', countKey: 'busy_public_places' },
]

function statusVariant(status) {
  if (status === 'live' || status === 'available') return 'safe'
  if (status === 'cached') return 'teal'
  if (status === 'partial') return 'caution'
  return 'risk'
}

export default function SafeZone() {
  const { data: trips, loading: tLoad }                         = useApi(() => api.get('/api/trips'))
  const { data: savedLocs, run: reloadSaved }                   = useApi(() => api.get('/api/saved-locations'))

  const [selectedTripId, setSelectedTripId] = useState('')
  const [searchQ, setSearchQ]               = useState('')
  const [searchRes, setSearchRes]           = useState([])
  const [searching, setSearching]           = useState(false)
  const [centerPt, setCenterPt]             = useState(null)
  const [radiusM, setRadiusM]               = useState(1500)

  const [szData, setSzData]                 = useState(null)
  const [loadingSz, setLoadingSz]           = useState(false)
  const [gpsBusy, setGpsBusy]               = useState(false)
  const [activeCat, setActiveCat]           = useState('police_stations')
  const [selectedPlace, setSelectedPlace]   = useState(null)

  const [busySave, setBusySave]             = useState(false)
  const [notice, setNotice]                 = useState('')
  const [error, setError]                   = useState('')

  useEffect(() => {
    if (!selectedTripId) return
    const trip = (trips || []).find(t => t.id === Number(selectedTripId))
    if (trip && trip.destination_lat != null && trip.destination_lon != null) {
      const pt = { name: trip.destination_name, lat: Number(trip.destination_lat), lon: Number(trip.destination_lon) }
      setCenterPt(pt)
      discoverForPoint(pt, radiusM)
    }
  }, [selectedTripId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function discoverForPoint(pt, rad = radiusM) {
    if (!pt) return
    setLoadingSz(true)
    setError('')
    setSelectedPlace(null)
    try {
      const res = await api.post('/api/safety/safezone', {
        lat: pt.lat,
        lon: pt.lon,
        radius_m: Number(rad),
      })
      setSzData(res)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoadingSz(false)
    }
  }

  async function handleSearch(e) {
    e.preventDefault()
    if (searchQ.trim().length < 2) return
    setSearching(true)
    setError('')
    try {
      const res = await api.get('/api/geo/search', { params: { q: searchQ.trim(), limit: 5 } })
      setSearchRes(res?.results ?? [])
      if (res?.available === false && res?.error) setError(res.error)
    } catch (err) {
      setError(err.message)
    } finally {
      setSearching(false)
    }
  }

  function handleUseGps() {
    if (!navigator.geolocation) {
      return setError('Geolocation is not supported by this browser.')
    }
    setGpsBusy(true)
    setError('')
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGpsBusy(false)
        const pt = { name: 'Current GPS Area', lat: Number(pos.coords.latitude.toFixed(6)), lon: Number(pos.coords.longitude.toFixed(6)) }
        setCenterPt(pt)
        discoverForPoint(pt, radiusM)
      },
      err => {
        setGpsBusy(false)
        setError(
          err.code === 1
            ? 'Location permission denied. Android Chrome requires HTTPS or localhost (via adb reverse) for GPS access.'
            : `GPS error: ${err.message}`
        )
      },
      { enableHighAccuracy: true, timeout: 10000 }
    )
  }

  async function handlePinToSaved(item) {
    setBusySave(true)
    setError('')
    setNotice('')
    try {
      await api.post('/api/saved-locations', {
        name: item.name,
        lat: item.lat,
        lon: item.lon,
        category: `safezone:${item.category || 'assistance'}`,
        address: `${item.distance_m ?? '?'} m from ${centerPt?.name || 'center'}`,
        notes: `Hours: ${item.opening_hours || 'Not listed'} · Source: ${item.source || 'OpenStreetMap'}`,
        source: item.source || 'OpenStreetMap',
      })
      setNotice(`Saved "${item.name}" to your pinned locations.`)
      await reloadSaved()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusySave(false)
    }
  }

  if (tLoad) return <PageLoader />

  const items = szData ? (szData[activeCat] ?? []) : []
  const savedKeys = new Set((savedLocs ?? []).map(s => `${s.name?.toLowerCase()}:${Number(s.lat).toFixed(4)}`))

  // Build synthetic safetyCtx so LeafletMap renders all SafeZone categories
  const mapSafetyCtx = szData ? {
    police_stations: szData.police_stations ?? [],
    hospitals: (szData.medical_and_pharmacies ?? []).filter(m => m.category !== 'Pharmacy'),
    pharmacies: (szData.medical_and_pharmacies ?? []).filter(m => m.category === 'Pharmacy'),
    public_transport: szData.transport_hubs ?? [],
    community_reports: szData.community_reports ?? { verified: [], pending_unverified: [] },
  } : null

  return (
    <div className="page">
      <TopBar title="SafeZone Discovery" subtitle="Nearby police, medical, civic & transit hubs" />

      <div className="page-content">
        <ErrorBanner message={error} onDismiss={() => setError('')} />
        {notice && <div className="mt-3"><InfoBox variant="success">{notice}</InfoBox></div>}

        {/* Location Picker */}
        <div className="card mt-3 space-y-2.5">
          <div className="flex gap-2">
            <select
              className="select flex-1 text-xs"
              value={selectedTripId}
              onChange={e => setSelectedTripId(e.target.value)}
            >
              <option value="">Search Any Area / Current GPS</option>
              {(trips ?? []).map(t => (
                <option key={t.id} value={t.id}>{t.title} ({t.destination_name})</option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleUseGps}
              disabled={gpsBusy}
              className="shrink-0 bg-navy text-white text-xs font-semibold px-3 py-2 rounded-xl"
            >
              {gpsBusy ? 'GPS…' : '📍 My GPS'}
            </button>
          </div>

          <form onSubmit={handleSearch} className="flex gap-2">
            <input
              className="input text-xs flex-1"
              placeholder="Search neighborhood, station, or city…"
              value={searchQ}
              onChange={e => setSearchQ(e.target.value)}
            />
            <select
              className="select w-24 text-xs"
              value={radiusM}
              onChange={e => {
                const r = Number(e.target.value)
                setRadiusM(r)
                if (centerPt) discoverForPoint(centerPt, r)
              }}
            >
              {[800, 1200, 1500, 2500, 4000].map(r => <option key={r} value={r}>{r} m</option>)}
            </select>
            <button type="submit" disabled={searching} className="btn-primary w-auto px-3 py-2 text-xs">
              {searching ? '…' : 'Go'}
            </button>
          </form>

          {searchRes.length > 0 && (
            <div className="space-y-1 max-h-40 overflow-y-auto">
              {searchRes.map((it, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => {
                    const pt = { name: it.name || it.display_name?.split(',')[0], lat: Number(it.lat), lon: Number(it.lon) }
                    setCenterPt(pt)
                    setSearchRes([])
                    discoverForPoint(pt, radiusM)
                  }}
                  className="w-full text-left bg-cream hover:bg-teal/10 rounded-xl px-3 py-2 text-xs"
                >
                  <p className="font-semibold text-navy truncate">{it.name}</p>
                  <p className="text-[11px] text-gray-500 truncate">{it.display_name}</p>
                </button>
              ))}
            </div>
          )}
        </div>

        {loadingSz && (
          <div className="mt-3"><Badge variant="teal">Discovering SafeZones via OpenStreetMap…</Badge></div>
        )}

        {!szData && !loadingSz ? (
          <EmptyState
            icon="🛡️"
            title="Choose an area to discover SafeZones"
            body="Select a trip destination, search an address, or tap 📍 My GPS above to load nearby police, medical, civic, and transit hubs."
          />
        ) : szData && (
          <>
            {/* Interactive Map */}
            <div className="mt-3">
              <LeafletMap
                destination={centerPt}
                safetyCtx={mapSafetyCtx}
                safeZoneData={szData}
                layers={{ police: true, hospitals: true, pharmacies: true, transit: true, reports: true, safezones: true }}
                highlightedPlace={selectedPlace}
                heightClass="h-[280px]"
              />
            </div>

            {/* Status & Source Card */}
            <div className="card mt-3 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <Badge variant={statusVariant(szData.data_status)}>{String(szData.data_status).toUpperCase()}</Badge>
                <span className="text-[11px] text-gray-400">
                  {szData.radius_m} m · {String(szData.retrieved_at || '').slice(0, 19).replace('T', ' ')} UTC
                </span>
              </div>
              <p className="text-[11px] text-gray-600"><b>Source:</b> {szData.facility_source}</p>
              {szData.overpass_error && (
                <details className="text-[11px] text-amber-800">
                  <summary className="cursor-pointer font-semibold">Overpass lookup diagnostics</summary>
                  <p className="mt-1">{szData.overpass_error}</p>
                </details>
              )}
              <p className="text-[10px] text-gray-400">{szData.disclaimer}</p>
            </div>

            {/* Category Tabs */}
            <SectionTitle>SafeZone Categories</SectionTitle>
            <div className="flex gap-1.5 overflow-x-auto no-scrollbar pb-2">
              {SAFEZONE_CATEGORIES.map(c => (
                <button
                  key={c.key}
                  onClick={() => setActiveCat(c.key)}
                  className={`shrink-0 px-3 py-2 rounded-xl text-xs font-bold border ${
                    activeCat === c.key ? 'bg-navy text-white border-navy' : 'bg-white text-gray-600 border-gray-200'
                  }`}
                >
                  {c.label} ({szData.counts?.[c.countKey] ?? szData[c.key]?.length ?? 0})
                </button>
              ))}
            </div>

            {/* Selected Location Details */}
            {selectedPlace && (
              <div className="card mt-2 border-teal/40 space-y-1.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <p className="font-bold text-sm text-navy">⭐ {selectedPlace.name}</p>
                  <button onClick={() => setSelectedPlace(null)} className="text-xs font-bold text-gray-400">✕</button>
                </div>
                <p className="text-gray-600">{selectedPlace.category} · {selectedPlace.distance_m} m away</p>
                <p className="text-gray-600"><b>Opening Hours:</b> {selectedPlace.opening_hours || 'Not listed in OSM'}</p>
                <p className="text-gray-500"><b>Source:</b> {selectedPlace.source} · <code>{selectedPlace.lat.toFixed(5)}, {selectedPlace.lon.toFixed(5)}</code></p>
                <div className="flex gap-2 pt-1">
                  {selectedPlace.directions_url && (
                    <a href={selectedPlace.directions_url} target="_blank" rel="noreferrer" className="btn-primary py-2 text-center text-xs flex-1">
                      🧭 Walk Directions
                    </a>
                  )}
                  <button
                    onClick={() => handlePinToSaved(selectedPlace)}
                    disabled={busySave}
                    className="btn-secondary py-2 text-xs flex-1"
                  >
                    📌 Save Location
                  </button>
                </div>
              </div>
            )}

            {/* Category List */}
            {!items.length ? (
              <div className="card text-xs text-gray-500 py-5 text-center mt-2">
                No mapped entries returned for this category within {szData.radius_m} m.
              </div>
            ) : (
              <div className="space-y-2 mt-2">
                {items.map((it, idx) => {
                  const isSaved = savedKeys.has(`${it.name?.toLowerCase()}:${Number(it.lat).toFixed(4)}`)
                  return (
                    <div key={`${it.name}-${idx}`} className="card py-3">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="font-semibold text-sm text-navy truncate">{it.name}</p>
                          <p className="text-xs text-gray-500 mt-0.5">
                            {it.category} · {it.distance_m} m · Hours: {it.opening_hours || 'Not listed'}
                          </p>
                          <p className="text-[10px] text-gray-400 mt-0.5">{it.source}</p>
                        </div>
                        <div className="flex flex-col gap-1.5 shrink-0">
                          <button
                            onClick={() => setSelectedPlace(it)}
                            className="px-2.5 py-1.5 rounded-lg bg-navy text-white text-[11px] font-semibold"
                          >
                            Map / Details
                          </button>
                          <button
                            onClick={() => handlePinToSaved(it)}
                            disabled={busySave || isSaved}
                            className="px-2.5 py-1.5 rounded-lg bg-teal/10 text-teal-dark text-[11px] font-semibold disabled:opacity-60"
                          >
                            {isSaved ? '✓ Saved' : '📌 Save'}
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </>
        )}

        {/* Saved / Pinned Locations Section */}
        {(savedLocs?.length ?? 0) > 0 && (
          <>
            <SectionTitle>Your Saved Locations ({savedLocs.length})</SectionTitle>
            <div className="space-y-2 mb-4">
              {savedLocs.map(loc => (
                <div key={loc.id} className="card py-2.5 flex items-center justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <p className="font-semibold text-navy truncate">📌 {loc.name}</p>
                    <p className="text-[11px] text-gray-500 truncate">{loc.category} · {loc.address || `${Number(loc.lat).toFixed(4)}, ${Number(loc.lon).toFixed(4)}`}</p>
                  </div>
                  <div className="flex gap-2 shrink-0">
                    <button
                      onClick={() => setSelectedPlace({ name: loc.name, lat: loc.lat, lon: loc.lon, category: loc.category, source: 'Saved Location' })}
                      className="text-teal font-semibold"
                    >
                      Show
                    </button>
                    <button
                      onClick={async () => {
                        await api.delete(`/api/saved-locations/${loc.id}`)
                        reloadSaved()
                      }}
                      className="text-risk font-semibold"
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
      <BottomNav />
    </div>
  )
}
