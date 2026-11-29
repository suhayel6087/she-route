import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'
import LeafletMap from '../components/LeafletMap'

const LAYER_CONFIG = [
  { key: 'police',      label: '🚓 Police',      defaultOn: true },
  { key: 'hospitals',   label: '🏥 Hospitals',   defaultOn: true },
  { key: 'pharmacies',  label: '💊 Pharmacies',  defaultOn: false },
  { key: 'transit',     label: '🚉 Transit',     defaultOn: false },
  { key: 'reports',     label: '💬 Reports',     defaultOn: true },
  { key: 'hotels',      label: '🏨 Hotels',      defaultOn: false },
  { key: 'restaurants', label: '🍽️ Dining',      defaultOn: false },
  { key: 'attractions', label: '🏛️ Attractions', defaultOn: true },
  { key: 'safezones',   label: '🛡️ SafeZones',   defaultOn: true },
]

const DEFAULT_LAYERS = Object.fromEntries(LAYER_CONFIG.map(l => [l.key, l.defaultOn]))
const RADII = [500, 800, 1200, 2000]

function statusVariant(status) {
  if (status === 'live' || status === 'available') return 'safe'
  if (status === 'cached') return 'teal'
  if (status === 'partial') return 'caution'
  return 'risk'
}

export default function MapSafety() {
  const [searchParams] = useSearchParams()
  const tripParam = searchParams.get('trip')

  const { data: trips, loading: tripsLoad, error: tripsErr } = useApi(() => api.get('/api/trips'))

  const [selectedTripId, setSelectedTripId] = useState(tripParam ? Number(tripParam) : null)
  const [radiusM, setRadiusM]               = useState(1200)
  const [origin, setOrigin]                 = useState(null)
  const [destination, setDestination]       = useState(null)
  const [currentLoc, setCurrentLoc]         = useState(null)
  const [itineraryStops, setItineraryStops] = useState([])

  const [routeRes, setRouteRes]             = useState(null)
  const [safetyCtx, setSafetyCtx]           = useState(null)
  const [placesData, setPlacesData]         = useState(null)
  const [safeZoneData, setSafeZoneData]     = useState(null)
  const [safeStayRes, setSafeStayRes]       = useState(null)

  const [layers, setLayers]                 = useState(DEFAULT_LAYERS)
  const [highlighted, setHighlighted]       = useState(null)
  const [selectedReport, setSelectedReport] = useState(null)
  const [activeTab, setActiveTab]           = useState('police')

  const [routeLoading, setRouteLoading]     = useState(false)
  const [safetyLoading, setSafetyLoading]   = useState(false)
  const [placesLoading, setPlacesLoading]   = useState(false)
  const [szLoading, setSzLoading]           = useState(false)
  const [gpsLoading, setGpsLoading]         = useState(false)

  const [showPlanner, setShowPlanner]       = useState(false)
  const [error, setError]                   = useState('')
  const [gpsMsg, setGpsMsg]                 = useState('')

  // Search box states
  const [searchTarget, setSearchTarget]     = useState('destination') // 'origin' | 'destination'
  const [searchQuery, setSearchQuery]       = useState('')
  const [searchResults, setSearchResults]   = useState([])
  const [searching, setSearching]           = useState(false)

  // Deduplicate corridor/places requests during the same load
  const lastLoadSig = useRef('')

  // Auto-select trip if ?trip= param present or pick first trip
  useEffect(() => {
    if (!trips?.length) return
    if (tripParam && trips.some(t => t.id === Number(tripParam))) {
      setSelectedTripId(Number(tripParam))
    } else if (selectedTripId === null && !destination && !origin) {
      setSelectedTripId(trips[0].id)
    }
  }, [trips, tripParam]) // eslint-disable-line react-hooks/exhaustive-deps

  // Load saved trip detail -> route + staged safety + places
  useEffect(() => {
    if (!selectedTripId) {
      setItineraryStops([])
      return
    }
    let cancelled = false
    setError('')
    api.get(`/api/trips/${selectedTripId}`)
      .then(detail => {
        if (cancelled) return
        const acts = detail?.itinerary?.activities ?? []
        setItineraryStops(acts)
        const src = detail.origin_lat != null && detail.origin_lon != null
          ? { name: detail.origin_name, lat: Number(detail.origin_lat), lon: Number(detail.origin_lon) }
          : null
        const dst = detail.destination_lat != null && detail.destination_lon != null
          ? { name: detail.destination_name, lat: Number(detail.destination_lat), lon: Number(detail.destination_lon) }
          : null
        setOrigin(src)
        setDestination(dst)
        setSafeZoneData(null)
        setSafeStayRes(null)
        setHighlighted(null)

        if (src || dst) {
          loadJourneyData({
            src,
            dst,
            rad: radiusM,
            tripId: selectedTripId,
            destName: detail.destination_name,
            depDate: detail.departure_date || '',
            numDays: Number(detail.num_days || 3),
            acts,
          })
        } else {
          setRouteRes(null)
          setSafetyCtx(null)
          setPlacesData(null)
          setError('Selected trip has missing coordinates. Use Search below to pick origin or destination.')
        }
      })
      .catch(e => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [selectedTripId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function loadJourneyData({ src, dst, rad, tripId = null, destName = '', depDate = '', numDays = 3, acts = [] }) {
    const sig = `${tripId || 0}|${src?.lat ?? 'x'},${src?.lon ?? 'x'}->${dst?.lat ?? 'x'},${dst?.lon ?? 'x'}|${rad}`
    if (lastLoadSig.current === sig) return
    lastLoadSig.current = sig

    // Stage 1: Fast route geometry (include_safety=false) so map renders promptly without waiting for Overpass
    let baseRoute = null
    if (src && dst) {
      setRouteLoading(true)
      try {
        baseRoute = await api.get('/api/geo/route', {
          params: {
            src_lat: src.lat,
            src_lon: src.lon,
            dst_lat: dst.lat,
            dst_lon: dst.lon,
            radius_m: rad,
            include_safety: 'false',
          },
        })
        setRouteRes(baseRoute)
      } catch (e) {
        setRouteRes({ available: false, error: e.message })
      } finally {
        setRouteLoading(false)
      }
    } else {
      setRouteRes(null)
    }

    // Stage 2: Load Safety Intelligence & Places asynchronously in parallel (non-blocking to map!)
    const target = dst || src
    if (target) {
      setSafetyLoading(true)
      const safetyPromise = (src && dst && baseRoute?.available)
        ? api.post('/api/geo/corridor-safety', {
            route_payload: baseRoute,
            radius_m: rad,
            include_attractions: true,
          }).then(full => {
            if (full?.recommended_route?.coords?.length >= 2) {
              setRouteRes(full)
            }
            setSafetyCtx(full?.safety_context ?? null)
          })
        : api.get('/api/geo/safety-intelligence', {
            params: { lat: target.lat, lon: target.lon, radius_m: rad },
          }).then(ctx => setSafetyCtx(ctx))

      safetyPromise
        .catch(e => {
          setSafetyCtx({
            overpass_available: false,
            facilities_available: false,
            facility_lookup_status: 'unavailable',
            data_status: 'unavailable',
            radius_m: rad,
            overpass_error: e.message,
            police_stations: [],
            hospitals: [],
            pharmacies: [],
            public_transport: [],
            lighting: { status: 'unavailable', error: e.message },
            community_reports: { verified: [], pending_unverified: [], verified_count: 0, pending_count: 0 },
          })
        })
        .finally(() => setSafetyLoading(false))

      // Reuse saved auto-plan venues before querying /api/geo/places to avoid redundant Overpass calls
      setPlacesLoading(true)
      ;(async () => {
        try {
          if (tripId) {
            const pb = await api.get(`/api/trips/${tripId}/plan`).catch(() => null)
            if (pb?.has_auto_plan && pb?.plan) {
              const pl = pb.plan
              const hotels = (pl.accommodation?.options ?? []).filter(h => h.verified_property)
              const restaurants = pl.dining?.restaurants ?? []
              const attractions = pl.attractions ?? []
              if (hotels.length || restaurants.length || attractions.length) {
                setPlacesData({
                  destination_name: destName || target.name,
                  center: { lat: target.lat, lon: target.lon },
                  source_status: pl.venue_source_status || 'Saved Trip Auto-Plan',
                  overpass_error: pl.overpass_error,
                  hotels,
                  restaurants,
                  attractions,
                })
                return
              }
            }
          }
          const pl = await api.get('/api/geo/places', {
            params: {
              destination_name: destName || target.name || 'Destination',
              lat: target.lat,
              lon: target.lon,
              departure_date: depDate,
              num_days: numDays,
            },
          })
          setPlacesData(pl)
        } catch (e) {
          setPlacesData({ hotels: [], restaurants: [], attractions: [], source_status: 'unavailable', overpass_error: e.message })
        } finally {
          setPlacesLoading(false)
        }
      })()
    }
  }

  async function handleSearch(e) {
    e.preventDefault()
    if (searchQuery.trim().length < 2) return
    setSearching(true)
    setError('')
    try {
      const res = await api.get('/api/geo/search', { params: { q: searchQuery.trim(), limit: 6 } })
      setSearchResults(res?.results ?? [])
      if (res?.available === false && res?.error) setError(res.error)
    } catch (e) {
      setError(e.message)
    } finally {
      setSearching(false)
    }
  }

  function applySearchResult(item) {
    const pt = { name: item.name || item.display_name?.split(',')[0], lat: Number(item.lat), lon: Number(item.lon) }
    setSearchResults([])
    setSearchQuery('')
    setHighlighted(null)
    setSafeZoneData(null)
    setSafeStayRes(null)
    lastLoadSig.current = ''

    const nextOrigin = searchTarget === 'origin' ? pt : origin
    const nextDest   = searchTarget === 'destination' ? pt : destination
    if (searchTarget === 'origin') setOrigin(pt)
    else setDestination(pt)

    loadJourneyData({
      src: nextOrigin,
      dst: nextDest,
      rad: radiusM,
      tripId: selectedTripId,
      destName: nextDest?.name || pt.name,
    })
  }

  function handleUseCurrentLocation(mode = 'inspect') {
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by this browser.')
      return
    }
    setGpsLoading(true)
    setGpsMsg('')
    setError('')
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGpsLoading(false)
        const gpsPt = {
          name: 'Current Location',
          lat: Number(pos.coords.latitude.toFixed(6)),
          lon: Number(pos.coords.longitude.toFixed(6)),
          accuracy: Math.round(pos.coords.accuracy || 0),
        }
        setCurrentLoc(gpsPt)
        setGpsMsg(`GPS acquired (${gpsPt.lat.toFixed(4)}, ${gpsPt.lon.toFixed(4)} ±${gpsPt.accuracy}m)`)
        lastLoadSig.current = ''
        if (mode === 'origin') {
          setOrigin(gpsPt)
          loadJourneyData({ src: gpsPt, dst: destination, rad: radiusM, tripId: selectedTripId, destName: destination?.name || '' })
        } else {
          // Fetch safety intelligence directly around user's current GPS coordinates
          setSafetyLoading(true)
          api.get('/api/geo/safety-intelligence', { params: { lat: gpsPt.lat, lon: gpsPt.lon, radius_m: radiusM } })
            .then(ctx => {
              setSafetyCtx(ctx)
              setHighlighted({ name: 'Your Current Location', lat: gpsPt.lat, lon: gpsPt.lon, category: 'GPS Position', source: 'Device Browser Geolocation' })
            })
            .catch(e => setError(e.message))
            .finally(() => setSafetyLoading(false))
        }
      },
      err => {
        setGpsLoading(false)
        if (err.code === 1) {
          setError('Location permission denied. Note: Android Chrome requires HTTPS or localhost (via adb reverse) for GPS access.')
        } else if (err.code === 2) {
          setError('Location unavailable from device GPS.')
        } else {
          setError(`Location lookup failed: ${err.message}`)
        }
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
    )
  }

  async function handleDiscoverSafeZones() {
    const target = destination || currentLoc || origin
    if (!target) return
    setSzLoading(true)
    setError('')
    try {
      const res = await api.post('/api/safety/safezone', {
        lat: target.lat,
        lon: target.lon,
        radius_m: Math.max(radiusM, 1200),
        origin_lat: origin?.lat ?? null,
        origin_lon: origin?.lon ?? null,
        places_data: placesData ?? null,
      })
      setSafeZoneData(res)
      setActiveTab('safezones')
    } catch (e) {
      setError(e.message)
    } finally {
      setSzLoading(false)
    }
  }

  async function handleSafeStayCheck(hotel) {
    setError('')
    try {
      const res = await api.post('/api/safety/safestay', {
        stay_name: hotel.name,
        address: hotel.location || '',
        lat: hotel.lat,
        lon: hotel.lon,
        radius_m: Math.max(radiusM, 1200),
        osm_tags: hotel.osm_tags || {},
        booking_url: hotel.booking_url || '',
        source_hint: hotel.source || '',
        trip_id: selectedTripId,
      })
      setSafeStayRes(res)
    } catch (e) {
      setError(e.message)
    }
  }

  if (tripsLoad) return <PageLoader />

  const recRoute = routeRes?.available && routeRes?.recommended_route?.coords?.length >= 2
    ? routeRes.recommended_route
    : null

  const dStatus = safetyCtx?.data_status || (safetyCtx?.overpass_available ? 'live' : 'unavailable')
  const lookupStatus = safetyCtx?.facility_lookup_status || 'unavailable'
  const lit = safetyCtx?.lighting || {}
  const reps = safetyCtx?.community_reports || { verified: [], pending_unverified: [], verified_count: 0, pending_count: 0 }

  const policeList   = safetyCtx?.police_stations ?? []
  const hospList     = safetyCtx?.hospitals ?? []
  const pharmList    = safetyCtx?.pharmacies ?? []
  const transitList  = safetyCtx?.public_transport ?? []
  const hotelList    = (placesData?.hotels ?? []).filter(h => h.verified_property !== false)
  const restList     = placesData?.restaurants ?? []
  const attList      = [...(placesData?.attractions ?? []), ...(safetyCtx?.attractions ?? [])]

  return (
    <div className="page">
      <TopBar
        title="Map & Safety"
        subtitle={destination ? `${origin ? origin.name + ' → ' : ''}${destination.name}` : 'Safety-aware explorer'}
        action={
          <button
            onClick={() => setShowPlanner(v => !v)}
            className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors"
          >
            {showPlanner ? 'Hide Controls' : 'Route / Search'}
          </button>
        }
      />

      <div className="page-content">
        <ErrorBanner message={tripsErr || error} onDismiss={() => setError('')} />

        {/* Quick GPS + Trip selector bar */}
        <div className="mt-3 space-y-2">
          <div className="flex gap-2">
            <select
              className="select flex-1 py-2.5 text-xs"
              value={selectedTripId ?? ''}
              onChange={e => {
                const v = e.target.value
                lastLoadSig.current = ''
                setSelectedTripId(v ? Number(v) : null)
              }}
            >
              <option value="">Custom Search / Current Location</option>
              {(trips ?? []).map(t => (
                <option key={t.id} value={t.id}>
                  {t.title} ({t.origin_name} → {t.destination_name})
                </option>
              ))}
            </select>
            <button
              onClick={() => handleUseCurrentLocation('inspect')}
              disabled={gpsLoading}
              className="shrink-0 bg-navy text-white text-xs font-semibold px-3 py-2.5 rounded-xl active:scale-95 transition-all disabled:opacity-60"
            >
              {gpsLoading ? 'GPS…' : '📍 My GPS'}
            </button>
          </div>
          {gpsMsg && <p className="text-[11px] text-teal-dark font-medium px-1">{gpsMsg}</p>}
        </div>

        {/* Collapsible Search & Radius Controls */}
        {showPlanner && (
          <div className="card mt-3 space-y-3 border-teal/30">
            <div className="flex items-center justify-between gap-2">
              <div className="flex gap-1.5">
                {['destination', 'origin'].map(tgt => (
                  <button
                    key={tgt}
                    type="button"
                    onClick={() => setSearchTarget(tgt)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize ${
                      searchTarget === tgt ? 'bg-navy text-white' : 'bg-gray-100 text-gray-600'
                    }`}
                  >
                    Set {tgt}
                  </button>
                ))}
              </div>
              <select
                className="select w-28 py-1.5 text-xs"
                value={radiusM}
                onChange={e => {
                  const nextR = Number(e.target.value)
                  setRadiusM(nextR)
                  lastLoadSig.current = ''
                  if (origin || destination) {
                    loadJourneyData({ src: origin, dst: destination, rad: nextR, tripId: selectedTripId, destName: destination?.name || '' })
                  }
                }}
              >
                {RADII.map(r => <option key={r} value={r}>{r} m</option>)}
              </select>
            </div>

            <form onSubmit={handleSearch} className="flex gap-2">
              <input
                className="input py-2.5 flex-1"
                placeholder={`Search ${searchTarget} (city, station, landmark)…`}
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
              />
              <button type="submit" disabled={searching} className="btn-primary w-auto px-4 py-2 text-xs">
                {searching ? '…' : 'Search'}
              </button>
            </form>

            {searchResults.length > 0 && (
              <div className="space-y-1.5 max-h-48 overflow-y-auto">
                {searchResults.map((item, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => applySearchResult(item)}
                    className="w-full text-left px-3 py-2 rounded-xl bg-cream hover:bg-teal/10 border border-gray-100 text-xs"
                  >
                    <p className="font-semibold text-navy truncate">{item.name}</p>
                    <p className="text-[11px] text-gray-500 truncate">{item.display_name}</p>
                  </button>
                ))}
              </div>
            )}

            <div className="flex items-center justify-between text-xs text-gray-500 pt-1">
              <span className="truncate">Start: <b>{origin?.name || 'None'}</b></span>
              <span className="truncate">End: <b>{destination?.name || 'None'}</b></span>
            </div>
            {destination && (
              <button
                type="button"
                onClick={() => handleUseCurrentLocation('origin')}
                disabled={gpsLoading}
                className="btn-secondary py-2 text-xs"
              >
                🧭 Route from My Current GPS Location
              </button>
            )}
          </div>
        )}

        {/* Loading chips (non-blocking — map stays interactive below) */}
        {(routeLoading || safetyLoading || placesLoading) && (
          <div className="flex flex-wrap gap-2 mt-2">
            {routeLoading  && <Badge variant="teal">Routing via OSRM…</Badge>}
            {safetyLoading && <Badge variant="purple">Loading safety facilities &amp; reports…</Badge>}
            {placesLoading && <Badge variant="gray">Loading nearby places…</Badge>}
          </div>
        )}

        {/* Highlighted pin banner */}
        {highlighted && (
          <div className="mt-2 flex items-center justify-between bg-caution/15 border border-caution/30 rounded-xl px-3 py-2 text-xs">
            <span className="font-medium text-navy truncate">⭐ Pinned: <b>{highlighted.name}</b></span>
            <button onClick={() => setHighlighted(null)} className="font-bold text-navy-lighter ml-2 shrink-0">Clear</button>
          </div>
        )}

        {/* Interactive Leaflet Map */}
        <div className="mt-3">
          <LeafletMap
            origin={origin}
            destination={destination}
            currentLocation={currentLoc}
            routeCoords={recRoute?.coords}
            itineraryStops={itineraryStops}
            safetyCtx={safetyCtx}
            placesData={placesData}
            safeZoneData={safeZoneData}
            layers={layers}
            highlightedPlace={highlighted}
            onSelectReport={setSelectedReport}
          />
        </div>

        {selectedReport && (
          <div className="card mt-2 border-caution/40 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <p className="font-bold text-xs text-navy truncate">
                💬 {selectedReport.category} — {selectedReport.location_name}
              </p>
              <button onClick={() => setSelectedReport(null)} className="text-xs font-bold text-gray-400">✕</button>
            </div>
            <div className="flex items-center gap-2">
              <Badge variant={selectedReport.status === 'Verified' ? 'safe' : 'caution'}>{selectedReport.status}</Badge>
              <span className="text-[11px] text-gray-400">
                Severity {selectedReport.severity}/3 · {String(selectedReport.observed_at || '').slice(0, 16).replace('T', ' ')}
              </span>
            </div>
            <p className="text-xs text-gray-600">{selectedReport.description}</p>
            {selectedReport.supporting_details && (
              <p className="text-[11px] text-gray-500">Details: {selectedReport.supporting_details}</p>
            )}
          </div>
        )}

        {/* Scrollable Layer Toggle Chips */}
        <div className="flex gap-1.5 overflow-x-auto no-scrollbar py-2.5">
          {LAYER_CONFIG.map(l => {
            const on = !!layers[l.key]
            return (
              <button
                key={l.key}
                onClick={() => setLayers(prev => ({ ...prev, [l.key]: !prev[l.key] }))}
                className={`shrink-0 px-3 py-1.5 rounded-full text-xs font-semibold border transition-colors ${
                  on
                    ? 'bg-navy text-white border-navy'
                    : 'bg-white text-gray-500 border-gray-200'
                }`}
              >
                {l.label}
              </button>
            )
          })}
        </div>
        <p className="text-[11px] text-gray-400 leading-snug">
          Interactive pins come from structured OpenStreetMap queries and community reports. Map background icons belong to OpenStreetMap tiles and are not counted as verified facilities.
        </p>

        {/* Recommended Route Summary */}
        {routeRes && !routeRes.available && (
          <div className="mt-3">
            <InfoBox variant="warn">
              Road routing unavailable ({routeRes.error || 'OSRM unreachable'}). Nearby places and safety intelligence remain available below.
            </InfoBox>
          </div>
        )}
        {recRoute && (
          <div className="card mt-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-xs font-bold uppercase text-teal-dark tracking-wider">Recommended Route</p>
                <p className="font-bold text-sm text-navy truncate mt-0.5">
                  {origin?.name || 'Origin'} → {destination?.name || 'Destination'}
                </p>
                <p className="text-xs text-gray-500 mt-1">
                  <b>{recRoute.distance_km} km</b> · ~<b>{Math.round(recRoute.duration_min)} min</b>
                  {routeRes?.route_is_cached ? ' · Cached OSRM' : ' · OSRM'}
                </p>
              </div>
              {origin && destination && (
                <a
                  href={`https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route=${origin.lat}%2C${origin.lon}%3B${destination.lat}%2C${destination.lon}`}
                  target="_blank"
                  rel="noreferrer"
                  className="shrink-0 bg-teal text-white text-xs font-semibold px-3 py-2 rounded-xl"
                >
                  Directions
                </a>
              )}
            </div>
          </div>
        )}

        {/* Women's Safety Intelligence Section */}
        <SectionTitle>Women's Safety Intelligence</SectionTitle>
        {!safetyCtx ? (
          <div className="card text-sm text-gray-500 py-5 text-center">
            Select a trip, search a destination, or tap <b>📍 My GPS</b> to inspect nearby facilities, lighting evidence, and community reports.
          </div>
        ) : (
          <div className="space-y-3">
            <div className="card">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Badge variant={statusVariant(dStatus)}>{String(dStatus).toUpperCase()}</Badge>
                  <span className="text-xs text-gray-500">Radius: {safetyCtx.radius_m || radiusM} m</span>
                </div>
                {safetyCtx.retrieved_at && (
                  <span className="text-[11px] text-gray-400">{String(safetyCtx.retrieved_at).slice(0, 19).replace('T', ' ')} UTC</span>
                )}
              </div>

              {/* Honest availability warnings */}
              {lookupStatus === 'unavailable' && (
                <p className="mt-2.5 text-xs text-risk bg-risk/10 rounded-xl px-3 py-2">
                  External facility lookup is currently unavailable (no cached snapshot found). Displayed 0 counts mean retrieval failed, NOT absence of facilities.
                </p>
              )}
              {lookupStatus === 'fallback_zero_results' && (
                <p className="mt-2.5 text-xs text-amber-800 bg-caution/15 rounded-xl px-3 py-2">
                  Overpass timed out and limited Nominatim fallback returned 0 results. Zero fallback results do NOT prove no facilities exist nearby.
                </p>
              )}
              {lookupStatus === 'live_zero_results' && (
                <p className="mt-2.5 text-xs text-teal-dark bg-teal/10 rounded-xl px-3 py-2">
                  Live Overpass query succeeded and returned 0 mapped POIs in OpenStreetMap (absence of records does not confirm safety).
                </p>
              )}
              {(safetyCtx.is_cached || lookupStatus === 'cached') && (
                <p className="mt-2.5 text-xs text-teal-dark bg-teal/10 rounded-xl px-3 py-2">
                  Showing cached OpenStreetMap snapshot ({safetyCtx.facility_source || 'Cache'}) — not live-verified right now.
                </p>
              )}

              {/* Facility counts */}
              <div className="grid grid-cols-5 gap-1.5 mt-3 text-center">
                <MiniStat label="Police"  value={policeList.length}  unavail={!safetyCtx.facilities_available && !safetyCtx.overpass_available} />
                <MiniStat label="Medical" value={hospList.length}    unavail={!safetyCtx.facilities_available && !safetyCtx.overpass_available} />
                <MiniStat label="Pharma"  value={pharmList.length}   unavail={!safetyCtx.facilities_available && !safetyCtx.overpass_available} />
                <MiniStat label="Transit" value={transitList.length} unavail={!safetyCtx.facilities_available && !safetyCtx.overpass_available} />
                <MiniStat
                  label="Lit Tag"
                  value={
                    lit.status === 'available' || lit.status === 'cached'
                      ? `${lit.lit_pct_of_tagged}%`
                      : (lit.status === 'no_tagged_ways' ? 'Unmapped' : 'N/A')
                  }
                />
              </div>

              <p className="text-[11px] text-gray-500 mt-2.5">
                {lit.status === 'no_tagged_ways' && '💡 No OSM `lit` road tags mapped here (unmapped does not mean dark/unlit). '}
                {lit.status === 'unavailable' && '💡 Street lighting lookup unavailable (not assumed unlit). '}
                {(lit.status === 'available' || lit.status === 'cached') && `💡 Street lighting: ${lit.lit_yes_ways} lit=yes, ${lit.lit_no_ways} lit=no${lit.is_cached ? ' (cached)' : ''}. `}
                OpenStreetMap listings never verify live 24/7 staffing or generate a safety score.
              </p>
            </div>

            {/* Community Reports — Verified vs Pending Review */}
            <div className="card space-y-2.5">
              <div className="flex items-center justify-between">
                <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">Community Safety Reports</p>
                <div className="flex gap-1.5">
                  <Badge variant="safe">{reps.verified_count ?? 0} Verified</Badge>
                  <Badge variant="caution">{reps.pending_count ?? 0} Pending</Badge>
                </div>
              </div>

              {!(reps.verified?.length || reps.pending_unverified?.length) ? (
                <p className="text-xs text-gray-500">
                  0 community reports within {safetyCtx.radius_m || radiusM} m. Absence of reports does <b>not</b> confirm an area is safe or incident-free.
                </p>
              ) : (
                <div className="space-y-2">
                  {(reps.verified ?? []).map(r => (
                    <ReportItem key={`v-${r.id}`} report={r} verified />
                  ))}
                  {(reps.pending_unverified ?? []).map(r => (
                    <ReportItem key={`p-${r.id}`} report={r} verified={false} />
                  ))}
                </div>
              )}

              <div className="pt-1 flex justify-end">
                <Link to="/community" className="text-xs font-semibold text-teal hover:underline">
                  View All / Submit Report →
                </Link>
              </div>
            </div>

            {/* SafeZone On-Demand Button + Full Ecosystem Links */}
            <div className="grid grid-cols-3 gap-2">
              <button
                onClick={handleDiscoverSafeZones}
                disabled={szLoading}
                className="btn-secondary py-2 text-xs col-span-2"
              >
                {szLoading ? 'Loading SafeZones…' : '🛡️ Load SafeZones Here'}
              </button>
              <Link to="/safezone" className="btn-secondary py-2 text-xs text-center flex items-center justify-center">
                SafeZone →
              </Link>
            </div>
            <div className="flex justify-end">
              <Link to="/safestay" className="text-xs font-semibold text-teal hover:underline">
                Open SafeStay Accommodation Check →
              </Link>
            </div>
          </div>
        )}

        {/* Explore Nearby Facilities & Places Tabs */}
        <SectionTitle>Nearby Facilities &amp; Places</SectionTitle>
        <div className="flex gap-1.5 overflow-x-auto no-scrollbar pb-2">
          {[
            { id: 'police',      label: `🚓 Police (${policeList.length})` },
            { id: 'hospitals',   label: `🏥 Medical (${hospList.length})` },
            { id: 'pharmacies',  label: `💊 Pharma (${pharmList.length})` },
            { id: 'transit',     label: `🚉 Transit (${transitList.length})` },
            { id: 'hotels',      label: `🏨 Hotels (${hotelList.length})` },
            { id: 'restaurants', label: `🍽️ Dining (${restList.length})` },
            { id: 'attractions', label: `🏛️ Sights (${attList.length})` },
            ...(safeZoneData ? [{ id: 'safezones', label: `🛡️ SafeZones (${(safeZoneData.counts?.assistance_centres ?? 0) + (safeZoneData.counts?.busy_public_places ?? 0)})` }] : []),
          ].map(t => (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id)}
              className={`shrink-0 px-3 py-2 rounded-xl text-xs font-bold border ${
                activeTab === t.id ? 'bg-navy text-white border-navy' : 'bg-white text-gray-600 border-gray-200'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="space-y-2.5 mt-1">
          {activeTab === 'police'     && <PlaceList items={policeList}  apiOk={!!(safetyCtx?.facilities_available || safetyCtx?.overpass_available)} emptyUnavail="Police lookup incomplete/unavailable (check Technical Diagnostics)." onPin={setHighlighted} />}
          {activeTab === 'hospitals'  && <PlaceList items={hospList}    apiOk={!!(safetyCtx?.facilities_available || safetyCtx?.overpass_available)} emptyUnavail="Hospital lookup incomplete/unavailable." onPin={setHighlighted} />}
          {activeTab === 'pharmacies' && <PlaceList items={pharmList}   apiOk={!!(safetyCtx?.facilities_available || safetyCtx?.overpass_available)} emptyUnavail="Pharmacy lookup incomplete/unavailable." onPin={setHighlighted} />}
          {activeTab === 'transit'    && <PlaceList items={transitList} apiOk={!!(safetyCtx?.facilities_available || safetyCtx?.overpass_available)} emptyUnavail="Transit lookup incomplete/unavailable." onPin={setHighlighted} />}
          {activeTab === 'hotels'     && (
            <>
              <PlaceList
                items={hotelList}
                apiOk={placesData?.source_status !== 'unavailable'}
                emptyUnavail="Hotel discovery currently unavailable."
                onPin={setHighlighted}
                onSafeStay={handleSafeStayCheck}
              />
              {safeStayRes && <SafeStayCard data={safeStayRes} onClose={() => setSafeStayRes(null)} />}
            </>
          )}
          {activeTab === 'restaurants' && <PlaceList items={restList} apiOk={placesData?.source_status !== 'unavailable'} emptyUnavail="Dining discovery currently unavailable." onPin={setHighlighted} />}
          {activeTab === 'attractions' && <PlaceList items={attList}  apiOk={placesData?.source_status !== 'unavailable' || !!safetyCtx?.overpass_available} emptyUnavail="Attractions lookup unavailable." onPin={setHighlighted} />}
          {activeTab === 'safezones'   && safeZoneData && (
            <div className="space-y-2.5">
              <InfoBox variant="info">{safeZoneData.disclaimer}</InfoBox>
              <PlaceList
                items={[...(safeZoneData.assistance_centres ?? []), ...(safeZoneData.busy_public_places ?? [])]}
                apiOk
                emptyUnavail="No assistance or busy public hubs retrieved."
                onPin={setHighlighted}
              />
            </div>
          )}
        </div>

        {/* Expandable Technical Diagnostics */}
        <details className="card mt-5 mb-4">
          <summary className="text-xs font-bold uppercase text-navy-lighter tracking-wider cursor-pointer">
            🔧 Technical Diagnostics &amp; Data Provenance
          </summary>
          <div className="mt-3 space-y-1.5 text-xs text-gray-600">
            {safetyCtx ? (
              <>
                <p><b>Facility Source:</b> {safetyCtx.data_provenance?.official_public || safetyCtx.facility_source || 'Unavailable'}</p>
                <p><b>Lighting Query:</b> {safetyCtx.data_provenance?.lighting || lit.status || 'Unavailable'}</p>
                <p><b>Verified Reports:</b> {safetyCtx.data_provenance?.verified_community || `${reps.verified_count ?? 0} verified`}</p>
                <p><b>Pending Moderation:</b> {safetyCtx.data_provenance?.unverified_community || `${reps.pending_count ?? 0} pending`}</p>
                <p className="break-words"><b>Overpass Diagnostics:</b> <code>{safetyCtx.overpass_error || 'None'}</code></p>
                {safetyCtx.samples_checked?.length > 0 && (
                  <div className="pt-2 space-y-1">
                    {safetyCtx.samples_checked.map((s, i) => (
                      <div key={i} className="bg-cream rounded-lg px-2.5 py-1.5 text-[11px]">
                        <b>{s.label}:</b> {s.lookup_status} · Police {s.police}, Med {s.hospitals}, Pharm {s.pharmacies}, Transit {s.transit} · Light: {s.lighting_status}
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p>No external diagnostic run recorded yet.</p>
            )}
            {placesData && (
              <p className="pt-1"><b>Places Status:</b> <code>{placesData.source_status || 'N/A'}</code> · Note: <code>{placesData.overpass_error || 'None'}</code></p>
            )}
          </div>
        </details>
      </div>
      <BottomNav />
    </div>
  )
}

function MiniStat({ label, value, unavail }) {
  return (
    <div className="rounded-xl bg-cream py-2 px-1">
      <p className={`text-sm font-extrabold ${unavail ? 'text-gray-400' : 'text-navy'}`}>{value}</p>
      <p className="text-[10px] text-gray-500">{label}</p>
    </div>
  )
}

function ReportItem({ report, verified }) {
  return (
    <div className="rounded-xl border border-gray-100 bg-cream px-3 py-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-navy truncate">{report.category} · {report.location_name}</span>
        <Badge variant={verified ? 'safe' : 'caution'}>
          {verified ? 'Verified' : 'Pending Review (Unverified)'}
        </Badge>
      </div>
      <p className="text-gray-600 mt-1">{report.description}</p>
      <p className="text-[10px] text-gray-400 mt-1">
        Observed: {String(report.observed_at || '').slice(0, 16).replace('T', ' ')}
        {report.distance_m != null ? ` · ${report.distance_m} m away` : ''}
      </p>
    </div>
  )
}

function PlaceList({ items, apiOk, emptyUnavail, onPin, onSafeStay }) {
  if (!items?.length) {
    return (
      <div className="card text-xs text-gray-500 py-5 text-center">
        {apiOk
          ? 'Query succeeded with 0 mapped OpenStreetMap entries in this category (absence of listings does not confirm none exist).'
          : emptyUnavail}
      </div>
    )
  }
  return (
    <div className="space-y-2">
      {items.slice(0, 15).map((item, idx) => {
        const distTxt = item.distance_m != null
          ? `${item.distance_m} m`
          : (item.distance_km != null ? `${item.distance_km} km` : '')
        const cat = item.category || item.accommodation_type || item.cuisine || 'Place'
        const osmUrl = item.directions_url || item.booking_url || (
          item.lat != null && item.lon != null
            ? `https://www.openstreetmap.org/?mlat=${item.lat}&mlon=${item.lon}#map=16/${item.lat}/${item.lon}`
            : ''
        )
        return (
          <div key={`${item.name}-${idx}`} className="card py-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-semibold text-sm text-navy truncate">{item.name}</p>
                <p className="text-xs text-gray-500 mt-0.5">
                  {cat}{distTxt ? ` · ${distTxt}` : ''}
                </p>
                {item.opening_hours && (
                  <p className="text-[11px] text-gray-400 mt-0.5">Hours: {item.opening_hours}</p>
                )}
                <p className="text-[10px] text-gray-400 mt-0.5">Source: {item.source || 'OpenStreetMap'}</p>
              </div>
              <div className="flex flex-col gap-1.5 shrink-0">
                {item.lat != null && item.lon != null && (
                  <button
                    onClick={() => onPin({ name: item.name, lat: item.lat, lon: item.lon, category: cat, source: item.source })}
                    className="px-2.5 py-1.5 rounded-lg bg-navy text-white text-[11px] font-semibold"
                  >
                    Pin
                  </button>
                )}
                {osmUrl && (
                  <a
                    href={osmUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="px-2.5 py-1.5 rounded-lg bg-teal/10 text-teal-dark text-[11px] font-semibold text-center"
                  >
                    Open
                  </a>
                )}
                {onSafeStay && item.lat != null && (
                  <button
                    onClick={() => onSafeStay(item)}
                    className="px-2.5 py-1.5 rounded-lg bg-lavender/15 text-lavender-dark text-[11px] font-semibold"
                  >
                    SafeStay
                  </button>
                )}
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function SafeStayCard({ data, onClose }) {
  const sec = data.security_and_reception || {}
  const sur = data.surrounding_facilities || {}
  const rev = data.reviews_and_community || {}
  return (
    <div className="card border-lavender/40 space-y-2 mt-2">
      <div className="flex items-center justify-between gap-2">
        <p className="font-bold text-sm text-navy truncate">🛡️ SafeStay: {data.stay_name}</p>
        <button onClick={onClose} className="text-xs text-gray-400 font-bold">✕</button>
      </div>
      <div className="flex items-center gap-2">
        <Badge variant={statusVariant(data.data_status)}>{String(data.data_status || 'unavailable').toUpperCase()}</Badge>
        <span className="text-[11px] text-gray-400">{String(data.retrieved_at || '').slice(0, 19)} UTC</span>
      </div>
      <p className="text-xs text-gray-600">
        <b>Reception:</b> {sec.reception_24_7_evidence} · <b>Lighting:</b> {sec.lighting_summary}
      </p>
      <p className="text-xs text-gray-600">
        <b>Nearby ({data.radius_m} m):</b> {sur.police_count ?? 0} police, {sur.hospital_count ?? 0} medical, {sur.pharmacy_count ?? 0} pharma, {sur.transit_count ?? 0} transit
      </p>
      <p className="text-xs text-gray-600"><b>Community:</b> {rev.community_note}</p>
      {data.missing_information?.length > 0 && (
        <ul className="list-disc pl-4 text-[11px] text-amber-700 space-y-0.5">
          {data.missing_information.map((m, i) => <li key={i}>{m}</li>)}
        </ul>
      )}
      <p className="text-[10px] text-gray-400">{data.disclaimer}</p>
    </div>
  )
}
