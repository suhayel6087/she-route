import { useParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader } from '../components/UI'
import TopBar from '../components/TopBar'

export default function SOSShare() {
  const { token } = useParams()
  const { data: ev, loading, error } = useApi(() => api.get(`/api/sos/share/${token}`), { deps: [token] })

  if (loading) return <PageLoader />

  return (
    <div className="page">
      <TopBar title="SHE-Route Emergency Status" subtitle="Read-only trusted contact link" back />
      <div className="page-content space-y-3 mt-2">
        <ErrorBanner message={error} />
        {ev && (
          <>
            <InfoBox variant="info">{ev.capability_note}</InfoBox>
            <div className="card space-y-2.5 border-risk/30">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-xs text-gray-500">Traveler</p>
                  <p className="font-bold text-base text-navy">{ev.traveler_name}</p>
                </div>
                <Badge variant={ev.status === 'active' ? 'risk' : (ev.status === 'resolved' ? 'safe' : 'gray')}>
                  {String(ev.status).toUpperCase()}
                </Badge>
              </div>
              <p className="text-xs text-gray-600">
                <b>Activated:</b> {String(ev.activated_at).slice(0, 19).replace('T', ' ')} UTC · Mode: {String(ev.sos_mode || 'silent').toUpperCase()} ({ev.activation_mode})
              </p>
              {ev.resolved_at && (
                <p className="text-xs text-safe font-semibold">
                  Closed at: {String(ev.resolved_at).slice(0, 19).replace('T', ' ')} UTC
                </p>
              )}
              {ev.note && <p className="text-xs bg-cream rounded-xl p-2.5 text-navy"><b>Note:</b> {ev.note}</p>}

              {ev.lat != null && ev.lon != null ? (
                <div className="bg-teal/10 rounded-xl p-3 text-xs space-y-1">
                  <p className="font-bold text-teal-dark">
                    📍 {ev.location_label || 'Reported Location'} ({ev.location_status})
                  </p>
                  <p>
                    <code>{ev.lat.toFixed(5)}, {ev.lon.toFixed(5)}</code>
                    {ev.accuracy_m != null ? ` (±${ev.accuracy_m} m)` : ''}
                  </p>
                  <p className="text-[11px] text-gray-500">Timestamp: {String(ev.location_timestamp || ev.activated_at).slice(0, 19).replace('T', ' ')} UTC</p>
                  <a
                    href={`https://www.openstreetmap.org/?mlat=${ev.lat}&mlon=${ev.lon}#map=16/${ev.lat}/${ev.lon}`}
                    target="_blank"
                    rel="noreferrer"
                    className="font-bold text-teal inline-block hover:underline"
                  >
                    Open Location in OpenStreetMap →
                  </a>
                </div>
              ) : (
                <InfoBox variant="warn">
                  Location is currently unavailable ({ev.location_status}).
                </InfoBox>
              )}

              {ev.trip_summary && (
                <p className="text-xs text-gray-600">
                  <b>Trip:</b> {ev.trip_summary.title} ({ev.trip_summary.origin_name} → {ev.trip_summary.destination_name})
                </p>
              )}
              {ev.guardian_summary && (
                <p className="text-xs text-gray-600">
                  <b>Guardian:</b> {ev.guardian_summary.session_label} ({ev.guardian_summary.status})
                </p>
              )}
              <p className="text-[11px] text-gray-400">
                Link expires: {String(ev.share_expires_at || '').slice(0, 19).replace('T', ' ')} UTC
              </p>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
