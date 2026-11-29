import { useEffect, useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'
import LeafletMap from '../components/LeafletMap'

const REPORT_CATEGORIES = [
  'Poor lighting',
  'Harassment concerns',
  'Unsafe surroundings',
  'Transportation concerns',
  'Public facility problems',
  'Other safety concerns',
]

const CATEGORY_ICONS = {
  'Poor lighting':            '💡',
  'Harassment concerns':      '⚠️',
  'Unsafe surroundings':      '🚨',
  'Transportation concerns':  '🚌',
  'Public facility problems': '🏥',
  'Other safety concerns':    '📝',
}

const REPORT_STATUSES = ['Pending review', 'Verified', 'Rejected']

const SEVERITY_OPTIONS = [
  { value: 1, label: '1 — Info / Observation' },
  { value: 2, label: '2 — Moderate Concern' },
  { value: 3, label: '3 — Serious Concern' },
]

function statusBadgeVariant(status) {
  if (status === 'Verified') return 'safe'
  if (status === 'Rejected') return 'risk'
  return 'caution' // Pending review
}

export default function Community() {
  const { user } = useAuth()
  const isModerator = user?.role === 'moderator'

  const [tab, setTab] = useState('feed') // feed | submit | mine | moderate
  const [statusFilter, setStatusFilter] = useState(['Pending review', 'Verified'])
  const [catFilter, setCatFilter]       = useState('')
  const [daysFilter, setDaysFilter]     = useState('')

  const [reports, setReports]       = useState([])
  const [feedLoad, setFeedLoad]     = useState(true)
  const [selectedReport, setSelectedReport] = useState(null)
  const [error, setError]           = useState('')
  const [notice, setNotice]         = useState('')

  const { data: myReports, loading: mineLoad, run: reloadMine } = useApi(() => api.get('/api/reports/mine'))

  async function loadPublicReports() {
    setFeedLoad(true)
    setError('')
    try {
      const params = {}
      if (statusFilter.length) params.status = statusFilter.join(',')
      if (catFilter) params.category = catFilter
      if (daysFilter) params.days = daysFilter
      const res = await api.get('/api/reports', { params })
      setReports(res ?? [])
    } catch (e) {
      setError(e.message)
      setReports([])
    } finally {
      setFeedLoad(false)
    }
  }

  useEffect(() => {
    loadPublicReports()
  }, [statusFilter.join(','), catFilter, daysFilter]) // eslint-disable-line react-hooks/exhaustive-deps

  function toggleStatusFilter(st) {
    setStatusFilter(prev =>
      prev.includes(st) ? prev.filter(x => x !== st) : [...prev, st]
    )
  }

  const verifiedCount = reports.filter(r => r.status === 'Verified').length
  const pendingCount  = reports.filter(r => r.status === 'Pending review').length
  const rejectedCount = reports.filter(r => r.status === 'Rejected').length

  return (
    <div className="page">
      <TopBar
        title="Community Reports"
        subtitle="Location-based safety observations & verification"
        action={
          <button
            onClick={() => { setTab(tab === 'submit' ? 'feed' : 'submit'); setNotice('') }}
            className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors"
          >
            {tab === 'submit' ? 'View Feed' : '+ Report'}
          </button>
        }
      />

      <div className="page-content">
        <ErrorBanner message={error} onDismiss={() => setError('')} />
        {notice && <div className="mt-3"><InfoBox variant="success">{notice}</InfoBox></div>}

        {/* Primary Tabs */}
        <div className="grid grid-cols-4 gap-1.5 mt-3 bg-white p-1 rounded-xl border border-gray-100">
          {[
            { id: 'feed',     label: 'Feed & Map' },
            { id: 'submit',   label: 'Submit' },
            { id: 'mine',     label: `Mine (${myReports?.length ?? 0})` },
            { id: 'moderate', label: 'Moderate' },
          ].map(t => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`py-2 rounded-lg text-[11px] font-bold transition-colors ${
                tab === t.id ? 'bg-navy text-white shadow-sm' : 'text-gray-500 hover:text-navy'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* ── TAB 1: PUBLIC FEED & MAP ── */}
        {tab === 'feed' && (
          <div className="mt-3 space-y-3">
            {/* Filters */}
            <div className="card space-y-2.5">
              <div className="flex flex-wrap gap-1.5">
                {REPORT_STATUSES.map(st => {
                  const on = statusFilter.includes(st)
                  return (
                    <button
                      key={st}
                      type="button"
                      onClick={() => toggleStatusFilter(st)}
                      className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${
                        on ? 'bg-navy text-white border-navy' : 'bg-cream text-gray-600 border-gray-200'
                      }`}
                    >
                      {st}
                    </button>
                  )
                })}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <select className="select py-2 text-xs" value={catFilter} onChange={e => setCatFilter(e.target.value)}>
                  <option value="">All Categories</option>
                  {REPORT_CATEGORIES.map(c => <option key={c} value={c}>{CATEGORY_ICONS[c]} {c}</option>)}
                </select>
                <select className="select py-2 text-xs" value={daysFilter} onChange={e => setDaysFilter(e.target.value)}>
                  <option value="">All Time</option>
                  <option value="1">Last 24 hours</option>
                  <option value="7">Last 7 days</option>
                  <option value="30">Last 30 days</option>
                </select>
              </div>
            </div>

            {feedLoad ? (
              <div className="py-10 text-center text-sm text-gray-400">Loading community reports…</div>
            ) : !reports.length ? (
              <EmptyState
                icon="💬"
                title="No matching reports"
                body="No community safety reports match your selected filters."
                action={<button onClick={() => setTab('submit')} className="btn-primary text-sm">+ Submit Report</button>}
              />
            ) : (
              <>
                <div className="grid grid-cols-4 gap-2 text-center">
                  <CountTile label="Shown"    value={reports.length} color="text-navy" />
                  <CountTile label="Verified" value={verifiedCount}  color="text-safe" />
                  <CountTile label="Pending"  value={pendingCount}   color="text-caution" />
                  <CountTile label="Rejected" value={rejectedCount}  color="text-risk" />
                </div>

                {/* Interactive Leaflet map with report pins */}
                <LeafletMap
                  communityReports={reports}
                  highlightedPlace={
                    selectedReport
                      ? {
                          name: `${selectedReport.category} — ${selectedReport.location_name}`,
                          lat: selectedReport.lat,
                          lon: selectedReport.lon,
                          category: selectedReport.status,
                          source: `Report #${selectedReport.id}`,
                        }
                      : null
                  }
                  onSelectReport={setSelectedReport}
                  heightClass="h-[260px]"
                />
                <p className="text-[11px] text-gray-400">
                  Tap any marker or report card below to inspect details. Green = Verified, Amber = Pending review, Red = Rejected.
                </p>

                {selectedReport && (
                  <ReportDetailCard
                    report={selectedReport}
                    onClose={() => setSelectedReport(null)}
                  />
                )}

                <SectionTitle>Reports Feed ({reports.length})</SectionTitle>
                <div className="space-y-2.5">
                  {reports.map(r => (
                    <ReportCard
                      key={r.id}
                      report={r}
                      active={selectedReport?.id === r.id}
                      onSelect={() => setSelectedReport(r)}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
        )}

        {/* ── TAB 2: SUBMIT REPORT ── */}
        {tab === 'submit' && (
          <SubmitReportTab
            onSubmitted={async (created) => {
              setNotice(`Report #${created.id} submitted with status "${created.status}".`)
              await Promise.all([loadPublicReports(), reloadMine()])
              setSelectedReport(created)
              setTab('mine')
            }}
            onError={setError}
          />
        )}

        {/* ── TAB 3: MY SUBMITTED REPORTS ── */}
        {tab === 'mine' && (
          <div className="mt-3 space-y-3">
            {mineLoad ? (
              <PageLoader />
            ) : !myReports?.length ? (
              <EmptyState
                icon="📋"
                title="No reports submitted yet"
                body="Reports you submit appear here with their current moderation status and any moderator notes."
                action={<button onClick={() => setTab('submit')} className="btn-primary text-sm">Submit a Report</button>}
              />
            ) : (
              <>
                {selectedReport && (
                  <ReportDetailCard report={selectedReport} onClose={() => setSelectedReport(null)} />
                )}
                <div className="space-y-2.5">
                  {myReports.map(r => (
                    <ReportCard
                      key={r.id}
                      report={r}
                      showModerationNote
                      active={selectedReport?.id === r.id}
                      onSelect={() => setSelectedReport(r)}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
        )}

        {/* ── TAB 4: MODERATION CONSOLE ── */}
        {tab === 'moderate' && (
          <ModerationTab
            isModerator={isModerator}
            onModerated={async (updated) => {
              setNotice(`Report #${updated.id} updated to "${updated.status}".`)
              await Promise.all([loadPublicReports(), reloadMine()])
            }}
            onError={setError}
          />
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function CountTile({ label, value, color }) {
  return (
    <div className="card py-2.5 px-1">
      <p className={`text-lg font-extrabold ${color}`}>{value}</p>
      <p className="text-[10px] text-gray-500">{label}</p>
    </div>
  )
}

function ReportCard({ report, onSelect, active, showModerationNote = false }) {
  const icon = CATEGORY_ICONS[report.category] ?? '💬'
  return (
    <button
      type="button"
      onClick={onSelect}
      className={`card w-full text-left py-3 transition-all ${active ? 'ring-2 ring-teal' : ''}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-semibold text-sm text-navy truncate">
            {icon} {report.category}
          </p>
          <p className="text-xs text-gray-600 truncate mt-0.5">📍 {report.location_name}</p>
        </div>
        <Badge variant={statusBadgeVariant(report.status)}>{report.status}</Badge>
      </div>
      <p className="text-xs text-gray-600 mt-2 line-clamp-2">{report.description}</p>
      <div className="flex items-center justify-between text-[11px] text-gray-400 mt-2 pt-2 border-t border-gray-100">
        <span>Severity {report.severity}/3 · {String(report.observed_at || '').slice(0, 16).replace('T', ' ')}</span>
        <span className="text-teal font-semibold">Details →</span>
      </div>
      {showModerationNote && report.moderation_note && (
        <p className="text-[11px] text-lavender-dark bg-lavender/10 rounded-lg px-2.5 py-1.5 mt-2">
          Moderation Note: {report.moderation_note}
        </p>
      )}
    </button>
  )
}

function ReportDetailCard({ report, onClose }) {
  const icon = CATEGORY_ICONS[report.category] ?? '💬'
  return (
    <div className="card border-teal/30 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-bold uppercase text-teal-dark tracking-wider">Report #{report.id} Details</p>
          <p className="font-bold text-base text-navy mt-0.5">{icon} {report.category}</p>
        </div>
        <button onClick={onClose} className="text-xs font-bold text-gray-400 px-1.5 py-0.5">✕</button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={statusBadgeVariant(report.status)}>{report.status}</Badge>
        <Badge variant="gray">Severity {report.severity}/3</Badge>
        <span className="text-[11px] text-gray-400">{report.reporter_label || 'Anonymous community member'}</span>
      </div>

      <p className="text-xs text-navy"><b>Location:</b> {report.location_name} (<code>{Number(report.lat).toFixed(5)}, {Number(report.lon).toFixed(5)}</code>)</p>
      <p className="text-xs text-gray-700 leading-relaxed">{report.description}</p>

      {report.supporting_details && (
        <p className="text-xs text-gray-600 bg-cream rounded-xl px-3 py-2">
          <b>Supporting Details:</b> {report.supporting_details}
        </p>
      )}

      {report.moderation_note && (
        <p className="text-xs text-lavender-dark bg-lavender/10 rounded-xl px-3 py-2">
          <b>Moderator Note:</b> {report.moderation_note}
        </p>
      )}

      <div className="text-[11px] text-gray-400 pt-1 border-t border-gray-100 space-y-0.5">
        <p>Observed: {String(report.observed_at || '').slice(0, 19).replace('T', ' ')}</p>
        <p>Submitted: {String(report.created_at || '').slice(0, 19).replace('T', ' ')}</p>
        {report.moderated_at && <p>Moderated: {String(report.moderated_at).slice(0, 19).replace('T', ' ')}</p>}
      </div>
    </div>
  )
}

function SubmitReportTab({ onSubmitted, onError }) {
  const now = new Date()
  const localDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
  const localTime = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`

  const [searchQ, setSearchQ]           = useState('')
  const [searchRes, setSearchRes]       = useState([])
  const [searching, setSearching]       = useState(false)
  const [pin, setPin]                   = useState(null)
  const [gpsLoading, setGpsLoading]     = useState(false)

  const [category, setCategory]         = useState(REPORT_CATEGORIES[0])
  const [locationName, setLocationName] = useState('')
  const [obsDate, setObsDate]           = useState(localDate)
  const [obsTime, setObsTime]           = useState(localTime)
  const [severity, setSeverity]         = useState(2)
  const [description, setDescription]   = useState('')
  const [supporting, setSupporting]     = useState('')
  const [submitting, setSubmitting]     = useState(false)

  async function handleSearch(e) {
    e.preventDefault()
    if (searchQ.trim().length < 2) return
    setSearching(true)
    onError('')
    try {
      const res = await api.get('/api/geo/search', { params: { q: searchQ.trim(), limit: 5 } })
      setSearchRes(res?.results ?? [])
      if (res?.available === false && res?.error) onError(res.error)
    } catch (err) {
      onError(err.message)
    } finally {
      setSearching(false)
    }
  }

  function handleGps() {
    if (!navigator.geolocation) {
      onError('Geolocation is not supported by this browser.')
      return
    }
    setGpsLoading(true)
    onError('')
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGpsLoading(false)
        setPin({ lat: Number(pos.coords.latitude.toFixed(6)), lon: Number(pos.coords.longitude.toFixed(6)) })
        if (!locationName.trim()) setLocationName('Current GPS Location')
      },
      err => {
        setGpsLoading(false)
        onError(
          err.code === 1
            ? 'Location permission denied. Note: Android Chrome requires HTTPS or localhost (via adb reverse) for GPS access.'
            : `Location lookup failed: ${err.message}`
        )
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
    )
  }

  async function handleSubmit(e) {
    e.preventDefault()
    if (!pin) return onError('Select a location via search, GPS, or map tap before submitting.')
    if (!locationName.trim()) return onError('Location / landmark name is required.')
    if (description.trim().length < 10) return onError('Description must be at least 10 characters.')

    setSubmitting(true)
    onError('')
    try {
      const created = await api.post('/api/reports', {
        location_name: locationName.trim(),
        lat: pin.lat,
        lon: pin.lon,
        category,
        description: description.trim(),
        supporting_details: supporting.trim(),
        severity: Number(severity),
        observed_at: `${obsDate}T${obsTime}:00`,
      })
      setDescription('')
      setSupporting('')
      setLocationName('')
      setPin(null)
      await onSubmitted(created)
    } catch (err) {
      onError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mt-3 space-y-3">
      <InfoBox variant="info">
        Personal details are never shown publicly. Every new submission starts as <b>Pending review</b> and requires moderator verification.
      </InfoBox>

      {/* Step 1: Location selection */}
      <div className="card space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">1. Pick Report Location</p>
          <button
            type="button"
            onClick={handleGps}
            disabled={gpsLoading}
            className="bg-navy text-white text-xs font-semibold px-3 py-1.5 rounded-xl"
          >
            {gpsLoading ? 'GPS…' : '📍 Use My GPS'}
          </button>
        </div>

        <form onSubmit={handleSearch} className="flex gap-2">
          <input
            className="input py-2 flex-1"
            placeholder="Search street, landmark, or area…"
            value={searchQ}
            onChange={e => setSearchQ(e.target.value)}
          />
          <button type="submit" disabled={searching} className="btn-secondary w-auto px-3 py-2 text-xs">
            {searching ? '…' : 'Find'}
          </button>
        </form>

        {searchRes.length > 0 && (
          <div className="space-y-1 max-h-40 overflow-y-auto">
            {searchRes.map((it, i) => (
              <button
                key={i}
                type="button"
                onClick={() => {
                  setPin({ lat: Number(it.lat), lon: Number(it.lon) })
                  setLocationName(it.name || it.display_name?.split(',')[0] || '')
                  setSearchRes([])
                }}
                className="w-full text-left px-3 py-2 rounded-xl bg-cream hover:bg-teal/10 text-xs"
              >
                <p className="font-semibold text-navy truncate">{it.name}</p>
                <p className="text-[11px] text-gray-500 truncate">{it.display_name}</p>
              </button>
            ))}
          </div>
        )}

        <LeafletMap
          pickedPin={pin}
          onMapClick={(coords) => setPin(coords)}
          heightClass="h-[220px]"
        />
        <p className="text-[11px] text-gray-500">
          {pin
            ? `Selected coordinates: ${pin.lat.toFixed(5)}, ${pin.lon.toFixed(5)} (tap map to adjust)`
            : 'Tap anywhere on the map, search above, or use GPS to set coordinates.'}
        </p>
      </div>

      {/* Step 2: Report details */}
      <form onSubmit={handleSubmit} className="card space-y-3">
        <p className="text-xs font-bold uppercase text-navy-lighter tracking-wider">2. Observation Details</p>

        <div>
          <label className="label">Report Category *</label>
          <select className="select" value={category} onChange={e => setCategory(e.target.value)}>
            {REPORT_CATEGORIES.map(c => (
              <option key={c} value={c}>{CATEGORY_ICONS[c]} {c}</option>
            ))}
          </select>
        </div>

        <div>
          <label className="label">Location / Landmark *</label>
          <input
            className="input"
            placeholder="e.g. Underpass near Bus Stand"
            value={locationName}
            onChange={e => setLocationName(e.target.value)}
            required
          />
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="label">Observation Date</label>
            <input type="date" className="input" max={localDate} value={obsDate} onChange={e => setObsDate(e.target.value)} required />
          </div>
          <div>
            <label className="label">Observation Time</label>
            <input type="time" className="input" value={obsTime} onChange={e => setObsTime(e.target.value)} required />
          </div>
        </div>

        <div>
          <label className="label">Severity</label>
          <select className="select" value={severity} onChange={e => setSeverity(Number(e.target.value))}>
            {SEVERITY_OPTIONS.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </div>

        <div>
          <div className="flex justify-between">
            <label className="label">Description * (min 10 chars)</label>
            <span className="text-[11px] text-gray-400">{description.length}/600</span>
          </div>
          <textarea
            className="textarea"
            rows={3}
            maxLength={600}
            placeholder="Describe what you observed without sharing personal info."
            value={description}
            onChange={e => setDescription(e.target.value)}
            required
          />
        </div>

        <div>
          <label className="label">Supporting Details (optional)</label>
          <input
            className="input"
            placeholder="e.g. Lighting condition, time window, nearby landmark"
            value={supporting}
            onChange={e => setSupporting(e.target.value)}
          />
        </div>

        <button type="submit" disabled={submitting} className="btn-primary py-3 text-sm">
          {submitting ? 'Submitting…' : '📝 Submit Safety Report'}
        </button>
      </form>
    </div>
  )
}

function ModerationTab({ isModerator, onModerated, onError }) {
  const { data: allReports, loading, run: reloadAll } = useApi(() => api.get('/api/reports'), {
    autoRun: isModerator,
    deps: [isModerator],
  })
  const [selectedId, setSelectedId] = useState(null)
  const [newStatus, setNewStatus]   = useState('Verified')
  const [modNote, setModNote]       = useState('')
  const [saving, setSaving]         = useState(false)

  useEffect(() => {
    if (!allReports?.length) return
    const target = allReports.find(r => r.id === selectedId) ?? allReports[0]
    setSelectedId(target.id)
    setNewStatus(target.status)
    setModNote(target.moderation_note || '')
  }, [allReports]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!isModerator) {
    return (
      <div className="mt-3">
        <InfoBox variant="warn">
          <b>Moderator access required.</b> Ordinary users cannot verify or moderate community submissions (including their own reports). Moderation requires a Moderator role configured on the account.
        </InfoBox>
      </div>
    )
  }

  if (loading) return <div className="py-10 text-center text-sm text-gray-400">Loading reports for review…</div>
  if (!allReports?.length) {
    return <EmptyState icon="🛡️" title="No reports to moderate" body="No community reports exist in the database yet." />
  }

  const current = allReports.find(r => r.id === selectedId) ?? allReports[0]

  async function submitModeration(e) {
    e.preventDefault()
    if (!current) return
    setSaving(true)
    onError('')
    try {
      const updated = await api.patch(`/api/reports/${current.id}/status`, {
        status: newStatus,
        moderation_note: modNote,
      })
      await reloadAll()
      await onModerated(updated)
    } catch (err) {
      onError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mt-3 space-y-3">
      <InfoBox variant="success">Moderator access active. Review submissions and update their verification status.</InfoBox>

      <div className="card space-y-3">
        <div>
          <label className="label">Select Report</label>
          <select
            className="select text-xs"
            value={current.id}
            onChange={e => {
              const found = allReports.find(r => r.id === Number(e.target.value))
              if (found) {
                setSelectedId(found.id)
                setNewStatus(found.status)
                setModNote(found.moderation_note || '')
              }
            }}
          >
            {allReports.map(r => (
              <option key={r.id} value={r.id}>
                #{r.id} [{r.status}] {r.category} — {r.location_name}
              </option>
            ))}
          </select>
        </div>

        <div className="bg-cream rounded-xl p-3 text-xs space-y-1">
          <div className="flex items-center justify-between">
            <span className="font-bold text-navy">Report #{current.id}</span>
            <Badge variant={statusBadgeVariant(current.status)}>{current.status}</Badge>
          </div>
          <p className="text-gray-600"><b>Location:</b> {current.location_name} (<code>{current.lat.toFixed(5)}, {current.lon.toFixed(5)}</code>)</p>
          <p className="text-gray-700">{current.description}</p>
          {current.supporting_details && <p className="text-gray-500"><b>Supporting:</b> {current.supporting_details}</p>}
        </div>

        <form onSubmit={submitModeration} className="space-y-3">
          <div>
            <label className="label">New Status</label>
            <select className="select" value={newStatus} onChange={e => setNewStatus(e.target.value)}>
              {REPORT_STATUSES.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          <div>
            <label className="label">Moderation Note (sent to reporter)</label>
            <input
              className="input"
              placeholder="Reason for verification / rejection…"
              value={modNote}
              onChange={e => setModNote(e.target.value)}
            />
          </div>
          <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
            {saving ? 'Updating…' : '🛡️ Update Report Status'}
          </button>
        </form>
      </div>
    </div>
  )
}
