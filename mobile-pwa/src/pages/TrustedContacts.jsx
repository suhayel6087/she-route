import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const CHECKIN_INTERVALS = [15, 30, 60, 120, 240]

const SAFE_TRANSPORT_REQS = [
  'Well-lit official stations / stops',
  'Daylight departure & arrival preferred',
  'Verified cab / ride details when available',
  'Fewer late-night transfers',
  'Reserved / women-preferred seating when offered',
]

const SAFE_ACCOMMODATION_REQS = [
  '24/7 front desk / staffed reception',
  'Well-lit entrance & surrounding streets',
  'Near public transit & medical assistance',
  'Verified property with private lockable room',
  'Lower/middle floor or elevator access',
  'Women-only / female-friendly stay option',
]

export default function TrustedContacts() {
  const { data: profile, loading, error: loadErr, run: reload } = useApi(() => api.get('/api/safety-profile'))

  const [contacts, setContacts] = useState([])
  const [showAdd, setShowAdd]   = useState(false)
  const [editingId, setEditId]  = useState(null)
  const [busy, setBusy]         = useState(false)
  const [error, setError]       = useState('')
  const [notice, setNotice]     = useState('')

  // Safety profile form state
  const [intervalMin, setIntervalMin]     = useState(60)
  const [medNotes, setMedNotes]           = useState('')
  const [msgTemplate, setMsgTemplate]     = useState('')
  const [locConsent, setLocConsent]       = useState(false)
  const [shareLive, setShareLive]         = useState(true)
  const [shareItin, setShareItin]         = useState(true)
  const [discreetDef, setDiscreetDef]     = useState(false)
  const [trReqs, setTrReqs]               = useState([])
  const [stayReqs, setStayReqs]           = useState([])

  useEffect(() => {
    if (!profile) return
    setContacts(profile.trusted_contacts ?? [])
    setIntervalMin(Number(profile.checkin_interval_minutes || 60))
    setMedNotes(profile.medical_allergy_notes || '')
    setMsgTemplate(profile.emergency_message_template || '')
    setLocConsent(Boolean(profile.location_sharing_consent))
    setShareLive(Boolean(profile.share_live_coords))
    setShareItin(Boolean(profile.share_trip_itinerary))
    setDiscreetDef(Boolean(profile.discreet_mode_default))
    setTrReqs(profile.preferred_safe_transport || [])
    setStayReqs(profile.accommodation_safety_reqs || [])
  }, [profile])

  async function handleSetPrimary(cid) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.put(`/api/trusted-contacts/${cid}`, { is_primary: true })
      setNotice('Primary trusted contact updated.')
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleDelete(contact) {
    if (!confirm(`Remove "${contact.name}" from your trusted contacts?`)) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.delete(`/api/trusted-contacts/${contact.id}`)
      setNotice(`Removed "${contact.name}".`)
      if (editingId === contact.id) setEditId(null)
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleSaveProfile(e) {
    e.preventDefault()
    if (msgTemplate.trim().length < 10) {
      return setError('Emergency message template must be at least 10 characters.')
    }
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.put('/api/safety-profile', {
        checkin_interval_minutes: Number(intervalMin),
        emergency_message_template: msgTemplate.trim(),
        location_sharing_consent: locConsent,
        share_live_coords: shareLive,
        share_trip_itinerary: shareItin,
        discreet_mode_default: discreetDef,
        preferred_safe_transport: trReqs,
        accommodation_safety_reqs: stayReqs,
        medical_allergy_notes: medNotes.trim(),
      })
      setNotice('Personal Safety Profile settings saved.')
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  function toggleList(list, setList, val) {
    setList(prev => (prev.includes(val) ? prev.filter(x => x !== val) : [...prev, val]))
  }

  if (loading && !profile) return <PageLoader />

  return (
    <div className="page">
      <TopBar
        title="Trusted Contacts & Safety"
        subtitle="Emergency circle, permissions & preferences"
        action={
          <button
            onClick={() => setShowAdd(v => !v)}
            className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors"
          >
            {showAdd ? 'Close' : '+ Contact'}
          </button>
        }
      />

      <div className="page-content">
        <ErrorBanner message={loadErr || error} onDismiss={() => setError('')} />
        {notice && <div className="mt-3"><InfoBox variant="success">{notice}</InfoBox></div>}

        {showAdd && (
          <ContactForm
            mode="add"
            defaultPriority={contacts.length + 1}
            defaultPrimary={contacts.length === 0}
            busy={busy}
            onSubmit={async (payload) => {
              setBusy(true)
              setError('')
              setNotice('')
              try {
                await api.post('/api/trusted-contacts', payload)
                setShowAdd(false)
                setNotice('Trusted contact added and saved.')
                await reload()
              } catch (e) {
                setError(e.message)
              } finally {
                setBusy(false)
              }
            }}
            onCancel={() => setShowAdd(false)}
          />
        )}

        <SectionTitle>Trusted Emergency Circle ({contacts.length})</SectionTitle>
        {!contacts.length ? (
          <EmptyState
            icon="👥"
            title="No trusted contacts yet"
            body="Add trusted family or friends to authorize Journey Guardian location sharing and quick SOS sync."
            action={
              <button onClick={() => setShowAdd(true)} className="btn-primary text-sm">
                + Add Trusted Contact
              </button>
            }
          />
        ) : (
          <div className="space-y-3">
            {contacts.map(c => (
              <div key={c.id} className="card space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      {c.is_primary ? (
                        <Badge variant="safe">⭐ Primary</Badge>
                      ) : (
                        <Badge variant="gray">#{c.priority_order}</Badge>
                      )}
                      <p className="font-bold text-sm text-navy truncate">{c.name}</p>
                      {c.relationship && <span className="text-xs text-gray-500">({c.relationship})</span>}
                    </div>
                    <p className="text-xs text-gray-600 mt-1">
                      {c.phone ? `📞 ${c.phone}` : ''}
                      {c.phone && c.email ? ' · ' : ''}
                      {c.email ? `✉️ ${c.email}` : ''}
                    </p>
                    <div className="flex flex-wrap gap-1.5 mt-1.5">
                      <Badge variant={c.notify_on_sos ? 'purple' : 'gray'}>
                        SOS Alerts: {c.notify_on_sos ? 'On' : 'Off'}
                      </Badge>
                      <Badge variant={c.allow_live_location ? 'teal' : 'gray'}>
                        Location Share: {c.allow_live_location ? 'Allowed' : 'Off'}
                      </Badge>
                    </div>
                    {c.notes && <p className="text-[11px] text-gray-400 mt-1">{c.notes}</p>}
                  </div>
                </div>

                <div className="flex flex-wrap gap-2 pt-2 border-t border-gray-100">
                  {!c.is_primary && (
                    <button
                      onClick={() => handleSetPrimary(c.id)}
                      disabled={busy}
                      className="px-3 py-1.5 rounded-lg bg-safe/10 text-safe text-xs font-semibold"
                    >
                      Set Primary
                    </button>
                  )}
                  <button
                    onClick={() => setEditId(editingId === c.id ? null : c.id)}
                    className="px-3 py-1.5 rounded-lg bg-teal/10 text-teal-dark text-xs font-semibold"
                  >
                    {editingId === c.id ? 'Close Edit' : '✏️ Edit'}
                  </button>
                  <button
                    onClick={() => handleDelete(c)}
                    disabled={busy}
                    className="px-3 py-1.5 rounded-lg bg-risk/10 text-risk text-xs font-semibold ml-auto"
                  >
                    Delete
                  </button>
                </div>

                {editingId === c.id && (
                  <ContactForm
                    mode="edit"
                    initial={c}
                    busy={busy}
                    onSubmit={async (payload) => {
                      setBusy(true)
                      setError('')
                      setNotice('')
                      try {
                        await api.put(`/api/trusted-contacts/${c.id}`, payload)
                        setEditId(null)
                        setNotice(`Updated "${payload.name}".`)
                        await reload()
                      } catch (e) {
                        setError(e.message)
                      } finally {
                        setBusy(false)
                      }
                    }}
                    onCancel={() => setEditId(null)}
                  />
                )}
              </div>
            ))}
          </div>
        )}

        {/* Personal Safety Profile Preferences */}
        <SectionTitle>Safety Profile &amp; Permissions</SectionTitle>
        <form onSubmit={handleSaveProfile} className="card space-y-3 mb-4">
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="label">Check-In Interval</label>
              <select className="select" value={intervalMin} onChange={e => setIntervalMin(Number(e.target.value))}>
                {CHECKIN_INTERVALS.map(m => <option key={m} value={m}>Every {m} min</option>)}
              </select>
            </div>
            <div>
              <label className="label">Medical / Allergies</label>
              <input className="input" placeholder="Blood group, allergies" value={medNotes} onChange={e => setMedNotes(e.target.value)} />
            </div>
          </div>

          <div>
            <label className="label">Emergency Message Template</label>
            <textarea
              className="textarea text-xs"
              rows={2}
              value={msgTemplate}
              onChange={e => setMsgTemplate(e.target.value)}
            />
            <p className="text-[10px] text-gray-400 mt-1">
              Supported placeholders: {'{traveler_name}'}, {'{location}'}, {'{coords_url}'}, {'{timestamp}'}
            </p>
          </div>

          <div className="bg-cream rounded-xl p-3 space-y-2 text-xs text-navy">
            <p className="text-[11px] font-bold uppercase text-navy-lighter">Location-Sharing &amp; Privacy</p>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={locConsent} onChange={e => setLocConsent(e.target.checked)} />
              <span>Allow user-initiated location sharing with permitted trusted contacts</span>
            </label>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={shareLive} onChange={e => setShareLive(e.target.checked)} />
              <span>Include last known coordinates in active journey share links</span>
            </label>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={shareItin} onChange={e => setShareItin(e.target.checked)} />
              <span>Include active trip summary/stay details in journey share links</span>
            </label>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={discreetDef} onChange={e => setDiscreetDef(e.target.checked)} />
              <span>Prefer discreet mode defaults</span>
            </label>
          </div>

          <div className="space-y-1.5">
            <label className="label">Safe Transport Preferences</label>
            <div className="flex flex-wrap gap-1.5">
              {SAFE_TRANSPORT_REQS.map(r => {
                const on = trReqs.includes(r)
                return (
                  <button
                    key={r} type="button"
                    onClick={() => toggleList(trReqs, setTrReqs, r)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      on ? 'bg-navy text-white border-navy' : 'bg-white text-gray-600 border-gray-200'
                    }`}
                  >
                    {r}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="label">SafeStay Accommodation Requirements</label>
            <div className="flex flex-wrap gap-1.5">
              {SAFE_ACCOMMODATION_REQS.map(r => {
                const on = stayReqs.includes(r)
                return (
                  <button
                    key={r} type="button"
                    onClick={() => toggleList(stayReqs, setStayReqs, r)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      on ? 'bg-teal text-white border-teal' : 'bg-white text-gray-600 border-gray-200'
                    }`}
                  >
                    {r}
                  </button>
                )
              })}
            </div>
          </div>

          <button type="submit" disabled={busy} className="btn-primary py-3 text-sm">
            {busy ? 'Saving…' : '🛡️ Save Safety Profile'}
          </button>
        </form>
      </div>
      <BottomNav />
    </div>
  )
}

function ContactForm({ mode, initial, defaultPriority = 1, defaultPrimary = false, busy, onSubmit, onCancel }) {
  const [name, setName]     = useState(initial?.name || '')
  const [rel, setRel]       = useState(initial?.relationship || '')
  const [phone, setPhone]   = useState(initial?.phone || '')
  const [email, setEmail]   = useState(initial?.email || '')
  const [prio, setPrio]     = useState(initial?.priority_order ?? defaultPriority)
  const [prim, setPrim]     = useState(initial ? Boolean(initial.is_primary) : defaultPrimary)
  const [sos, setSos]       = useState(initial ? Boolean(initial.notify_on_sos) : true)
  const [loc, setLoc]       = useState(initial ? Boolean(initial.allow_live_location) : true)
  const [notes, setNotes]   = useState(initial?.notes || '')
  const [localErr, setLocalErr] = useState('')

  function submit(e) {
    e.preventDefault()
    if (name.trim().length < 2) {
      return setLocalErr('Contact name must be at least 2 characters.')
    }
    if (!phone.trim() && !email.trim()) {
      return setLocalErr('Please provide at least a phone number or email address.')
    }
    setLocalErr('')
    onSubmit({
      name: name.trim(),
      relationship: rel.trim(),
      phone: phone.trim(),
      email: email.trim(),
      priority_order: Math.max(1, Number(prio || 1)),
      is_primary: prim,
      notify_on_sos: sos,
      allow_live_location: loc,
      notes: notes.trim(),
    })
  }

  return (
    <form onSubmit={submit} className="card mt-3 space-y-2.5 border-teal/30 bg-cream/60">
      <p className="text-xs font-bold uppercase text-teal-dark tracking-wider">
        {mode === 'add' ? 'Add Trusted Contact' : `Edit ${initial?.name}`}
      </p>
      {localErr && <p className="text-xs text-risk font-medium">{localErr}</p>}

      <div className="grid grid-cols-2 gap-2">
        <input className="input text-xs" placeholder="Contact Name *" value={name} onChange={e => setName(e.target.value)} required />
        <input className="input text-xs" placeholder="Relationship (e.g. Sister)" value={rel} onChange={e => setRel(e.target.value)} />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <input type="tel" className="input text-xs" placeholder="Phone (+91…)" value={phone} onChange={e => setPhone(e.target.value)} />
        <input type="email" className="input text-xs" placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} />
      </div>
      <div className="grid grid-cols-2 gap-2 items-center">
        <div>
          <label className="label">Priority Order</label>
          <input type="number" className="input text-xs" min={1} max={20} value={prio} onChange={e => setPrio(e.target.value)} />
        </div>
        <div className="space-y-1 text-xs text-navy pt-3">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={prim} onChange={e => setPrim(e.target.checked)} /> Primary Contact
          </label>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={sos} onChange={e => setSos(e.target.checked)} /> Notify on SOS
          </label>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={loc} onChange={e => setLoc(e.target.checked)} /> Allow Live Location
          </label>
        </div>
      </div>
      <input className="input text-xs" placeholder="Notes (optional)" value={notes} onChange={e => setNotes(e.target.value)} />
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className="btn-primary py-2 text-xs flex-1">
          {busy ? 'Saving…' : (mode === 'add' ? 'Add Contact' : 'Save Changes')}
        </button>
        <button type="button" onClick={onCancel} className="btn-ghost text-xs">Cancel</button>
      </div>
    </form>
  )
}
