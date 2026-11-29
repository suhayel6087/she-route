import { useParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'

export default function GuardianShare() {
  const { token } = useParams()
  const { data: shared, loading, error } = useApi(() => api.get(`/api/guardian/share/${token}`), { deps: [token] })

  if (loading) return <PageLoader />

  const prog = shared?.progress || {}
  const stVal = String(shared?.status || 'active')
  const stVariant = stVal === 'active' || stVal === 'completed' ? 'safe' : (stVal === 'stopped' ? 'risk' : 'caution')
  const lastLoc = shared?.last_location
  const privacy = shared?.privacy_applied || {}

  return (
    <div className="page">
      <TopBar title="SHE-Route Live Share" subtitle="Read-only trusted contact view" back />
      <div className="page-content space-y-3 mt-2">
        <ErrorBanner message={error} />
        {shared && (
          <>
            <InfoBox variant="info">{shared.capability_note}</InfoBox>

            <div className="card space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-xs text-gray-500">Traveler</p>
                  <p className="font-bold text-base text-navy">{shared.traveler_name || 'SHE-Route Traveler'}</p>
                </div>
                <Badge variant={stVariant}>{stVal.toUpperCase()}</Badge>
              </div>
              <p className="text-xs text-navy"><b>Session:</b> {shared.session_label}</p>
              <p className="text-xs text-gray-500">
                Route: {shared.origin_name || 'Not shared'} → {shared.destination_name || 'Not shared'}
              </p>
              <p className="text-[11px] text-gray-400">
                Link expires: {String(shared.share_expires_at || '').slice(0, 19).replace('T', ' ')} UTC
              </p>

              <div className="grid grid-cols-3 gap-2 text-center pt-1">
                <div className="bg-cream rounded-xl py-2 px-1">
                  <p className="text-xs font-bold text-navy">{String(shared.last_checkin_at || 'None').slice(0, 16).replace('T', ' ')}</p>
                  <p className="text-[10px] text-gray-500">Last Check-In</p>
                </div>
                <div className="bg-cream rounded-xl py-2 px-1">
                  <p className="text-xs font-bold text-navy">{String(shared.next_checkin_due_at || 'N/A').slice(0, 16).replace('T', ' ')}</p>
                  <p className="text-[10px] text-gray-500">Next Due</p>
                </div>
                <div className="bg-cream rounded-xl py-2 px-1">
                  <p className="text-xs font-bold text-navy">
                    {prog.remaining_direct_km != null ? `${prog.remaining_direct_km} km` : 'N/A'}
                  </p>
                  <p className="text-[10px] text-gray-500">Remaining</p>
                </div>
              </div>

              {prog.is_checkin_overdue && (
                <InfoBox variant="error">🚨 Check-in overdue by {prog.overdue_minutes} min.</InfoBox>
              )}

              {lastLoc?.lat != null && lastLoc?.lon != null ? (
                <div className="bg-teal/10 rounded-xl p-3 text-xs space-y-1">
                  <p className="font-semibold text-teal-dark">
                    📍 Last Reported Coordinates: <code>{Number(lastLoc.lat).toFixed(5)}, {Number(lastLoc.lon).toFixed(5)}</code>
                  </p>
                  <p className="text-gray-600">{lastLoc.label || 'Checkpoint'} · Updated {String(lastLoc.updated_at || '').slice(0, 19).replace('T', ' ')} UTC</p>
                  <a
                    href={`https://www.openstreetmap.org/?mlat=${lastLoc.lat}&mlon=${lastLoc.lon}#map=16/${lastLoc.lat}/${lastLoc.lon}`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-block font-bold text-teal hover:underline"
                  >
                    Open in OpenStreetMap →
                  </a>
                </div>
              ) : !privacy.live_coordinates_shared && (
                <p className="text-xs text-gray-500">🔒 Live coordinates are withheld by the traveler's privacy settings.</p>
              )}
            </div>

            {shared.escalations?.length > 0 && (
              <>
                <SectionTitle>Logged Escalations ({shared.escalations.length})</SectionTitle>
                <div className="space-y-2">
                  {shared.escalations.map((e, i) => (
                    <div key={i} className="card text-xs space-y-1">
                      <p className="font-bold text-navy">📋 {e.escalation_type.replaceAll('_', ' ')}</p>
                      <p className="text-gray-600">{e.message}</p>
                      <p className="text-[10px] text-gray-400">{String(e.created_at).slice(0, 19).replace('T', ' ')} UTC</p>
                    </div>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}
