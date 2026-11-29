import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

function sanitizeCoords(raw) {
  if (!Array.isArray(raw)) return []
  const out = []
  for (const pt of raw) {
    if (!Array.isArray(pt) || pt.length < 2) continue
    const lat = Number(pt[0])
    const lon = Number(pt[1])
    if (Number.isFinite(lat) && Number.isFinite(lon) && lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) {
      out.push([lat, lon])
    }
  }
  return out
}

function makeEmojiIcon(emoji, borderColor) {
  return L.divIcon({
    className: '',
    html: `<div style="font-size:13px;background:#fff;border:2px solid ${borderColor};border-radius:50%;width:26px;height:26px;display:flex;align-items:center;justify-content:center;box-shadow:0 1px 4px rgba(0,0,0,.3)">${emoji}</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    popupAnchor: [0, -14],
  })
}

function makeEndpointIcon(emoji, bgColor) {
  return L.divIcon({
    className: '',
    html: `<div style="font-size:14px;background:${bgColor};color:#fff;border:2px solid #fff;border-radius:50%;width:30px;height:30px;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 6px rgba(0,0,0,.35)">${emoji}</div>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    popupAnchor: [0, -16],
  })
}

function escHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

const REPORT_CATEGORY_ICON = {
  'Poor lighting':           '💡',
  'Harassment concerns':     '⚠️',
  'Unsafe surroundings':     '🚨',
  'Transportation concerns': '🚌',
  'Public facility problems':'🏥',
  'Other safety concerns':   '📝',
}

function reportStatusColor(status) {
  if (status === 'Verified') return '#2E9E6B'
  if (status === 'Rejected') return '#D64550'
  return '#E8A317'
}

export default function LeafletMap({
  origin,
  destination,
  currentLocation,
  routeCoords,
  itineraryStops,
  safetyCtx,
  placesData,
  safeZoneData,
  layers,
  highlightedPlace,
  communityReports,
  pickedPin,
  onMapClick,
  onSelectReport,
  heightClass = 'h-[350px] sm:h-[430px]',
}) {
  const containerRef = useRef(null)
  const mapRef       = useRef(null)
  const overlayRef   = useRef(null)
  const lastFitSig   = useRef('')
  const onClickRef   = useRef(onMapClick)
  const onReportRef  = useRef(onSelectReport)

  useEffect(() => { onClickRef.current = onMapClick }, [onMapClick])
  useEffect(() => { onReportRef.current = onSelectReport }, [onSelectReport])

  // Initialize Leaflet map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return
    const map = L.map(containerRef.current, {
      center: [20.5937, 78.9629],
      zoom: 5,
      zoomControl: true,
      tap: true,
    })

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(map)

    const overlay = L.layerGroup().addTo(map)
    mapRef.current = map
    overlayRef.current = overlay

    map.on('click', (e) => {
      if (onClickRef.current) {
        onClickRef.current({ lat: Number(e.latlng.lat.toFixed(6)), lon: Number(e.latlng.lng.toFixed(6)) })
      }
    })

    const t = setTimeout(() => map.invalidateSize(), 150)
    return () => {
      clearTimeout(t)
      map.remove()
      mapRef.current = null
      overlayRef.current = null
    }
  }, [])

  // Update markers, route polyline, and bounds when data or layer toggles change
  useEffect(() => {
    const map = mapRef.current
    const overlay = overlayRef.current
    if (!map || !overlay) return

    overlay.clearLayers()
    const fitPoints = []

    const cleanRoute = sanitizeCoords(routeCoords)
    if (cleanRoute.length >= 2) {
      L.polyline(cleanRoute, {
        color: '#2F6FDE',
        weight: 5,
        opacity: 0.9,
      }).addTo(overlay)
      fitPoints.push(cleanRoute[0], cleanRoute[Math.floor(cleanRoute.length / 2)], cleanRoute[cleanRoute.length - 1])
    }

    if (origin?.lat != null && origin?.lon != null) {
      const pt = [Number(origin.lat), Number(origin.lon)]
      fitPoints.push(pt)
      L.marker(pt, { icon: makeEndpointIcon('▶', '#2E9E6B') })
        .bindPopup(`<b>Origin</b><br>${escHtml(origin.name || 'Start')}`)
        .addTo(overlay)
    }

    if (destination?.lat != null && destination?.lon != null) {
      const pt = [Number(destination.lat), Number(destination.lon)]
      fitPoints.push(pt)
      L.marker(pt, { icon: makeEndpointIcon('🏁', '#D64550') })
        .bindPopup(`<b>Destination</b><br>${escHtml(destination.name || 'Destination')}`)
        .addTo(overlay)
    }

    if (currentLocation?.lat != null && currentLocation?.lon != null) {
      const pt = [Number(currentLocation.lat), Number(currentLocation.lon)]
      fitPoints.push(pt)
      if (currentLocation.accuracy && currentLocation.accuracy < 5000) {
        L.circle(pt, {
          radius: currentLocation.accuracy,
          color: '#2563EB',
          fillColor: '#3B82F6',
          fillOpacity: 0.12,
          weight: 1,
        }).addTo(overlay)
      }
      L.circleMarker(pt, {
        radius: 8,
        color: '#ffffff',
        weight: 2.5,
        fillColor: '#2563EB',
        fillOpacity: 1,
      })
        .bindPopup(`<b>Your Current Location</b><br>${pt[0].toFixed(5)}, ${pt[1].toFixed(5)}`)
        .addTo(overlay)
    }

    if (pickedPin?.lat != null && pickedPin?.lon != null) {
      const pt = [Number(pickedPin.lat), Number(pickedPin.lon)]
      fitPoints.push(pt)
      L.marker(pt, { icon: makeEndpointIcon('📍', '#7C5CBF') })
        .bindPopup(`<b>Selected Report Location</b><br>${pt[0].toFixed(5)}, ${pt[1].toFixed(5)}`)
        .addTo(overlay)
    }

    // Planned itinerary stops
    for (let i = 0; i < (itineraryStops || []).length; i++) {
      const act = itineraryStops[i]
      if (act?.lat == null || act?.lon == null) continue
      const pt = [Number(act.lat), Number(act.lon)]
      fitPoints.push(pt)
      const icon = L.divIcon({
        className: '',
        html: `<div style="background:#7C5CBF;color:#fff;border:2px solid #fff;border-radius:12px;padding:1px 6px;font-size:10px;font-weight:700;white-space:nowrap;box-shadow:0 1px 4px rgba(0,0,0,.35)">D${escHtml(act.day_number ?? 1)}·#${i + 1}</div>`,
        iconSize: [44, 20],
        iconAnchor: [22, 10],
      })
      L.marker(pt, { icon })
        .bindPopup(`<b>${escHtml(act.title)}</b><br>Day ${escHtml(act.day_number ?? 1)} · ${escHtml(act.location_name || '')}`)
        .addTo(overlay)
    }

    function addEmojiGroup(items, emoji, color, fallbackCat) {
      for (const item of items || []) {
        if (item?.lat == null || item?.lon == null) continue
        const distTxt = item.distance_m != null
          ? `${item.distance_m} m`
          : (item.distance_km != null ? `${item.distance_km} km` : 'Nearby')
        const cat = item.category || item.accommodation_type || item.cuisine || fallbackCat
        const hrs = item.opening_hours ? `<br>Hours: ${escHtml(item.opening_hours)}` : ''
        L.marker([Number(item.lat), Number(item.lon)], { icon: makeEmojiIcon(emoji, color) })
          .bindPopup(
            `<b>${escHtml(item.name)}</b><br>${escHtml(cat)} · ${escHtml(distTxt)}${hrs}<br><i>${escHtml(item.source || 'OpenStreetMap')}</i>`
          )
          .addTo(overlay)
      }
    }

    function renderReportMarkers(list) {
      for (const rep of list) {
        if (rep?.lat == null || rep?.lon == null) continue
        const pt = [Number(rep.lat), Number(rep.lon)]
        if (Array.isArray(communityReports)) fitPoints.push(pt)
        const color = reportStatusColor(rep.status)
        const catIcon = REPORT_CATEGORY_ICON[rep.category] || '💬'
        const m = L.marker(pt, { icon: makeEmojiIcon(catIcon, color) })
          .bindPopup(
            `<b>${catIcon} ${escHtml(rep.category)}</b><br>` +
            `<span style="color:${color};font-weight:700">${escHtml(rep.status)}</span><br>` +
            `${escHtml(rep.location_name)}<br>` +
            `<small>${escHtml(String(rep.observed_at || '').slice(0, 16).replace('T', ' '))}</small>`
          )
          .addTo(overlay)
        m.on('click', () => {
          if (onReportRef.current) onReportRef.current(rep)
        })
      }
    }

    const activeLayers = layers || {}
    if (safetyCtx) {
      if (activeLayers.police)     addEmojiGroup(safetyCtx.police_stations, '🚓', '#2563EB', 'Police Station')
      if (activeLayers.hospitals)  addEmojiGroup(safetyCtx.hospitals, '🏥', '#DC2626', 'Hospital / Clinic')
      if (activeLayers.pharmacies) addEmojiGroup(safetyCtx.pharmacies, '💊', '#16A34A', 'Pharmacy')
      if (activeLayers.transit)    addEmojiGroup(safetyCtx.public_transport, '🚉', '#0891B2', 'Public Transport')

      if (activeLayers.reports && !Array.isArray(communityReports)) {
        const reps = safetyCtx.community_reports || {}
        renderReportMarkers([...(reps.verified || []), ...(reps.pending_unverified || [])])
      }
    }

    if (Array.isArray(communityReports) && activeLayers.reports !== false) {
      renderReportMarkers(communityReports)
    }

    if (placesData) {
      if (activeLayers.hotels) {
        addEmojiGroup((placesData.hotels || []).filter(h => h.verified_property !== false), '🏨', '#0D9488', 'Hotel')
      }
      if (activeLayers.restaurants) {
        addEmojiGroup(placesData.restaurants, '🍽️', '#D97706', 'Restaurant')
      }
      if (activeLayers.attractions) {
        const mergedAtt = [...(placesData.attractions || []), ...(safetyCtx?.attractions || [])]
        addEmojiGroup(mergedAtt, '🏛️', '#7C5CBF', 'Attraction')
      }
    }

    if (safeZoneData && activeLayers.safezones) {
      addEmojiGroup(safeZoneData.assistance_centres, '🛡️', '#0E7C86', 'Assistance Centre')
      addEmojiGroup(safeZoneData.busy_public_places, '📍', '#7C5CBF', 'Busy Public Hub')
    }

    if (highlightedPlace?.lat != null && highlightedPlace?.lon != null) {
      const pt = [Number(highlightedPlace.lat), Number(highlightedPlace.lon)]
      const marker = L.marker(pt, { icon: makeEndpointIcon('⭐', '#EA580C') })
        .bindPopup(
          `<b>${escHtml(highlightedPlace.name)}</b><br>${escHtml(highlightedPlace.category || 'Selected Place')}<br><i>${escHtml(highlightedPlace.source || 'OpenStreetMap')}</i>`
        )
        .addTo(overlay)
      map.setView(pt, 15, { animate: true })
      marker.openPopup()
      lastFitSig.current = `hi:${pt[0]}:${pt[1]}`
      return
    }

    // Fit map bounds only when key endpoints / route geometry / report list change
    const repSig = Array.isArray(communityReports) ? communityReports.map(r => r.id).join(',') : ''
    const fitSig = `${cleanRoute.length}|${origin?.lat ?? 'x'},${origin?.lon ?? 'x'}|${destination?.lat ?? 'x'},${destination?.lon ?? 'x'}|${currentLocation?.lat ?? 'x'},${currentLocation?.lon ?? 'x'}|${pickedPin?.lat ?? 'x'},${pickedPin?.lon ?? 'x'}|${repSig}`
    if (fitSig !== lastFitSig.current) {
      lastFitSig.current = fitSig
      if (fitPoints.length >= 2) {
        map.fitBounds(L.latLngBounds(fitPoints), { padding: [32, 32], maxZoom: 15 })
      } else if (fitPoints.length === 1) {
        map.setView(fitPoints[0], 14)
      }
    }
  }, [origin, destination, currentLocation, routeCoords, itineraryStops, safetyCtx, placesData, safeZoneData, layers, highlightedPlace, communityReports, pickedPin])

  return (
    <div className={`relative w-full ${heightClass} rounded-2xl overflow-hidden border border-gray-200 shadow-card bg-gray-100`}>
      <div ref={containerRef} className="w-full h-full z-0" />
    </div>
  )
}
