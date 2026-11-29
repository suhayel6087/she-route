import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

function statusVariant(status) {
  if (status === 'live' || status === 'available') return 'safe'
  if (status === 'cached') return 'teal'
  if (status === 'partial') return 'caution'
  return 'risk'
}

export default function SafeStay() {
  const { data: trips, loading: tLoad } = useApi(() => api.get('/api/trips'))
  const { data: safetyProfile }        = useApi(() => api.get('/api/safety-profile'))

  const [selectedTripId, setSelectedTripId] = useState('')
  const [tripHotels, setTripHotels]         = useState([])
  const [searchQ, setSearchQ]               = useState('')
  const [searchRes, setSearchRes]           = useState([])
  const [searching, setSearching]           = useState(false)
  const [gpsBusy, setGpsBusy]               = useState(false)

  const [stayName, setStayName] = useState('')
  const [address, setAddress]   = useState('')
  const [lat, setLat]           = useState('')
  const [lon, setLon]           = useState('')
  const [radiusM, setRadiusM]   = useState(1500)

  const [evaluating, setEvaluating] = useState(false)
  const [result, setResult]         = useState(null)
  const [error, setError]           = useState('')

  // Load hotel options from a selected trip's auto-plan when chosen
  useEffect(() => {
    if (!selectedTripId) { setTripHotels([]); return }
    api.get(`/api/trips/${selectedTripId}/plan`)
      .then(pb => {
        const opts = (pb?.plan?.accommodation?.options ?? []).filter(h => h.name)
        setTripHotels(opts)
      })
      .catch(() => setTripHotels([]))
  }, [selectedTripId])

  async function handleSearch(e) {
    e.preventDefault()
    if (searchQ.trim().length < 2) return
    setSearching(true)
    setError('')
    try {
      const res = await api.get('/api/geo/search', { params: { q: searchQ.trim(), limit: 6 } })
      setSearchRes(res?.results ?? [])
      if (res?.available === false && res?.error) setError(res.error)
    } catch (err) {
      setError(err.message)
    } finally {
      setSearching(false)
    }
  }

  function handleFindNearbyGps() {
    if (!navigator.geolocation) {
      return setError('Geolocation is not supported by this browser.')
    }
    setGpsBusy(true)
    setError('')
    navigator.geolocation.getCurrentPosition(
      async pos => {
        try {
          const pl = await api.get('/api/geo/places', {
            params: { destination_name: 'Current Area', lat: pos.coords.latitude, lon: pos.coords.longitude },
          })
          const hotels = (pl?.hotels ?? []).filter(h => h.name)
          setTripHotels(hotels)
          if (!hotels.length) setError('No mapped hotels found near your GPS position via OpenStreetMap.')
        } catch (err) {
          setError(err.message)
        } finally {
          setGpsBusy(false)
        }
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

  async function runEvaluation({
    sName = stayName,
    sAddr = address,
    sLat = lat,
    sLon = lon,
    osmTags = {},
    bookingUrl = '',
    sourceHint = 'OpenStreetMap Search',
  } = {}) {
    if (!String(sName || '').trim()) {
      return setError('Enter or select an accommodation name to evaluate.')
    }
    setEvaluating(true)
    setError('')
    try {
      const res = await api.post('/api/safety/safestay', {
        stay_name: String(sName).trim(),
        address: String(sAddr || '').trim(),
        lat: sLat !== '' && sLat != null ? Number(sLat) : null,
        lon: sLon !== '' && sLon != null ? Number(sLon) : null,
        radius_m: Number(radiusM),
        osm_tags: osmTags,
        booking_url: bookingUrl,
        source_hint: sourceHint,
        trip_id: selectedTripId ? Number(selectedTripId) : null,
      })
      setResult(res)
    } catch (err) {
      setError(err.message)
    } finally {
      setEvaluating(false)
    }
  }

  if (tLoad) return <PageLoader />

  const reqs = safetyProfile?.accommodation_safety_reqs ?? []

  return (
    <div className="page">
      <TopBar title="SafeStay Evaluation" subtitle="Evidence-based accommodation safety check" />

      <div className="page-content">
        <ErrorBanner message={error} onDismiss={() => setError('')} />

        {/* User Preferences Summary */}
        <div className="card mt-3 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-bold uppercase text-navy-lighter">Your SafeStay Requirements</p>
            <Link to="/contacts" className="text-xs font-semibold text-teal hover:underline">Edit →</Link>
          </div>
          {!reqs.length ? (
            <p className="text-xs text-gray-500">
              No accommodation requirements configured yet. Add them in Trusted Contacts &amp; Safety to check matches automatically.
            </p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {reqs.map(r => <Badge key={r} variant="teal">{r}</Badge>)}
            </div>
          )}
        </div>

        {/* Source 1: Search or GPS */}
        <SectionTitle>Select or Search Accommodation</SectionTitle>
        <div className="card space-y-3">
          <div className="flex gap-2">
            <select
              className="select flex-1 text-xs"
              value={selectedTripId}
              onChange={e => setSelectedTripId(e.target.value)}
            >
              <option value="">Search Any Stay / Custom Location</option>
              {(trips ?? []).map(t => (
                <option key={t.id} value={t.id}>Trip: {t.title} ({t.destination_name})</option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleFindNearbyGps}
              disabled={gpsBusy}
              className="shrink-0 bg-navy text-white text-xs font-semibold px-3 py-2 rounded-xl"
            >
              {gpsBusy ? 'GPS…' : '📍 Nearby'}
            </button>
          </div>

          {tripHotels.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-[11px] font-bold uppercase text-gray-400">Available Properties ({tripHotels.length})</p>
              <div className="space-y-1.5 max-h-48 overflow-y-auto">
                {tripHotels.slice(0, 10).map((h, i) => (
                  <div key={i} className="bg-cream rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0">
                      <p className="font-semibold text-navy truncate">{h.name}</p>
                      <p className="text-[11px] text-gray-500 truncate">{h.accommodation_type || 'Stay'} · {h.location || 'OSM'}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setStayName(h.name)
                        setAddress(h.location || '')
                        setLat(h.lat ?? '')
                        setLon(h.lon ?? '')
                        runEvaluation({
                          sName: h.name,
                          sAddr: h.location || '',
                          sLat: h.lat,
                          sLon: h.lon,
                          osmTags: h.osm_tags || {},
                          bookingUrl: h.booking_url || '',
                          sourceHint: h.source || 'OpenStreetMap',
                        })
                      }}
                      className="shrink-0 bg-teal text-white font-semibold px-3 py-1.5 rounded-lg"
                    >
                      Evaluate
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          <form onSubmit={handleSearch} className="flex gap-2">
            <input
              className="input text-xs flex-1"
              placeholder="Search hotel, hostel, or street on OpenStreetMap…"
              value={searchQ}
              onChange={e => setSearchQ(e.target.value)}
            />
            <button type="submit" disabled={searching} className="btn-secondary w-auto px-3 py-2 text-xs">
              {searching ? '…' : 'Search'}
            </button>
          </form>

          {searchRes.length > 0 && (
            <div className="space-y-1 max-h-44 overflow-y-auto">
              {searchRes.map((it, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => {
                    setStayName(it.name || it.display_name?.split(',')[0] || '')
                    setAddress(it.display_name || '')
                    setLat(String(it.lat))
                    setLon(String(it.lon))
                    setSearchRes([])
                  }}
                  className="w-full text-left bg-cream hover:bg-teal/10 rounded-xl px-3 py-2 text-xs"
                >
                  <p className="font-semibold text-navy truncate">{it.name}</p>
                  <p className="text-[11px] text-gray-500 truncate">{it.display_name}</p>
                </button>
              ))}
            </div>
          )}

          <div className="space-y-2 pt-1 border-t border-gray-100">
            <input className="input text-xs" placeholder="Accommodation Name *" value={stayName} onChange={e => setStayName(e.target.value)} />
            <input className="input text-xs" placeholder="Address (optional)" value={address} onChange={e => setAddress(e.target.value)} />
            <div className="grid grid-cols-3 gap-2">
              <input type="number" step="any" className="input text-xs" placeholder="Lat" value={lat} onChange={e => setLat(e.target.value)} />
              <input type="number" step="any" className="input text-xs" placeholder="Lon" value={lon} onChange={e => setLon(e.target.value)} />
              <select className="select text-xs" value={radiusM} onChange={e => setRadiusM(Number(e.target.value))}>
                <option value={800}>800 m</option>
                <option value={1200}>1200 m</option>
                <option value={1500}>1500 m</option>
                <option value={2500}>2500 m</option>
              </select>
            </div>
            <button
              type="button"
              onClick={() => runEvaluation()}
              disabled={evaluating}
              className="btn-primary py-2.5 text-sm"
            >
              {evaluating ? 'Evaluating Evidence…' : '🛡️ Run SafeStay Assessment'}
            </button>
          </div>
        </div>

        {/* Assessment Output */}
        {result && <SafeStayReport data={result} />}
      </div>
      <BottomNav />
    </div>
  )
}

function SafeStayReport({ data }) {
  const sec  = data.security_and_reception || {}
  const sur  = data.surrounding_facilities || {}
  const tr   = data.transport_accessibility || {}
  const rev  = data.reviews_and_community || {}
  const miss = data.missing_information || []

  return (
    <div className="mt-4 space-y-3 mb-4">
      <SectionTitle>SafeStay Evidence Report</SectionTitle>

      <div className="card space-y-2.5 border-teal/30">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="font-bold text-base text-navy">{data.stay_name}</p>
            {data.address && <p className="text-xs text-gray-500 mt-0.5">{data.address}</p>}
          </div>
          <Badge variant={statusVariant(data.data_status)}>{String(data.data_status).toUpperCase()}</Badge>
        </div>

        <p className="text-[11px] text-gray-400">
          Radius: {data.radius_m} m · Lookup: <code>{data.facility_lookup_status}</code> · Retrieved: {String(data.retrieved_at || '').slice(0, 19).replace('T', ' ')} UTC
        </p>
        <p className="text-[11px] text-gray-500">
          <b>Sources:</b> {(data.data_sources || []).join(' · ')}
        </p>
      </div>

      {/* Security, Reception & Lighting */}
      <div className="card space-y-2 text-xs">
        <p className="font-bold uppercase text-navy-lighter tracking-wider">Security, Reception &amp; Lighting</p>
        <p><b>Opening Hours:</b> {sec.opening_hours}</p>
        <p><b>24/7 Reception Evidence:</b> {sec.reception_24_7_evidence}</p>
        <p><b>Phone:</b> {sec.phone} · <b>Wi-Fi:</b> {sec.internet_access} · <b>Wheelchair:</b> {sec.wheelchair}</p>
        <p><b>Street Lighting:</b> {sec.lighting_summary}</p>
        {sec.website && (
          <a href={sec.website} target="_blank" rel="noreferrer" className="text-teal font-semibold inline-block hover:underline">
            Open Property Website / Portal →
          </a>
        )}

        {sec.requirement_checks?.length > 0 && (
          <div className="pt-2 border-t border-gray-100 space-y-1.5">
            <p className="font-bold text-navy">Requirement Match Evidence</p>
            {sec.requirement_checks.map((rc, i) => (
              <div key={i} className="bg-cream rounded-lg px-2.5 py-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-navy">{rc.requirement}</span>
                  <Badge variant={rc.status === 'supported' ? 'safe' : (rc.status === 'not_supported' ? 'risk' : 'caution')}>
                    {rc.status.replaceAll('_', ' ')}
                  </Badge>
                </div>
                <p className="text-[11px] text-gray-500 mt-0.5">{rc.detail}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Surrounding Facilities */}
      <div className="card space-y-2.5">
        <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">Surrounding Facilities ({data.radius_m} m)</p>
        <div className="grid grid-cols-4 gap-1.5 text-center">
          <div className="bg-cream rounded-xl py-2"><p className="text-sm font-extrabold text-navy">{sur.police_count ?? 0}</p><p className="text-[10px] text-gray-500">Police</p></div>
          <div className="bg-cream rounded-xl py-2"><p className="text-sm font-extrabold text-navy">{sur.hospital_count ?? 0}</p><p className="text-[10px] text-gray-500">Medical</p></div>
          <div className="bg-cream rounded-xl py-2"><p className="text-sm font-extrabold text-navy">{sur.pharmacy_count ?? 0}</p><p className="text-[10px] text-gray-500">Pharma</p></div>
          <div className="bg-cream rounded-xl py-2"><p className="text-sm font-extrabold text-navy">{sur.transit_count ?? 0}</p><p className="text-[10px] text-gray-500">Transit</p></div>
        </div>
        <p className="text-xs text-gray-600">{tr.summary}</p>
        {tr.map_url && (
          <a href={tr.map_url} target="_blank" rel="noreferrer" className="text-xs font-semibold text-teal hover:underline">
            View Surrounding Area on OpenStreetMap →
          </a>
        )}

        {[
          ['🚓 Nearby Police', sur.police_stations],
          ['🏥 Nearby Hospitals / Clinics', sur.hospitals],
          ['💊 Nearby Pharmacies', sur.pharmacies],
          ['🚉 Nearby Transit', sur.public_transport],
        ].map(([title, list]) => list?.length > 0 && (
          <details key={title} className="text-xs pt-1">
            <summary className="font-semibold text-navy cursor-pointer">{title} ({list.length})</summary>
            <div className="mt-1.5 space-y-1">
              {list.map((it, idx) => (
                <div key={idx} className="bg-cream rounded-lg px-2.5 py-1.5 flex items-center justify-between gap-2">
                  <span className="truncate">{it.name} ({it.distance_m} m)</span>
                  {it.directions_url && (
                    <a href={it.directions_url} target="_blank" rel="noreferrer" className="text-teal font-semibold shrink-0">Walk</a>
                  )}
                </div>
              ))}
            </div>
          </details>
        ))}
      </div>

      {/* Community Reports */}
      <div className="card space-y-2 text-xs">
        <div className="flex items-center justify-between">
          <p className="font-bold uppercase text-navy-lighter tracking-wider">Community Reports</p>
          <div className="flex gap-1.5">
            <Badge variant="safe">{rev.verified_reports_count ?? 0} Verified</Badge>
            <Badge variant="caution">{rev.pending_reports_count ?? 0} Pending</Badge>
          </div>
        </div>
        <p className="text-gray-600">{rev.community_note}</p>
        <p className="text-[11px] text-gray-400">{rev.osm_listing_note}</p>
        {[...(rev.verified_reports || []), ...(rev.pending_reports || [])].map((r, i) => (
          <div key={i} className="bg-cream rounded-xl px-2.5 py-2 space-y-0.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-navy">{r.category} · {r.location_name}</span>
              <Badge variant={r.status === 'Verified' ? 'safe' : 'caution'}>{r.status}</Badge>
            </div>
            <p className="text-gray-600">{r.description}</p>
            <p className="text-[10px] text-gray-400">Observed: {String(r.observed_at || '').slice(0, 16).replace('T', ' ')}</p>
          </div>
        ))}
      </div>

      {/* Missing / Unavailable Information */}
      {miss.length > 0 && (
        <InfoBox variant="warn">
          <p className="font-bold mb-1">Missing or Unverified Evidence</p>
          <ul className="list-disc pl-4 space-y-0.5 text-xs">
            {miss.map((m, i) => <li key={i}>{m}</li>)}
          </ul>
        </InfoBox>
      )}

      <p className="text-[10px] text-gray-400">{data.disclaimer}</p>
    </div>
  )
}
