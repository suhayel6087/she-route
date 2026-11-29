import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, ErrorBanner, InfoBox, PageLoader } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'
import {
  getPlatformCapabilities,
  prepareEmergencyAudio,
  startEmergencySiren,
  startTorchStrobe,
  stopEmergencySiren,
  stopTorchStrobe,
} from '../platform/emergencyBridge'

const LOC_STATUS_LABEL = {
  fresh_gps:           { text: 'Fresh GPS', variant: 'safe' },
  stale_gps:           { text: 'Stale GPS', variant: 'caution' },
  guardian_checkpoint: { text: 'Guardian Checkpoint', variant: 'teal' },
  trip_fallback:       { text: 'Trip Fallback', variant: 'caution' },
  unavailable:         { text: 'Unavailable', variant: 'risk' },
}

const ATTEMPT_BADGE = {
  delivered:         'safe',
  sent:              'teal',
  queued:            'caution',
  user_share_opened: 'teal',
  failed:            'risk',
  unavailable:       'caution',
}

const TRIGGERS = [
  { id: 'hold_confirm',     label: 'Press & Hold (2s)' },
  { id: 'tap_sequence',     label: '3x Discreet Tap' },
  { id: 'calculator_decoy', label: 'Calculator Decoy' },
]

function buildShareText(ev) {
  const origin = window.location.origin
  const shareUrl = `${origin}/sos/share/${ev.share_token}`
  const locPart = ev.lat != null && ev.lon != null
    ? `${ev.lat.toFixed(5)}, ${ev.lon.toFixed(5)} (https://www.openstreetmap.org/?mlat=${ev.lat}&mlon=${ev.lon}#map=16/${ev.lat}/${ev.lon})`
    : 'Location unavailable'
  const modeTag = (ev.sos_mode || 'silent').toUpperCase()
  return `SHE-Route ${modeTag} SOS Alert (${ev.status.toUpperCase()}) at ${ev.activated_at}. Location: ${locPart}. Live Status: ${shareUrl}`
}

function getCurrentPositionFast() {
  return new Promise(resolve => {
    if (!navigator.geolocation) {
      return resolve({ lat: null, lon: null, accuracy_m: null, location_timestamp: '', _geoReason: 'Geolocation not supported by this browser.' })
    }
    navigator.geolocation.getCurrentPosition(
      pos => resolve({
        lat: Number(pos.coords.latitude.toFixed(6)),
        lon: Number(pos.coords.longitude.toFixed(6)),
        accuracy_m: Math.round(pos.coords.accuracy || 0),
        location_timestamp: new Date(pos.timestamp || Date.now()).toISOString(),
        location_label: 'Browser foreground GPS',
        _geoReason: '',
      }),
      err => resolve({
        lat: null,
        lon: null,
        accuracy_m: null,
        location_timestamp: '',
        _geoReason: err?.code === 1
          ? 'Location permission denied on this device.'
          : (err?.code === 3 ? 'GPS timed out (weak/indoor signal).' : 'Location unavailable right now.'),
      }),
      { enableHighAccuracy: true, timeout: 4000, maximumAge: 30000 }
    )
  })
}

export default function DiscreetSOS() {
  const { data: state, loading, error: loadErr, run: reload } = useApi(() => api.get('/api/sos/state'))
  const { data: trips } = useApi(() => api.get('/api/trips'))

  const [discreetCover, setDiscreetCover]   = useState(false)
  const [sosModeChoice, setSosModeChoice]   = useState('silent')
  const [note, setNote]                     = useState('')
  const [selectedTripId, setSelectedTripId] = useState('')

  // Loud SOS audio + torch + screen strobe state
  const [sirenOn, setSirenOn]               = useState(false)
  const [sirenStatusMsg, setSirenStatusMsg] = useState('')
  const [torchOn, setTorchOn]               = useState(false)
  const [torchMsg, setTorchMsg]             = useState('')
  const [screenFlashOn, setScreenFlashOn]   = useState(false)
  const [flashWhite, setFlashWhite]         = useState(false)

  // Foreground periodic location tracking feedback
  const [gpsStatusMsg, setGpsStatusMsg]     = useState('')

  // 2-second hold state
  const [holdPct, setHoldPct]   = useState(0)
  const holdTimerRef            = useRef(null)
  const holdStartRef            = useRef(0)

  // 3-tap discreet sequence
  const tapTimesRef             = useRef([])

  // Close / cancel confirmation state
  const [pendingCloseAction, setPendingCloseAction] = useState('') // '', 'cancel', or 'resolve'
  const [closePin, setClosePin]                     = useState('')
  const [resNote, setResNote]                       = useState('')

  // Settings
  const [trigType, setTrigType]     = useState('hold_confirm')
  const [defaultDiscreet, setDefDis]= useState(false)
  const [curPin, setCurPin]         = useState('')
  const [newPin, setNewPin]         = useState('')

  const [busy, setBusy]     = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError]   = useState('')

  const platformCaps = getPlatformCapabilities()

  useEffect(() => {
    if (!state?.settings) return
    setTrigType(state.settings.sos_discreet_trigger || 'hold_confirm')
    setDefDis(Boolean(state.settings.discreet_mode_default))
    if (state.settings.discreet_mode_default) {
      setDiscreetCover(true)
    }
  }, [state?.settings?.sos_discreet_trigger, state?.settings?.discreet_mode_default]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => {
    clearInterval(holdTimerRef.current)
    stopEmergencySiren()
    stopTorchStrobe()
  }, [])

  const activeEv = state?.active_event

  // Ensure siren/flashlight always stop if event closes
  useEffect(() => {
    if (!activeEv || activeEv.status !== 'active') {
      stopEmergencySiren()
      stopTorchStrobe()
      setSirenOn(false)
      setTorchOn(false)
      setScreenFlashOn(false)
      setPendingCloseAction('')
    }
  }, [activeEv?.id, activeEv?.status])

  useEffect(() => {
    if (!screenFlashOn) {
      setFlashWhite(false)
      return undefined
    }
    const id = setInterval(() => setFlashWhite(v => !v), 350)
    return () => clearInterval(id)
  }, [screenFlashOn])

  // Periodic foreground GPS location sync while SOS is active and app tab is open
  const activeEvId = activeEv?.status === 'active' ? activeEv.id : null
  useEffect(() => {
    if (!activeEvId) return undefined
    let cancelled = false
    const intervalId = setInterval(async () => {
      if (cancelled || document.visibilityState === 'hidden') return
      const { _geoReason, ...gps } = await getCurrentPositionFast()
      if (cancelled) return
      if (gps.lat == null || gps.lon == null) {
        setGpsStatusMsg(_geoReason || 'GPS unavailable; keeping last saved location.')
        return
      }
      try {
        await api.post(`/api/sos/events/${activeEvId}/location`, gps)
        if (!cancelled) {
          setGpsStatusMsg(`Location updated at ${new Date().toLocaleTimeString()}`)
          reload()
        }
      } catch {
        if (!cancelled) {
          setGpsStatusMsg('Network error during location sync; will retry shortly.')
        }
      }
    }, 20000)
    return () => {
      cancelled = true
      clearInterval(intervalId)
    }
  }, [activeEvId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function activateLoudAlerts() {
    const sirenRes = startEmergencySiren()
    setSirenOn(sirenRes.active)
    setSirenStatusMsg(
      sirenRes.active
        ? 'Emergency siren playing on device speaker.'
        : (sirenRes.reason || 'Audio siren could not auto-start; tap Start Siren below.')
    )

    const torchRes = await startTorchStrobe()
    setTorchOn(torchRes.active)
    setTorchMsg(
      torchRes.active
        ? 'Camera flashlight strobe active.'
        : (torchRes.reason || 'Flashlight strobe not supported in this browser.')
    )
  }

  function stopLoudAlertsKeepSosActive() {
    stopEmergencySiren()
    stopTorchStrobe()
    setSirenOn(false)
    setTorchOn(false)
    setScreenFlashOn(false)
    setSirenStatusMsg('Siren stopped. Your SOS emergency is still ACTIVE.')
    setTorchMsg('')
  }

  async function triggerSos(activationMode, triggerMethod, requestedSosMode = sosModeChoice) {
    if (busy) return
    const effectiveSosMode = activationMode === 'discreet' ? 'silent' : requestedSosMode

    setBusy(true)
    setError('')
    setNotice('')
    try {
      const { _geoReason, ...gps } = await getCurrentPositionFast()
      if (_geoReason) setGpsStatusMsg(_geoReason)

      await api.post('/api/sos/activate', {
        activation_mode: activationMode,
        sos_mode: effectiveSosMode,
        trigger_method: triggerMethod,
        note: note.trim(),
        trip_id: selectedTripId ? Number(selectedTripId) : null,
        ...gps,
      })

      setNote('')
      if (effectiveSosMode === 'loud') {
        await activateLoudAlerts()
        setNotice('Loud SOS activated. Alert logged and siren started.')
      } else {
        stopLoudAlertsKeepSosActive()
        setSirenStatusMsg('')
        setNotice(
          activationMode === 'discreet'
            ? 'Silent SOS recorded discreetly without siren.'
            : 'Silent SOS activated without siren.'
        )
      }
      await reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  function startHold(activationMode, method, requestedSosMode) {
    if (busy || activeEv) return
    if (activationMode !== 'discreet' && requestedSosMode === 'loud') {
      prepareEmergencyAudio()
    }
    clearInterval(holdTimerRef.current)
    holdStartRef.current = Date.now()
    holdTimerRef.current = setInterval(() => {
      const elapsed = Date.now() - holdStartRef.current
      const pct = Math.min(100, Math.round((elapsed / 2000) * 100))
      setHoldPct(pct)
      if (pct >= 100) {
        clearInterval(holdTimerRef.current)
        setHoldPct(0)
        triggerSos(activationMode, method, requestedSosMode)
      }
    }, 50)
  }

  function cancelHold() {
    clearInterval(holdTimerRef.current)
    setHoldPct(0)
  }

  function handleDiscreetTap() {
    if (busy || activeEv) return
    const now = Date.now()
    const recent = [...tapTimesRef.current.filter(t => now - t < 2500), now]
    tapTimesRef.current = recent
    if (recent.length >= 3) {
      tapTimesRef.current = []
      triggerSos('discreet', 'discreet_tap_sequence', 'silent')
    }
  }

  async function handleRefreshGps(eventId) {
    setBusy(true)
    setError('')
    const { _geoReason, ...gps } = await getCurrentPositionFast()
    if (gps.lat == null || gps.lon == null) {
      setBusy(false)
      setGpsStatusMsg(_geoReason || 'Location unavailable.')
      return setError(_geoReason || 'Could not acquire foreground GPS.')
    }
    try {
      await api.post(`/api/sos/events/${eventId}/location`, gps)
      setGpsStatusMsg(`Location updated at ${new Date().toLocaleTimeString()}`)
      setNotice('Location updated on active SOS.')
      await reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleRetryWhatsapp(eventId) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.post(`/api/sos/events/${eventId}/notify-whatsapp`, {})
      setNotice('WhatsApp alert attempt recorded. Check notification status below.')
      await reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleCloseSos(eventId, action) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.post(`/api/sos/events/${eventId}/close`, {
        action,
        pin: closePin.trim(),
        resolution_note: resNote.trim(),
      })
      stopLoudAlertsKeepSosActive()
      setSirenStatusMsg('')
      setPendingCloseAction('')
      setClosePin('')
      setResNote('')
      setNotice(`Emergency ${action === 'cancel' ? 'cancelled' : 'resolved'}. Live sharing stopped.`)
      await reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleLogShare(ev, channel, contact = null) {
    try {
      await api.post(`/api/sos/events/${ev.id}/share-action`, {
        channel,
        trusted_contact_id: contact?.id ?? null,
        contact_name: contact?.name ?? 'User Manual Share',
        recipient_target: contact?.phone || contact?.email || '',
      })
      await reload()
    } catch { /* non-fatal logging */ }
  }

  async function handleSaveSettings(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.put('/api/sos/settings', {
        sos_discreet_trigger: trigType,
        discreet_mode_default: defaultDiscreet,
        current_pin: curPin.trim(),
        new_pin: newPin.trim(),
      })
      setCurPin('')
      setNewPin('')
      setNotice('SOS settings saved.')
      await reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (loading && !state) return <PageLoader />

  const history        = state?.history ?? []
  const settings       = state?.settings ?? {}
  const contacts       = state?.trusted_contacts ?? []
  const sosContacts    = contacts.filter(c => c.notify_on_sos)
  const whatsappStatus = state?.whatsapp_status ?? {}

  // ── DISCREET CAMOUFLAGE COVER VIEW (STRICTLY SILENT) ──
  if (discreetCover) {
    return (
      <div className="page bg-cream overflow-x-hidden">
        <TopBar
          title={trigType === 'calculator_decoy' ? 'Travel Calculator' : 'Trip Quick Notes'}
          subtitle="Discreet cover active"
          action={
            <button
              onClick={() => setDiscreetCover(false)}
              className="bg-white/10 text-white text-xs font-semibold px-3 py-1.5 rounded-xl"
            >
              Exit Cover
            </button>
          }
        />
        <div className="page-content space-y-3 mt-2">
          <ErrorBanner message={error} onDismiss={() => setError('')} />
          {activeEv && (
            <div className="card py-2.5 flex items-center justify-between text-xs border-teal/30">
              <span className="text-teal-dark font-semibold">● Silent SOS active ({String(activeEv.activated_at).slice(11, 16)} UTC)</span>
              <button onClick={() => setDiscreetCover(false)} className="text-navy font-bold underline">View</button>
            </div>
          )}

          {trigType === 'calculator_decoy' ? (
            <CalculatorDecoy
              busy={busy}
              onSecretTrigger={() => triggerSos('discreet', 'decoy_utility', 'silent')}
            />
          ) : (
            <div className="card space-y-3">
              <button
                type="button"
                onClick={handleDiscreetTap}
                className="w-full text-left font-bold text-sm text-navy select-none active:opacity-70"
              >
                📝 Packing &amp; Transit Checklist
              </button>
              <p className="text-xs text-gray-500">
                Keep ID, charger, local transit card, and route notes handy before boarding.
              </p>
              <p className="text-[11px] text-gray-400">
                Silent SOS trigger: tap the heading 3 times quickly, or hold below for 2 seconds (no siren).
              </p>
              <button
                type="button"
                onPointerDown={() => startHold('discreet', 'hold_to_activate', 'silent')}
                onPointerUp={cancelHold}
                onPointerLeave={cancelHold}
                onPointerCancel={cancelHold}
                onContextMenu={e => e.preventDefault()}
                disabled={busy || Boolean(activeEv)}
                className="btn-secondary py-3 text-sm touch-none select-none"
              >
                {activeEv ? 'SOS Active' : (holdPct > 0 ? `Confirming (${holdPct}%)…` : 'Hold 2s to Confirm Sync')}
              </button>
            </div>
          )}
        </div>
        <BottomNav />
      </div>
    )
  }

  return (
    <div className={`page overflow-x-hidden transition-colors duration-150 ${screenFlashOn && flashWhite ? 'bg-white' : ''}`}>
      <TopBar
        title="Emergency SOS"
        subtitle={activeEv ? 'Emergency alert active' : 'Select mode and hold 2 seconds'}
        action={
          <button
            type="button"
            onClick={() => setDiscreetCover(true)}
            className="bg-white/10 hover:bg-white/20 text-white text-xs font-semibold px-3 py-2 rounded-xl whitespace-nowrap"
          >
            Discreet Cover
          </button>
        }
      />

      <div className="page-content space-y-3">
        <ErrorBanner message={loadErr || error} onDismiss={() => setError('')} />
        {notice && <InfoBox variant="info">{notice}</InfoBox>}

        {activeEv ? (
          <ActiveSosPanel
            ev={activeEv}
            contacts={sosContacts}
            hasPin={Boolean(settings.has_sos_pin)}
            pendingCloseAction={pendingCloseAction}
            setPendingCloseAction={setPendingCloseAction}
            closePin={closePin}
            setClosePin={setClosePin}
            resNote={resNote}
            setResNote={setResNote}
            busy={busy}
            sirenOn={sirenOn}
            sirenStatusMsg={sirenStatusMsg}
            torchOn={torchOn}
            torchMsg={torchMsg}
            screenFlashOn={screenFlashOn}
            gpsStatusMsg={gpsStatusMsg}
            whatsappConfigured={Boolean(whatsappStatus.configured)}
            onStartLoudAlerts={activateLoudAlerts}
            onStopLoudAlerts={stopLoudAlertsKeepSosActive}
            onToggleScreenFlash={() => setScreenFlashOn(v => !v)}
            onRefreshGps={() => handleRefreshGps(activeEv.id)}
            onRetryWhatsapp={() => handleRetryWhatsapp(activeEv.id)}
            onClose={(action) => handleCloseSos(activeEv.id, action)}
            onRevokeShare={async () => {
              setBusy(true)
              try {
                await api.post(`/api/sos/events/${activeEv.id}/revoke-share`, {})
                setNotice('Share link revoked immediately.')
                await reload()
              } catch (e) { setError(e.message) }
              finally { setBusy(false) }
            }}
            onLogShare={(ch, c) => handleLogShare(activeEv, ch, c)}
            onCopyShare={async () => {
              const txt = buildShareText(activeEv)
              await navigator.clipboard?.writeText(txt).catch(() => {})
              await handleLogShare(activeEv, 'clipboard_copy')
              setNotice('Emergency message and link copied.')
            }}
          />
        ) : (
          /* ── MAIN SOS SCREEN ── */
          <div className="card space-y-4 border-risk/20 mt-1">
            {/* Mode Selector */}
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => setSosModeChoice('silent')}
                className={`p-3.5 rounded-2xl border-2 text-left transition-all min-w-0 ${
                  sosModeChoice === 'silent'
                    ? 'border-navy bg-navy/8 shadow-sm'
                    : 'border-gray-200 bg-cream'
                }`}
              >
                <p className="text-sm font-extrabold text-navy">🤫 Silent SOS</p>
                <p className="text-xs text-gray-600 mt-1 leading-snug">
                  Sends alert without playing a siren.
                </p>
              </button>

              <button
                type="button"
                onClick={() => setSosModeChoice('loud')}
                className={`p-3.5 rounded-2xl border-2 text-left transition-all min-w-0 ${
                  sosModeChoice === 'loud'
                    ? 'border-risk bg-risk/10 shadow-sm'
                    : 'border-gray-200 bg-cream'
                }`}
              >
                <p className="text-sm font-extrabold text-risk">📢 Loud SOS</p>
                <p className="text-xs text-gray-600 mt-1 leading-snug">
                  Plays loud siren &amp; sends alert.
                </p>
              </button>
            </div>

            {/* Optional short situation note */}
            <input
              className="input text-sm"
              placeholder="Optional note (e.g. cab number, landmark)"
              value={note}
              onChange={e => setNote(e.target.value)}
            />

            {/* Single Prominent 2-Second Hold Button */}
            <button
              type="button"
              onPointerDown={() => startHold('normal', 'hold_to_activate', sosModeChoice)}
              onPointerUp={cancelHold}
              onPointerLeave={cancelHold}
              onPointerCancel={cancelHold}
              onContextMenu={e => e.preventDefault()}
              disabled={busy}
              className={`relative overflow-hidden w-full min-h-[78px] rounded-2xl text-white shadow-md active:scale-[0.98] transition-transform touch-none select-none flex flex-col items-center justify-center px-4 py-3 ${
                sosModeChoice === 'loud' ? 'bg-risk' : 'bg-navy'
              }`}
            >
              {holdPct > 0 && (
                <span
                  className="absolute inset-y-0 left-0 bg-white/25 transition-all duration-75"
                  style={{ width: `${holdPct}%` }}
                />
              )}
              <span className="relative text-base font-extrabold tracking-wide">
                {busy
                  ? 'ACTIVATING SOS…'
                  : (holdPct > 0
                    ? `KEEP HOLDING (${holdPct}%)`
                    : 'HOLD TO ACTIVATE SOS')}
              </span>
              <span className="relative text-xs text-white/85 mt-0.5">
                {sosModeChoice === 'loud'
                  ? 'Hold 2 seconds · Loud Siren + Alert'
                  : 'Hold 2 seconds · Silent Alert (No Siren)'}
              </span>
            </button>

            {/* Small Readiness Indicator */}
            <div className="bg-cream rounded-xl px-3.5 py-2.5 text-xs text-gray-700 space-y-1">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span>
                  Contacts ready: <b className="text-navy">{sosContacts.length}</b>
                  {sosContacts.length === 0 && (
                    <Link to="/contacts" className="ml-1.5 text-teal font-semibold underline">Set up</Link>
                  )}
                </span>
                <span>
                  Location consent:{' '}
                  <b className={settings.location_sharing_consent ? 'text-safe' : 'text-amber-700'}>
                    {settings.location_sharing_consent ? 'Enabled' : 'Off'}
                  </b>
                </span>
              </div>
              <p className="text-[11px] text-gray-500">
                {whatsappStatus.configured
                  ? 'Automated WhatsApp alerts configured · Browser SOS works while app is open.'
                  : 'WhatsApp auto-send not configured · Manual share & 112 dialer ready while app is open.'}
              </p>
            </div>
          </div>
        )}

        {/* ── COLLAPSED SOS SETTINGS ── */}
        <details className="card">
          <summary className="flex items-center justify-between text-sm font-bold text-navy cursor-pointer list-none">
            <span>⚙️ SOS Settings</span>
            <Badge variant={settings.has_sos_pin ? 'safe' : 'gray'}>
              {settings.has_sos_pin ? 'PIN Set' : 'No PIN'}
            </Badge>
          </summary>

          <form onSubmit={handleSaveSettings} className="mt-4 pt-3 border-t border-gray-100 space-y-3">
            {/* Discreet Cover Setup */}
            <div className="bg-cream rounded-xl p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-bold text-navy">Discreet Cover</p>
                <button
                  type="button"
                  onClick={() => setDiscreetCover(true)}
                  className="text-xs font-semibold text-teal underline"
                >
                  Open Cover Now
                </button>
              </div>
              <p className="text-[11px] text-gray-500">
                Disguises the SOS screen as a calculator or checklist. Discreet triggers always activate Silent SOS.
              </p>
              <div>
                <label className="label">Cover Trigger Style</label>
                <select className="select text-xs" value={trigType} onChange={e => setTrigType(e.target.value)}>
                  {TRIGGERS.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
              </div>
              <label className="flex items-center gap-2 text-xs text-navy">
                <input type="checkbox" checked={defaultDiscreet} onChange={e => setDefDis(e.target.checked)} />
                Open Discreet Cover by default when visiting SOS
              </label>
            </div>

            {/* Optional Trip Attachment */}
            {(trips?.length ?? 0) > 0 && (
              <div>
                <label className="label">Link Trip Context</label>
                <select
                  className="select text-xs"
                  value={selectedTripId}
                  onChange={e => setSelectedTripId(e.target.value)}
                >
                  <option value="">Auto-attach active trip (default)</option>
                  {trips.map(t => (
                    <option key={t.id} value={t.id}>{t.title} ({t.origin_name} → {t.destination_name})</option>
                  ))}
                </select>
              </div>
            )}

            {/* Cancellation PIN Protection */}
            <div className="space-y-2">
              <label className="label">Cancellation PIN (Optional)</label>
              <div className="grid grid-cols-2 gap-2">
                {settings.has_sos_pin && (
                  <input
                    type="password"
                    className="input text-xs"
                    placeholder="Current PIN"
                    value={curPin}
                    onChange={e => setCurPin(e.target.value)}
                  />
                )}
                <input
                  type="password"
                  className={`input text-xs ${!settings.has_sos_pin ? 'col-span-2' : ''}`}
                  placeholder="New PIN (4–8 chars)"
                  value={newPin}
                  onChange={e => setNewPin(e.target.value)}
                />
              </div>
              <div className="flex gap-2">
                <button type="submit" disabled={busy} className="btn-primary py-2.5 text-xs flex-1">
                  Save Settings
                </button>
                {settings.has_sos_pin && (
                  <button
                    type="button"
                    disabled={busy || !curPin}
                    onClick={async () => {
                      setBusy(true)
                      setError('')
                      try {
                        await api.put('/api/sos/settings', { clear_pin: true, current_pin: curPin.trim() })
                        setCurPin('')
                        setNotice('SOS PIN removed.')
                        await reload()
                      } catch (e) { setError(e.message) }
                      finally { setBusy(false) }
                    }}
                    className="btn-ghost border border-gray-200 text-xs text-risk"
                  >
                    Clear PIN
                  </button>
                )}
              </div>
            </div>

            {/* Honest Browser/PWA Capabilities */}
            <div className="text-[11px] text-gray-500 bg-cream rounded-xl p-3 space-y-1">
              <p className="font-semibold text-navy">Browser / PWA Limitations</p>
              <p>
                Foreground siren ({platformCaps.supportedNow.foregroundSiren ? 'supported' : 'unsupported'}),
                camera torch ({platformCaps.supportedNow.cameraTorchProbe ? 'device-dependent' : 'unsupported'}),
                and foreground GPS ({platformCaps.supportedNow.foregroundGps ? 'supported' : 'unsupported'}) only run while the browser app stays open.
              </p>
              <p>
                Background siren, continuous tracking when the phone is locked or browser is closed, and hardware power/volume triggers require a native Android app.
              </p>
            </div>
          </form>
        </details>

        {/* ── COLLAPSED EMERGENCY HISTORY ── */}
        <details className="card mb-4">
          <summary className="flex items-center justify-between text-sm font-bold text-navy cursor-pointer list-none">
            <span>📜 Emergency History</span>
            <Badge variant="gray">{history.length}</Badge>
          </summary>

          <div className="mt-3 pt-3 border-t border-gray-100 space-y-2">
            {!history.length ? (
              <p className="text-xs text-gray-500 text-center py-2">No past SOS events recorded.</p>
            ) : (
              history.map(ev => (
                <div key={ev.id} className="bg-cream rounded-xl p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-navy">
                      {(ev.sos_mode || 'silent').toUpperCase()} SOS #{ev.id}
                    </span>
                    <Badge variant={ev.status === 'resolved' ? 'safe' : 'gray'}>
                      {String(ev.status).toUpperCase()}
                    </Badge>
                  </div>
                  <p className="text-gray-500">
                    {String(ev.activated_at).slice(0, 19).replace('T', ' ')} UTC · Location: {ev.location_status}
                  </p>
                  {ev.resolution_note && <p className="text-gray-600">Note: {ev.resolution_note}</p>}
                </div>
              ))
            )}
          </div>
        </details>
      </div>
      <BottomNav />
    </div>
  )
}

function ActiveSosPanel({
  ev, contacts, hasPin, pendingCloseAction, setPendingCloseAction,
  closePin, setClosePin, resNote, setResNote, busy,
  sirenOn, sirenStatusMsg, torchOn, torchMsg, screenFlashOn, gpsStatusMsg, whatsappConfigured,
  onStartLoudAlerts, onStopLoudAlerts, onToggleScreenFlash,
  onRefreshGps, onRetryWhatsapp, onClose, onRevokeShare, onLogShare, onCopyShare,
}) {
  const locMeta = LOC_STATUS_LABEL[ev.location_status] || { text: ev.location_status, variant: 'gray' }
  const shareText = buildShareText(ev)
  const sharePath = `/sos/share/${ev.share_token}`
  const isLoud = ev.sos_mode === 'loud'
  const attempts = ev.notification_attempts ?? []

  const sentCount = attempts.filter(a => a.delivery_status === 'sent').length
  const deliveredCount = attempts.filter(a => a.delivery_status === 'delivered').length
  const failedCount = attempts.filter(a => a.delivery_status === 'failed').length
  const unavailableCount = attempts.filter(a => a.delivery_status === 'unavailable').length

  return (
    <div className="space-y-3 mt-1">
      {/* 1. SOS ACTIVE Banner + Mode */}
      <div className="rounded-2xl bg-risk text-white p-4 shadow-md space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div>
            <p className="text-base font-extrabold tracking-wide">🚨 SOS ACTIVE</p>
            <p className="text-xs text-white/90">
              Mode: <b>{isLoud ? 'LOUD SOS' : 'SILENT SOS'}</b> · #{ev.id}
            </p>
          </div>
          <a
            href="tel:112"
            className="px-3.5 py-2 rounded-xl bg-white text-risk font-extrabold text-xs shadow-sm active:scale-95 shrink-0"
          >
            📞 Call 112
          </a>
        </div>

        <p className="text-[11px] text-white/85">
          Started: {String(ev.activated_at).slice(0, 19).replace('T', ' ')} UTC
          {ev.note ? ` · Note: ${ev.note}` : ''}
        </p>

        {/* Independent Stop Siren Control for Loud SOS */}
        {isLoud && (
          <div className="bg-black/20 rounded-xl p-3 space-y-2">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-bold">
                {sirenOn ? '🔊 Siren Playing' : '🔇 Siren Stopped'}
              </span>
              {torchOn && <span className="text-[11px] bg-white/20 px-2 py-0.5 rounded-full">🔦 Flashlight On</span>}
            </div>

            {sirenOn || torchOn || screenFlashOn ? (
              <button
                type="button"
                onClick={onStopLoudAlerts}
                className="w-full py-3 rounded-xl bg-white text-risk font-extrabold text-sm shadow active:scale-95"
              >
                🔇 Stop Siren
              </button>
            ) : (
              <button
                type="button"
                onClick={onStartLoudAlerts}
                className="w-full py-3 rounded-xl bg-white text-risk font-extrabold text-sm shadow active:scale-95"
              >
                🔊 Start Siren
              </button>
            )}

            <p className="text-[11px] text-white/90">
              Stopping the siren silences sound &amp; light only. Your SOS remains ACTIVE.
            </p>

            {(sirenStatusMsg || torchMsg) && (
              <p className="text-[11px] text-white/80">
                {[sirenStatusMsg, torchMsg].filter(Boolean).join(' · ')}
              </p>
            )}

            {!torchOn && (
              <button
                type="button"
                onClick={onToggleScreenFlash}
                className="w-full py-1.5 rounded-lg bg-white/15 text-white text-xs font-semibold"
              >
                {screenFlashOn ? 'Stop Screen Flash' : 'Use Screen Flash Instead of Torch'}
              </button>
            )}
          </div>
        )}
      </div>

      {/* 2. Available Location Status */}
      <div className="card space-y-2 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-sm text-navy">📍 Location Status</span>
          <Badge variant={locMeta.variant}>{locMeta.text}</Badge>
        </div>

        {ev.lat != null && ev.lon != null ? (
          <div className="space-y-1">
            <p className="text-gray-700 break-words">
              <code>{ev.lat.toFixed(5)}, {ev.lon.toFixed(5)}</code>
              {ev.accuracy_m != null ? ` (±${ev.accuracy_m} m)` : ''} · {ev.location_label}
            </p>
            <p className="text-[11px] text-gray-500">
              Updated {ev.location_age_seconds != null ? `${ev.location_age_seconds}s ago` : String(ev.location_timestamp || ev.activated_at).slice(0, 19).replace('T', ' ')}
              {' · '}Syncs in foreground while app stays open.
            </p>
            <div className="flex items-center gap-3 pt-1">
              <a
                href={`https://www.openstreetmap.org/?mlat=${ev.lat}&mlon=${ev.lon}#map=16/${ev.lat}/${ev.lon}`}
                target="_blank"
                rel="noreferrer"
                className="text-teal font-semibold hover:underline"
              >
                Open Map →
              </a>
              <button
                type="button"
                onClick={onRefreshGps}
                disabled={busy}
                className="text-navy font-semibold underline"
              >
                Refresh GPS
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <p className="text-risk">Location unavailable (permission denied, offline, or no fallback).</p>
            <button
              type="button"
              onClick={onRefreshGps}
              disabled={busy}
              className="btn-secondary py-2 text-xs"
            >
              🔄 Try Getting GPS Now
            </button>
          </div>
        )}

        {gpsStatusMsg && <p className="text-[11px] text-gray-500">{gpsStatusMsg}</p>}
      </div>

      {/* 3. Trusted-Contact Notification Status */}
      <div className="card space-y-2.5 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="font-bold text-sm text-navy">👥 Trusted-Contact Notifications</span>
          <Link to="/contacts" className="text-teal font-semibold hover:underline">Contacts →</Link>
        </div>

        {/* Honest Summary */}
        {whatsappConfigured ? (
          <div className="bg-cream rounded-xl p-2.5 space-y-1.5">
            <p className="text-navy font-medium">
              WhatsApp Cloud API: {deliveredCount} delivered · {sentCount} sent · {failedCount} failed
            </p>
            <button
              type="button"
              onClick={onRetryWhatsapp}
              disabled={busy}
              className="btn-secondary py-2 text-xs"
            >
              📲 Retry Automated WhatsApp Alert
            </button>
          </div>
        ) : (
          <div className="bg-cream rounded-xl p-2.5 text-gray-600">
            {unavailableCount > 0 || contacts.length > 0
              ? 'Automated WhatsApp delivery is not configured on this server. Share directly using the buttons below.'
              : 'No SOS trusted contacts enabled. Share manually below or call 112.'}
          </div>
        )}

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={async () => {
              if (navigator.share) {
                try {
                  await navigator.share({ title: 'SHE-Route Emergency Alert', text: shareText })
                  await onLogShare('web_share_api')
                  return
                } catch { /* fall through */ }
              }
              onCopyShare()
            }}
            className="btn-primary py-2.5 text-xs"
          >
            📤 Share Alert
          </button>
          <a
            href={`https://wa.me/?text=${encodeURIComponent(shareText)}`}
            target="_blank"
            rel="noreferrer"
            onClick={() => onLogShare('whatsapp_intent')}
            className="btn-secondary py-2.5 text-xs text-center flex items-center justify-center"
          >
            💬 WhatsApp Share
          </a>
        </div>

        {contacts.map(c => (
          <div key={c.id} className="bg-cream rounded-xl p-2.5 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-navy truncate">{c.name}</span>
              <span className="text-[11px] text-gray-500 shrink-0">{c.phone || c.email}</span>
            </div>
            <div className="flex gap-2 flex-wrap">
              {c.phone && (
                <>
                  <a
                    href={`tel:${c.phone}`}
                    onClick={() => onLogShare('tel_call', c)}
                    className="px-3 py-1.5 rounded-lg bg-risk text-white font-semibold"
                  >
                    📞 Call
                  </a>
                  <a
                    href={`sms:${c.phone}?body=${encodeURIComponent(shareText)}`}
                    onClick={() => onLogShare('sms_intent', c)}
                    className="px-3 py-1.5 rounded-lg bg-navy text-white font-semibold"
                  >
                    💬 SMS
                  </a>
                  <a
                    href={`https://wa.me/${String(c.phone).replace(/\D+/g, '')}?text=${encodeURIComponent(shareText)}`}
                    target="_blank"
                    rel="noreferrer"
                    onClick={() => onLogShare('whatsapp_direct_intent', c)}
                    className="px-3 py-1.5 rounded-lg bg-safe text-white font-semibold"
                  >
                    WhatsApp
                  </a>
                </>
              )}
              {c.email && (
                <a
                  href={`mailto:${c.email}?subject=${encodeURIComponent('SHE-Route Emergency Alert')}&body=${encodeURIComponent(shareText)}`}
                  onClick={() => onLogShare('mailto_intent', c)}
                  className="px-3 py-1.5 rounded-lg bg-teal text-white font-semibold"
                >
                  ✉️ Email
                </a>
              )}
            </div>
          </div>
        ))}

        {/* Share Link Status & Revocation */}
        <div className="flex items-center justify-between gap-2 pt-1 border-t border-gray-100">
          <span className="text-gray-600">
            Status link:{' '}
            <b className={ev.share_active ? 'text-safe' : 'text-risk'}>
              {ev.share_active ? 'Active' : (ev.share_revoked ? 'Revoked' : 'Expired')}
            </b>
          </span>
          {ev.share_active && (
            <div className="flex gap-3">
              <Link to={sharePath} className="text-teal font-semibold underline">Preview</Link>
              <button type="button" onClick={onRevokeShare} disabled={busy} className="text-risk font-semibold underline">
                Revoke
              </button>
            </div>
          )}
        </div>

        <details className="pt-1">
          <summary className="text-xs font-semibold text-navy cursor-pointer">
            Delivery Log ({attempts.length})
          </summary>
          <div className="mt-2 space-y-1.5">
            {attempts.map(att => (
              <div key={att.id} className="bg-cream rounded-lg px-2.5 py-2 text-[11px] space-y-0.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-navy">{att.contact_name} ({att.channel})</span>
                  <Badge variant={ATTEMPT_BADGE[att.delivery_status] || 'gray'}>
                    {att.delivery_status}
                  </Badge>
                </div>
                <p className="text-gray-500 break-words">{att.status_detail}</p>
                {att.provider_message_id && (
                  <p className="text-[10px] text-gray-400 break-all">ID: <code>{att.provider_message_id}</code></p>
                )}
              </div>
            ))}
          </div>
        </details>
      </div>

      {/* 4. Cancel / Resolve Emergency with Explicit Confirmation */}
      <div className="card space-y-3">
        <p className="text-sm font-bold text-navy">End Emergency SOS</p>

        {!pendingCloseAction ? (
          <div className="grid grid-cols-2 gap-2.5">
            <button
              type="button"
              onClick={() => setPendingCloseAction('resolve')}
              disabled={busy}
              className="btn-primary py-3 text-sm"
            >
              ✅ Resolve SOS
            </button>
            <button
              type="button"
              onClick={() => setPendingCloseAction('cancel')}
              disabled={busy}
              className="btn-secondary py-3 text-sm"
            >
              Cancel SOS
            </button>
          </div>
        ) : (
          <div className="bg-cream rounded-xl p-3 space-y-2.5 border border-gray-200">
            <p className="text-xs font-bold text-navy">
              {pendingCloseAction === 'resolve'
                ? 'Confirm you are safe and resolve this SOS?'
                : 'Confirm cancelling this SOS alert?'}
            </p>
            {hasPin && (
              <input
                type="password"
                className="input text-sm"
                placeholder="Enter SOS PIN *"
                value={closePin}
                onChange={e => setClosePin(e.target.value)}
              />
            )}
            <input
              className="input text-xs"
              placeholder="Optional note (e.g. Reached safe place)"
              value={resNote}
              onChange={e => setResNote(e.target.value)}
            />
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => onClose(pendingCloseAction)}
                disabled={busy}
                className="btn-danger flex-1 py-2.5 text-xs font-bold"
              >
                {pendingCloseAction === 'resolve' ? 'Confirm Resolve SOS' : 'Confirm Cancel SOS'}
              </button>
              <button
                type="button"
                onClick={() => { setPendingCloseAction(''); setClosePin('') }}
                disabled={busy}
                className="btn-ghost text-xs border border-gray-200"
              >
                Keep Active
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

function CalculatorDecoy({ busy, onSecretTrigger }) {
  const [expr, setExpr] = useState('0')
  const eqHoldRef = useRef(null)

  function press(ch) {
    if (ch === 'C') return setExpr('0')
    if (ch === '=') {
      if (expr === '911') {
        setExpr('0')
        return onSecretTrigger()
      }
      try {
        if (!/^[0-9+\-*/.() ]+$/.test(expr)) return setExpr('Error')
        const val = Function(`"use strict"; return (${expr})`)()
        setExpr(Number.isFinite(val) ? String(Number(val.toFixed(6))) : 'Error')
      } catch {
        setExpr('Error')
      }
      return
    }
    setExpr(prev => (prev === '0' || prev === 'Error' ? String(ch) : prev + ch))
  }

  return (
    <div className="card space-y-3">
      <div className="bg-navy text-white rounded-2xl p-4 text-right font-mono text-2xl truncate">
        {expr}
      </div>
      <div className="grid grid-cols-4 gap-2">
        {['7','8','9','/','4','5','6','*','1','2','3','-','C','0','=','+'].map(k => (
          <button
            key={k}
            type="button"
            disabled={busy}
            onClick={() => press(k)}
            onPointerDown={() => {
              if (k === '=') {
                eqHoldRef.current = setTimeout(() => {
                  onSecretTrigger()
                }, 1500)
              }
            }}
            onPointerUp={() => clearTimeout(eqHoldRef.current)}
            onPointerLeave={() => clearTimeout(eqHoldRef.current)}
            onPointerCancel={() => clearTimeout(eqHoldRef.current)}
            onContextMenu={e => e.preventDefault()}
            className={`py-3.5 rounded-xl font-bold text-base touch-none select-none ${
              k === '=' ? 'bg-teal text-white' : (['+','-','*','/','C'].includes(k) ? 'bg-navy/10 text-navy' : 'bg-cream text-navy')
            }`}
          >
            {k}
          </button>
        ))}
      </div>
      <p className="text-[11px] text-gray-400 text-center">
        Quick utility · Enter <code>911=</code> or hold <code>=</code> for 1.5s for Silent SOS.
      </p>
    </div>
  )
}
