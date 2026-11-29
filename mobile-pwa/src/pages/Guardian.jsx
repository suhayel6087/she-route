import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const CHECKIN_INTERVALS = [15, 30, 60, 120, 240]
const SHARE_TTL_HOURS   = [2, 6, 12, 24, 48]

function sessionBadgeVariant(status) {
  if (status === 'active') return 'safe'
  if (status === 'paused') return 'caution'
  if (status === 'completed') return 'teal'
  return 'risk'
}

function arrivalBadgeVariant(status) {
  if (status === 'arrived_confirmed') return 'safe'
  if (status === 'delayed_or_assisted') return 'risk'
  return 'teal'
}

export default function Guardian() {
  const [searchParams] = useSearchParams()
  const tripParam = searchParams.get('trip')

  const { data: trips, loading: tripsLoad, error: tripsErr } = useApi(() => api.get('/api/trips'))
  const [selectedTripId, setSelectedTripId] = useState(tripParam ? Number(tripParam) : null)

  const [gstate, setGstate]         = useState(null)
  const [gLoad, setGLoad]           = useState(true)
  const [arrivalData, setArrival]   = useState(null)
  const [arrStatusSummary, setArrSummary] = useState(null)
  const [arrLoading, setArrLoading] = useState(false)

  const [notice, setNotice]         = useState('')
  const [error, setError]           = useState('')
  const [busy, setBusy]             = useState(false)

  // Start-session form state
  const [intervalMin, setIntervalMin]     = useState(60)
  const [shareHours, setShareHours]       = useState(12)
  const [selectedContacts, setSelContacts]= useState([])
  const [shareEnabled, setShareEnabled]   = useState(false)
  const [explicitConsent, setExpConsent]  = useState(false)
  const [sessionLabel, setSessionLabel]   = useState('')

  // Active-session controls
  const [chkNote, setChkNote]       = useState('')
  const [pingLat, setPingLat]       = useState('')
  const [pingLon, setPingLon]       = useState('')
  const [pingLbl, setPingLbl]       = useState('')
  const [gpsBusy, setGpsBusy]       = useState(false)
  const [lastPingAlert, setLastPingAlert] = useState(null)

  // Safe Arrival note
  const [arrivalNote, setArrivalNote] = useState('')

  // Auto-select trip from URL or leave general if none
  useEffect(() => {
    if (!trips?.length) return
    if (tripParam && trips.some(t => t.id === Number(tripParam))) {
      setSelectedTripId(Number(tripParam))
    }
  }, [trips, tripParam])

  async function loadGuardian(tid = selectedTripId) {
    setGLoad(true)
    setError('')
    try {
      const params = tid ? { trip_id: tid } : undefined
      const data = await api.get('/api/guardian/state', { params })
      setGstate(data)

      const sp = data?.safety_profile || {}
      const contacts = sp.trusted_contacts || []
      const liveIds = contacts.filter(c => c.allow_live_location).map(c => Number(c.id))
      setSelContacts(liveIds)
      setIntervalMin(Number(sp.checkin_interval_minutes || 60))
      setShareEnabled(Boolean(sp.location_sharing_consent && liveIds.length > 0))

      const curTrip = (trips || []).find(t => t.id === tid)
      if (curTrip) {
        setSessionLabel(`${curTrip.origin_name} -> ${curTrip.destination_name}`)
      }

      if (tid) {
        api.get(`/api/trips/${tid}/arrival-status`)
          .then(s => setArrSummary(s))
          .catch(() => setArrSummary(null))
      } else {
        setArrSummary(null)
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setGLoad(false)
    }
  }

  useEffect(() => {
    loadGuardian(selectedTripId)
    setArrival(null)
    setLastPingAlert(null)
  }, [selectedTripId, trips?.length]) // eslint-disable-line react-hooks/exhaustive-deps

  async function handleStartSession(e) {
    e.preventDefault()
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const sp = gstate?.safety_profile || {}
      if (shareEnabled && !sp.location_sharing_consent && !explicitConsent) {
        setBusy(false)
        return setError('Please confirm explicit temporary location-sharing consent or disable link sharing.')
      }
      const curTrip = (trips || []).find(t => t.id === selectedTripId)
      const payload = {
        trip_id: selectedTripId || null,
        session_label: sessionLabel.trim(),
        origin_name: curTrip?.origin_name || '',
        origin_lat: curTrip?.origin_lat ?? null,
        origin_lon: curTrip?.origin_lon ?? null,
        destination_name: curTrip?.destination_name || '',
        destination_lat: curTrip?.destination_lat ?? null,
        destination_lon: curTrip?.destination_lon ?? null,
        checkin_interval_minutes: Number(intervalMin),
        share_with_contacts: shareEnabled,
        explicit_location_consent: explicitConsent,
        selected_contact_ids: shareEnabled ? selectedContacts : [],
        create_share_link: shareEnabled,
        share_expires_hours: Number(shareHours),
      }
      const res = await api.post('/api/guardian/sessions', payload)
      if (res?.warnings?.length) setNotice(res.warnings.join(' '))
      else setNotice('Journey Guardian monitoring started.')
      await loadGuardian(selectedTripId)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleCheckin(status) {
    const sid = gstate?.active_session?.id
    if (!sid) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const res = await api.post(`/api/guardian/sessions/${sid}/checkin`, {
        status,
        note: chkNote.trim(),
      })
      setChkNote('')
      if (status === 'need_assistance') {
        setNotice('Need Assistance logged internally in SQLite & notifications. External SMS/push requires an external gateway.')
      } else {
        setNotice('Checked in safe. Check-in timer reset.')
      }
      if (res?.session) {
        setGstate(prev => prev ? { ...prev, active_session: res.session } : prev)
      } else {
        await loadGuardian(selectedTripId)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleStatusAction(action) {
    const sid = gstate?.active_session?.id
    if (!sid) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await api.post(`/api/guardian/sessions/${sid}/status`, {
        action,
        confirm_safe_arrival: action === 'complete',
        note: chkNote.trim(),
      })
      setNotice(
        action === 'complete'
          ? 'Journey completed and active share links automatically revoked.'
          : `Guardian session ${action}d.`
      )
      await loadGuardian(selectedTripId)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function sendPing(lat, lon, source, label = '', accuracy = null) {
    const sid = gstate?.active_session?.id
    if (!sid) return
    setError('')
    setNotice('')
    setLastPingAlert(null)
    setBusy(true)
    try {
      const res = await api.post(`/api/guardian/sessions/${sid}/ping`, {
        lat: Number(lat),
        lon: Number(lon),
        accuracy_m: accuracy,
        location_label: label,
        source,
      })
      const p = res?.ping
      if (p && (p.is_route_deviation || p.is_unexpected_stop)) {
        setLastPingAlert(p)
      } else {
        setNotice('Location update logged in Guardian session.')
      }
      if (res?.session) {
        setGstate(prev => prev ? { ...prev, active_session: res.session } : prev)
      } else {
        await loadGuardian(selectedTripId)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  function handleForegroundGpsPing() {
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by this browser.')
      return
    }
    setGpsBusy(true)
    setError('')
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGpsBusy(false)
        sendPing(
          pos.coords.latitude,
          pos.coords.longitude,
          'session_browser_geolocation',
          pingLbl.trim() || 'Foreground GPS check',
          Math.round(pos.coords.accuracy || 0)
        )
      },
      err => {
        setGpsBusy(false)
        setError(
          err.code === 1
            ? 'Location permission denied. Note: Android Chrome requires HTTPS or localhost (via adb reverse) for GPS access.'
            : `GPS unavailable: ${err.message}`
        )
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 15000 }
    )
  }

  async function handleEvaluateSafeArrival() {
    if (!selectedTripId) return
    setArrLoading(true)
    setError('')
    try {
      const curTrip = (trips || []).find(t => t.id === selectedTripId)
      const res = await api.post('/api/safety/safe-arrival', {
        trip_id: selectedTripId,
        target_name: curTrip?.destination_name || '',
        lat: curTrip?.destination_lat ?? null,
        lon: curTrip?.destination_lon ?? null,
        origin_lat: curTrip?.origin_lat ?? null,
        origin_lon: curTrip?.origin_lon ?? null,
        radius_m: 1200,
      })
      setArrival(res)
      setArrivalNote(res?.arrival_confirmation?.confirmation_note || '')
    } catch (err) {
      setError(err.message)
    } finally {
      setArrLoading(false)
    }
  }

  async function handleConfirmArrival(arrivalStatus) {
    if (!selectedTripId) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const curTrip = (trips || []).find(t => t.id === selectedTripId)
      const updated = await api.post('/api/safety/safe-arrival/confirm', {
        trip_id: selectedTripId,
        destination_name: arrivalData?.destination?.name || curTrip?.destination_name || '',
        lat: arrivalData?.destination?.lat ?? curTrip?.destination_lat ?? null,
        lon: arrivalData?.destination?.lon ?? curTrip?.destination_lon ?? null,
        arrival_status: arrivalStatus,
        confirmation_note: arrivalNote.trim(),
        expected_arrival: arrivalData?.eta?.expected_arrival || '',
        estimated_duration_min: arrivalData?.eta?.estimated_duration_min ?? null,
      })
      if (arrivalData) {
        setArrival(prev => ({ ...prev, arrival_confirmation: updated }))
      }
      setArrSummary(prev => prev ? { ...prev, arrival_confirmations: [updated] } : prev)
      setNotice(
        arrivalStatus === 'arrived_confirmed'
          ? 'Safe Arrival confirmed.'
          : 'Arrival marked as delayed / needs assistance. Review SafeZones and trusted contacts.'
      )
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (tripsLoad || (gLoad && !gstate)) return <PageLoader />

  const sess     = gstate?.active_session
  const sessions = gstate?.sessions || []
  const sp       = gstate?.safety_profile || {}
  const contacts = sp.trusted_contacts || []
  const caps     = gstate?.platform_capabilities || {}
  const pastSessions = sessions.filter(s => s.status === 'completed' || s.status === 'stopped')

  return (
    <div className="page">
      <TopBar
        title="Journey Guardian"
        subtitle="Check-ins, location sharing & Safe Arrival"
      />

      <div className="page-content">
        <ErrorBanner message={tripsErr || error} onDismiss={() => setError('')} />
        {notice && <div className="mt-3"><InfoBox variant="info">{notice}</InfoBox></div>}

        {/* Browser PWA capability & honesty notice */}
        <div className="mt-3">
          <InfoBox variant="warn">
            <b>Web PWA Monitoring Notice:</b> Foreground check-ins &amp; single GPS updates work while this app is open. Continuous background GPS when the screen is locked or browser is closed, and automatic external SMS/push alerts, are <b>not</b> active in a browser PWA (escalations are logged internally in SQLite).
          </InfoBox>
        </div>

        {/* Trip context selector */}
        <div className="mt-3">
          <label className="label">Trip Context (Optional)</label>
          <select
            className="select text-xs"
            value={selectedTripId ?? ''}
            onChange={e => setSelectedTripId(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">General Journey (No Linked Trip)</option>
            {(trips ?? []).map(t => (
              <option key={t.id} value={t.id}>
                {t.title} ({t.origin_name} → {t.destination_name})
              </option>
            ))}
          </select>
        </div>

        {/* ── SECTION 1: JOURNEY GUARDIAN ── */}
        <SectionTitle>Journey Guardian Monitoring</SectionTitle>

        {!sess ? (
          <form onSubmit={handleStartSession} className="card space-y-3">
            <div className="flex items-center justify-between">
              <p className="font-bold text-sm text-navy">🛡️ Start Monitoring Session</p>
              <Badge variant="gray">Inactive</Badge>
            </div>

            <div>
              <label className="label">Session Label</label>
              <input
                className="input"
                placeholder="e.g. Evening cab to hotel / Station transfer"
                value={sessionLabel}
                onChange={e => setSessionLabel(e.target.value)}
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="label">Check-In Timer</label>
                <select className="select" value={intervalMin} onChange={e => setIntervalMin(Number(e.target.value))}>
                  {CHECKIN_INTERVALS.map(m => <option key={m} value={m}>Every {m} min</option>)}
                </select>
              </div>
              <div>
                <label className="label">Share Link Expiry</label>
                <select className="select" value={shareHours} onChange={e => setShareHours(Number(e.target.value))}>
                  {SHARE_TTL_HOURS.map(h => <option key={h} value={h}>{h} hours</option>)}
                </select>
              </div>
            </div>

            {/* Trusted Contacts & Privacy Consent */}
            <div className="bg-cream rounded-xl p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-navy-lighter uppercase">Trusted Contacts ({contacts.length})</span>
                <div className="flex items-center gap-2">
                  <Badge variant={sp.location_sharing_consent ? 'safe' : 'caution'}>
                    Consent: {sp.location_sharing_consent ? 'ON' : 'OFF'}
                  </Badge>
                  <Link to="/contacts" className="text-xs font-semibold text-teal hover:underline">Manage →</Link>
                </div>
              </div>
              {!contacts.length ? (
                <p className="text-xs text-gray-500">
                  No trusted contacts saved yet. <Link to="/contacts" className="text-teal font-semibold underline">Add trusted contacts</Link> or start local timed check-ins below.
                </p>
              ) : (
                <div className="space-y-1">
                  {contacts.map(c => {
                    const cid = Number(c.id)
                    const checked = selectedContacts.includes(cid)
                    return (
                      <label key={cid} className="flex items-center justify-between text-xs py-1">
                        <span className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            disabled={!c.allow_live_location}
                            checked={checked && c.allow_live_location}
                            onChange={() =>
                              setSelContacts(prev =>
                                prev.includes(cid) ? prev.filter(x => x !== cid) : [...prev, cid]
                              )
                            }
                          />
                          <span className="font-medium text-navy">{c.name} ({c.relationship || 'Trusted'})</span>
                        </span>
                        <Badge variant={c.allow_live_location ? 'safe' : 'gray'}>
                          {c.allow_live_location ? 'Live OK' : 'Live Off'}
                        </Badge>
                      </label>
                    )
                  })}
                </div>
              )}

              <label className="flex items-center gap-2 text-xs text-navy pt-1">
                <input
                  type="checkbox"
                  checked={shareEnabled}
                  onChange={e => setShareEnabled(e.target.checked)}
                />
                Create revocable read-only share link for contacts
              </label>

              {shareEnabled && !sp.location_sharing_consent && (
                <label className="flex items-start gap-2 text-xs text-amber-800 bg-caution/15 rounded-lg p-2">
                  <input
                    type="checkbox"
                    checked={explicitConsent}
                    onChange={e => setExpConsent(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>I explicitly consent to temporary session location sharing (profile consent is currently off).</span>
                </label>
              )}
            </div>

            <button type="submit" disabled={busy} className="btn-primary py-3 text-sm">
              {busy ? 'Starting…' : '🛡️ Start Journey Guardian'}
            </button>
          </form>
        ) : (
          <ActiveGuardianCard
            sess={sess}
            busy={busy}
            gpsBusy={gpsBusy}
            chkNote={chkNote}
            setChkNote={setChkNote}
            pingLat={pingLat}
            setPingLat={setPingLat}
            pingLon={pingLon}
            setPingLon={setPingLon}
            pingLbl={pingLbl}
            setPingLbl={setPingLbl}
            lastPingAlert={lastPingAlert}
            onCheckin={handleCheckin}
            onStatusAction={handleStatusAction}
            onForegroundGps={handleForegroundGpsPing}
            onManualPing={() => sendPing(pingLat, pingLon, 'manual_update', pingLbl.trim())}
            onEscalate={async () => {
              setBusy(true)
              setError('')
              try {
                await api.post(`/api/guardian/sessions/${sess.id}/escalate`, { escalation_type: 'manual_alert', note: chkNote.trim() })
                setNotice('Internal escalation alert logged.')
                await loadGuardian(selectedTripId)
              } catch (e) { setError(e.message) }
              finally { setBusy(false) }
            }}
            onCreateLink={async () => {
              setBusy(true)
              setError('')
              try {
                await api.post(`/api/guardian/sessions/${sess.id}/share-links`, {
                  expires_hours: 12,
                  explicit_location_consent: true,
                })
                await loadGuardian(selectedTripId)
              } catch (e) { setError(e.message) }
              finally { setBusy(false) }
            }}
            onRevokeLink={async (linkId) => {
              setBusy(true)
              setError('')
              try {
                await api.delete(`/api/guardian/share-links/${linkId}`)
                setNotice('Share link revoked immediately.')
                await loadGuardian(selectedTripId)
              } catch (e) { setError(e.message) }
              finally { setBusy(false) }
            }}
          />
        )}

        {/* Historical / Completed Guardian Sessions */}
        {pastSessions.length > 0 && (
          <details className="card mt-3">
            <summary className="text-xs font-bold uppercase text-navy-lighter tracking-wider cursor-pointer">
              Past Guardian Sessions ({pastSessions.length})
            </summary>
            <div className="mt-2.5 space-y-2">
              {pastSessions.slice(0, 8).map(ps => (
                <div key={ps.id} className="bg-cream rounded-xl p-2.5 text-xs flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold text-navy truncate">{ps.session_label}</p>
                    <p className="text-[11px] text-gray-400">
                      Started {String(ps.started_at || '').slice(0, 16).replace('T', ' ')} · Check-ins: {ps.checkins?.length ?? 0} · Escalations: {ps.escalations?.length ?? 0}
                    </p>
                  </div>
                  <Badge variant={sessionBadgeVariant(ps.status)}>{String(ps.status).toUpperCase()}</Badge>
                </div>
              ))}
            </div>
          </details>
        )}

        {/* ── SECTION 2: SAFE ARRIVAL ── */}
        <SectionTitle>Safe Arrival Confirmation &amp; Readiness</SectionTitle>
        {!selectedTripId ? (
          <div className="card text-xs text-gray-500 py-5 text-center">
            Select a saved trip above to evaluate Safe Arrival ETA, destination hours, SafeZones, and confirm arrival.
          </div>
        ) : (
          <div className="space-y-3 mb-4">
            {/* Existing confirmation summary if loaded */}
            {arrStatusSummary?.arrival_confirmations?.length > 0 && !arrivalData && (
              <div className="card py-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-navy">
                    Saved Status: {arrStatusSummary.arrival_confirmations[0].destination_name}
                  </span>
                  <Badge variant={arrivalBadgeVariant(arrStatusSummary.arrival_confirmations[0].arrival_status)}>
                    {arrStatusSummary.arrival_confirmations[0].arrival_status.replaceAll('_', ' ').toUpperCase()}
                  </Badge>
                </div>
                {arrStatusSummary.arrival_confirmations[0].confirmation_note && (
                  <p className="text-xs text-gray-500 mt-1">Note: {arrStatusSummary.arrival_confirmations[0].confirmation_note}</p>
                )}
              </div>
            )}

            <button
              onClick={handleEvaluateSafeArrival}
              disabled={arrLoading}
              className="btn-secondary py-2.5 text-xs"
            >
              {arrLoading ? 'Evaluating Safe Arrival…' : '🏁 Evaluate Safe Arrival ETA, Lighting & SafeZones'}
            </button>

            {arrivalData && (
              <SafeArrivalCard
                data={arrivalData}
                note={arrivalNote}
                setNote={setArrivalNote}
                busy={busy}
                onConfirm={handleConfirmArrival}
              />
            )}
          </div>
        )}

        {caps?.honesty_note && (
          <p className="text-[11px] text-gray-400 text-center pb-4">{caps.honesty_note}</p>
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function ActiveGuardianCard({
  sess, busy, gpsBusy,
  chkNote, setChkNote,
  pingLat, setPingLat, pingLon, setPingLon, pingLbl, setPingLbl,
  lastPingAlert,
  onCheckin, onStatusAction, onForegroundGps, onManualPing, onEscalate, onCreateLink, onRevokeLink,
}) {
  const isPaused  = sess.status === 'paused'
  const isActive  = sess.status === 'active'
  const prog      = sess.progress || {}
  const links     = (sess.share_links || []).filter(lk => lk.is_active)
  const escalations = sess.escalations || []
  const pings       = sess.pings || []

  return (
    <div className="space-y-3">
      {/* Clear PAUSED differentiation banner */}
      {isPaused && (
        <InfoBox variant="warn">
          <b>⏸️ Guardian Session PAUSED</b> — Timed check-ins and monitoring are suspended. Tap <b>Resume</b> below to restart monitoring.
        </InfoBox>
      )}

      {/* Overdue check-in warning (only when active) */}
      {isActive && prog.is_checkin_overdue && (
        <InfoBox variant="error">
          <b>🚨 Check-in overdue by {prog.overdue_minutes} min!</b> An internal escalation has been logged. Check in below if you are safe.
        </InfoBox>
      )}

      {/* Deviation / Unexpected stop alert from latest ping */}
      {lastPingAlert && (
        <InfoBox variant="warn">
          <b>⚠️ Alert Logged from Coordinate Update:</b>{' '}
          {lastPingAlert.is_route_deviation && `Route deviation ${lastPingAlert.deviation_distance_m} m from corridor. `}
          {lastPingAlert.is_unexpected_stop && `Stationary ${lastPingAlert.unexpected_stop_minutes} min within stop radius.`}
        </InfoBox>
      )}

      <div className="card space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="font-bold text-sm text-navy truncate">🛡️ {sess.session_label}</p>
            <p className="text-[11px] text-gray-500 mt-0.5">
              Every {sess.checkin_interval_minutes} min · {sess.monitoring_mode}
            </p>
          </div>
          <Badge variant={sessionBadgeVariant(sess.status)}>{String(sess.status).toUpperCase()}</Badge>
        </div>

        {/* Metrics */}
        <div className="grid grid-cols-4 gap-1.5 text-center">
          <div className="bg-cream rounded-xl py-2 px-1">
            <p className={`text-xs font-extrabold ${prog.is_checkin_overdue ? 'text-risk' : 'text-navy'}`}>
              {isPaused ? 'PAUSED' : (prog.is_checkin_overdue ? 'OVERDUE' : `${prog.checkin_due_in_minutes ?? 0}m`)}
            </p>
            <p className="text-[10px] text-gray-500">Check-In</p>
          </div>
          <div className="bg-cream rounded-xl py-2 px-1">
            <p className="text-xs font-extrabold text-navy">
              {prog.remaining_direct_km != null ? `${prog.remaining_direct_km}km` : 'N/A'}
            </p>
            <p className="text-[10px] text-gray-500">Remaining</p>
          </div>
          <div className="bg-cream rounded-xl py-2 px-1">
            <p className="text-xs font-extrabold text-navy">
              {prog.estimated_remaining_min != null ? `~${Math.round(prog.estimated_remaining_min)}m` : 'N/A'}
            </p>
            <p className="text-[10px] text-gray-500">Est. ETA</p>
          </div>
          <div className="bg-cream rounded-xl py-2 px-1">
            <p className="text-xs font-extrabold text-navy">
              {sess.checkins?.length ?? 0} / {escalations.length}
            </p>
            <p className="text-[10px] text-gray-500">Chk / Esc</p>
          </div>
        </div>

        {/* Check-in note + primary actions */}
        <input
          className="input text-xs py-2.5"
          placeholder="Check-in note (optional, e.g. Boarded verified cab)"
          value={chkNote}
          onChange={e => setChkNote(e.target.value)}
        />

        <div className="grid grid-cols-2 gap-2">
          <button
            onClick={() => onCheckin('checked_in_safe')}
            disabled={busy}
            className="btn-primary py-2.5 text-xs"
          >
            ✅ Check In Safe
          </button>
          <button
            onClick={() => onCheckin('need_assistance')}
            disabled={busy}
            className="btn-danger py-2.5 text-xs font-semibold"
          >
            🆘 Need Assistance
          </button>
        </div>

        <div className="grid grid-cols-3 gap-2">
          {isActive ? (
            <button onClick={() => onStatusAction('pause')} disabled={busy} className="btn-secondary py-2 text-xs">
              ⏸️ Pause
            </button>
          ) : (
            <button onClick={() => onStatusAction('resume')} disabled={busy} className="btn-secondary py-2 text-xs">
              ▶️ Resume
            </button>
          )}
          <button onClick={() => onStatusAction('complete')} disabled={busy} className="btn-secondary py-2 text-xs">
            🏁 Complete
          </button>
          <button onClick={() => onStatusAction('stop')} disabled={busy} className="btn-ghost border border-gray-200 py-2 text-xs text-risk">
            ⏹️ Stop
          </button>
        </div>
      </div>

      {/* Location Update (Foreground GPS + Manual Checkpoint) */}
      <div className="card space-y-2.5">
        <div className="flex items-center justify-between">
          <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">📍 Location Updates (Foreground)</p>
          {!isActive && <Badge variant="caution">Resume to Ping</Badge>}
        </div>
        <button
          onClick={onForegroundGps}
          disabled={!isActive || gpsBusy || busy}
          className="btn-secondary py-2.5 text-xs disabled:opacity-50"
        >
          {gpsBusy ? 'Acquiring GPS…' : '📡 Send Current Foreground GPS Ping'}
        </button>

        <details className="pt-1">
          <summary className="text-xs font-semibold text-teal cursor-pointer">
            Manual Coordinate Checkpoint
          </summary>
          <div className="mt-2 space-y-2">
            <div className="grid grid-cols-2 gap-2">
              <input
                type="number" step="any" className="input text-xs py-2"
                placeholder={`Lat (e.g. ${sess.last_lat ?? 15.2993})`}
                value={pingLat} onChange={e => setPingLat(e.target.value)}
              />
              <input
                type="number" step="any" className="input text-xs py-2"
                placeholder={`Lon (e.g. ${sess.last_lon ?? 74.1240})`}
                value={pingLon} onChange={e => setPingLon(e.target.value)}
              />
            </div>
            <input
              className="input text-xs py-2"
              placeholder="Checkpoint label (optional)"
              value={pingLbl} onChange={e => setPingLbl(e.target.value)}
            />
            <button
              type="button"
              onClick={onManualPing}
              disabled={!isActive || busy || !pingLat || !pingLon}
              className="btn-primary py-2 text-xs disabled:opacity-50"
            >
              Log Manual Coordinate
            </button>
          </div>
        </details>

        {pings.length > 0 && (
          <p className="text-[11px] text-gray-500">
            Latest ping: <code>{pings[0].lat.toFixed(5)}, {pings[0].lon.toFixed(5)}</code> ({pings[0].source}) · {String(pings[0].recorded_at).slice(0, 19).replace('T', ' ')} UTC
            {pings[0].deviation_distance_m != null ? ` · Corridor dist: ${pings[0].deviation_distance_m} m` : ''}
          </p>
        )}
      </div>

      {/* Revocable Share Links */}
      <div className="card space-y-2.5">
        <div className="flex items-center justify-between">
          <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">🔗 Trusted Share Links</p>
          <button
            type="button"
            onClick={onCreateLink}
            disabled={busy}
            className="text-xs font-bold text-teal hover:underline"
          >
            + Create (12h)
          </button>
        </div>
        {!links.length ? (
          <p className="text-xs text-gray-500">No active share links for this session.</p>
        ) : (
          <div className="space-y-2">
            {links.map(lk => (
              <div key={lk.id} className="bg-cream rounded-xl p-2.5 text-xs space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-navy truncate">{lk.label || 'Share Link'}</span>
                  <span className="text-[10px] text-gray-400 shrink-0">Exp: {String(lk.expires_at).slice(0, 16).replace('T', ' ')}</span>
                </div>
                <div className="flex items-center gap-2">
                  <Link
                    to={`/guardian/share/${lk.share_token}`}
                    className="flex-1 text-center py-1.5 rounded-lg bg-teal/10 text-teal-dark font-semibold"
                  >
                    👁️ Preview Share View
                  </Link>
                  <button
                    onClick={() => onRevokeLink(lk.id)}
                    disabled={busy}
                    className="px-3 py-1.5 rounded-lg bg-risk/10 text-risk font-semibold"
                  >
                    🚫 Revoke
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Historical Logged Escalations */}
      <details className="card" open={escalations.length > 0}>
        <summary className="text-xs font-bold uppercase text-navy-lighter tracking-wider cursor-pointer">
          📋 Historical Logged Escalations ({escalations.length})
        </summary>
        <div className="mt-2.5 space-y-2">
          {!escalations.length ? (
            <p className="text-xs text-gray-500">No escalations logged in this session.</p>
          ) : (
            escalations.map(esc => (
              <div key={esc.id} className="rounded-xl bg-cream border border-gray-200 p-2.5 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-navy">
                    📋 [Logged Event] {esc.escalation_type.replaceAll('_', ' ')}
                  </span>
                  <Badge variant="gray">{esc.delivery_status}</Badge>
                </div>
                <p className="text-gray-600">{esc.message}</p>
                <p className="text-[10px] text-gray-400">
                  Logged at {String(esc.created_at).slice(0, 19).replace('T', ' ')} UTC · {esc.delivery_note}
                </p>
              </div>
            ))
          )}
          <button
            type="button"
            onClick={onEscalate}
            disabled={busy}
            className="btn-ghost border border-gray-200 w-full py-2 text-xs text-amber-800"
          >
            ⚠️ Trigger Overdue / Alert Log Check
          </button>
        </div>
      </details>
    </div>
  )
}

function SafeArrivalCard({ data, note, setNote, busy, onConfirm }) {
  const dest = data.destination || {}
  const eta  = data.eta || {}
  const saf  = data.nearby_safety || {}
  const lit  = data.final_segment_lighting || {}
  const conf = data.arrival_confirmation || {}
  const arrStatus = conf.arrival_status || 'awaiting_arrival'

  const rawWarnings = data.warnings || []
  const overpassMsgs = rawWarnings.filter(w =>
    w.toLowerCase().includes('overpass') || w.toLowerCase().includes('external facility') || w.includes('502')
  )
  const otherWarnings = rawWarnings.filter(w => !overpassMsgs.includes(w))

  return (
    <div className="card space-y-3 border-teal/30">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-bold text-sm text-navy truncate">🏁 {dest.name || 'Destination'}</p>
          <p className="text-[11px] text-gray-500 mt-0.5">
            ETA: <b>{eta.expected_arrival || 'Not specified'}</b> ({eta.eta_source})
          </p>
        </div>
        <Badge variant={arrivalBadgeVariant(arrStatus)}>{arrStatus.replaceAll('_', ' ').toUpperCase()}</Badge>
      </div>

      {eta.route_distance_km != null && (
        <p className="text-xs text-gray-600">
          Road leg: <b>{eta.route_distance_km} km</b> · ~<b>{eta.estimated_duration_min} min</b> ({eta.route_is_cached ? 'Cached OSRM' : 'OSRM estimate'})
        </p>
      )}
      <p className="text-xs text-gray-600">
        <b>Destination Hours:</b> {dest.opening_hours} ({dest.hours_source})
      </p>
      <p className="text-xs text-gray-600">
        <b>Final Segment Lighting:</b> {lit.summary}
      </p>

      <div className="grid grid-cols-4 gap-1.5 text-center">
        <div className="bg-cream rounded-xl py-2 px-1">
          <p className="text-sm font-extrabold text-navy">{saf.police_stations?.length ?? 0}</p>
          <p className="text-[10px] text-gray-500">Police</p>
        </div>
        <div className="bg-cream rounded-xl py-2 px-1">
          <p className="text-sm font-extrabold text-navy">{saf.hospitals?.length ?? 0}</p>
          <p className="text-[10px] text-gray-500">Medical</p>
        </div>
        <div className="bg-cream rounded-xl py-2 px-1">
          <p className="text-sm font-extrabold text-navy">{saf.pharmacies?.length ?? 0}</p>
          <p className="text-[10px] text-gray-500">Pharma</p>
        </div>
        <div className="bg-cream rounded-xl py-2 px-1">
          <p className="text-sm font-extrabold text-navy">{(saf.public_transport?.length ?? 0) + (saf.assistance_centres?.length ?? 0)}</p>
          <p className="text-[10px] text-gray-500">SafeZones</p>
        </div>
      </div>

      <p className="text-[11px] text-gray-400">
        Facility Status: <b>{String(saf.data_status || 'unavailable').toUpperCase()}</b> · Radius: {saf.radius_m} m · Retrieved: {String(saf.retrieved_at || '').slice(0, 19).replace('T', ' ')} UTC
      </p>

      {overpassMsgs.length > 0 && (
        <div className="space-y-1.5">
          <InfoBox variant="warn">
            External OpenStreetMap facility lookup was incomplete or unavailable; counts above may be partial.
          </InfoBox>
          <details className="text-[11px] text-gray-500">
            <summary className="cursor-pointer font-semibold">Facility lookup diagnostics</summary>
            {overpassMsgs.map((m, i) => <p key={i} className="mt-1">{m}</p>)}
          </details>
        </div>
      )}

      {otherWarnings.map((w, i) => (
        <InfoBox key={i} variant="warn">{w}</InfoBox>
      ))}

      {saf.assistance_centres?.length > 0 && (
        <details className="text-xs">
          <summary className="font-semibold text-teal cursor-pointer">
            Nearby SafeZones &amp; Assistance Centres ({saf.assistance_centres.length})
          </summary>
          <div className="mt-2 space-y-1">
            {saf.assistance_centres.map((sz, i) => (
              <div key={i} className="flex items-center justify-between bg-cream rounded-lg px-2.5 py-1.5">
                <span className="truncate">{sz.name} ({sz.distance_m} m)</span>
                {sz.directions_url && (
                  <a href={sz.directions_url} target="_blank" rel="noreferrer" className="text-teal font-semibold shrink-0 ml-2">Walk</a>
                )}
              </div>
            ))}
          </div>
        </details>
      )}

      <input
        className="input text-xs py-2"
        placeholder="Arrival confirmation note (optional)"
        value={note}
        onChange={e => setNote(e.target.value)}
      />

      <div className="grid grid-cols-2 gap-2">
        <button
          onClick={() => onConfirm('arrived_confirmed')}
          disabled={busy}
          className="btn-primary py-2.5 text-xs"
        >
          ✅ Confirm Safe Arrival
        </button>
        <button
          onClick={() => onConfirm('delayed_or_assisted')}
          disabled={busy}
          className="btn-secondary py-2.5 text-xs text-risk border-risk/40"
        >
          ⚠️ Delayed / Assist
        </button>
      </div>

      <p className="text-[10px] text-gray-400">{data.disclaimer}</p>
    </div>
  )
}
