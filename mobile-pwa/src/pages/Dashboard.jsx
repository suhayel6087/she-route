import { Link } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { useApi } from '../hooks/useApi'
import { api } from '../api/client'
import { PageLoader, ErrorBanner, EmptyState, Badge, SectionTitle } from '../components/UI'
import BottomNav from '../components/BottomNav'

export default function Dashboard() {
  const { user, logout } = useAuth()
  const { data: dash,   loading: dLoad, error: dErr  } = useApi(() => api.get('/api/dashboard'))
  const { data: notifs, loading: nLoad                } = useApi(() => api.get('/api/notifications', { params: { unread_only: 'true' } }))
  const { data: gstate, run: reloadGuardian           } = useApi(() => api.get('/api/guardian/state'))
  const { data: sosState                              } = useApi(() => api.get('/api/sos/state'))

  if (dLoad) return <PageLoader />

  const trips       = dash?.upcoming_trips ?? []
  const trav        = dash?.travel_overview ?? {}
  const fin         = dash?.financial_overview ?? {}
  const saf         = dash?.safety_overview ?? {}
  const unreadCount = notifs?.unread_count ?? 0
  const profile     = user?.profile ?? {}
  const activeGuard = gstate?.active_session
  const activeSos   = sosState?.active_event

  return (
    <div className="page">
      {/* Hero header */}
      <header className="bg-gradient-to-br from-navy via-navy-light to-teal/80 text-white px-4 pt-14 pb-8">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-teal-light/80 text-sm font-medium">Welcome back</p>
            <h1 className="text-2xl font-extrabold mt-0.5">{user?.full_name ?? 'Traveler'}</h1>
            <p className="text-white/60 text-xs mt-1">
              {profile.travel_style} · {profile.preferred_currency}
            </p>
          </div>
          <button
            onClick={logout}
            className="rounded-xl bg-white/10 hover:bg-white/20 text-white text-xs font-semibold px-3 py-2 transition-colors"
          >
            Sign Out
          </button>
        </div>

        {unreadCount > 0 && (
          <div className="mt-4 flex items-center gap-2 bg-caution/20 border border-caution/30 rounded-xl px-3 py-2">
            <span className="text-sm">🔔</span>
            <span className="text-sm font-medium text-caution">{unreadCount} unread notification{unreadCount > 1 ? 's' : ''}</span>
          </div>
        )}
      </header>

      <div className="page-content -mt-4">
        <ErrorBanner message={dErr} />

        {/* Quick stats */}
        <div className="grid grid-cols-3 gap-3 mt-2">
          <StatTile value={trav.total_trips ?? 0} label="Trips" color="teal" />
          <StatTile value={fin.budget_count ?? 0} label="Budgets" color="lavender" />
          <StatTile value={saf.verified_reports_count ?? 0} label="Verified" color="safe" />
        </div>

        {/* Safety Quick Actions */}
        <SectionTitle>Women's Safety Ecosystem</SectionTitle>
        <div className="grid grid-cols-3 gap-2.5">
          <Link to="/map" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">🗺️</span>
            <p className="font-bold text-xs text-navy">Map &amp; Safety</p>
          </Link>
          <Link to="/guardian" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">🛡️</span>
            <p className="font-bold text-xs text-navy">Guardian</p>
          </Link>
          <Link to="/community" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">💬</span>
            <p className="font-bold text-xs text-navy">Community</p>
          </Link>
          <Link to="/contacts" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">👥</span>
            <p className="font-bold text-xs text-navy">Contacts</p>
          </Link>
          <Link to="/safestay" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">🏨</span>
            <p className="font-bold text-xs text-navy">SafeStay</p>
          </Link>
          <Link to="/safezone" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2">
            <span className="text-xl">🚨</span>
            <p className="font-bold text-xs text-navy">SafeZone</p>
          </Link>
          <Link to="/sos" className="card card-hover flex flex-col items-center text-center gap-1 py-3 px-2 border-risk/30 col-span-3">
            <p className="font-bold text-xs text-risk">🆘 Safety Check / Discreet SOS</p>
          </Link>
        </div>

        {activeSos && (
          <Link to="/sos" className="card mt-3 border-risk bg-risk/10 flex items-center justify-between gap-2 py-3">
            <div className="min-w-0">
              <p className="font-bold text-xs text-risk">
                🚨 Active Emergency Event #{activeSos.id} ({activeSos.activation_mode})
              </p>
              <p className="text-[11px] text-gray-600">
                Activated {String(activeSos.activated_at).slice(0, 19).replace('T', ' ')} UTC · {activeSos.location_status}
              </p>
            </div>
            <span className="px-2.5 py-1 rounded-lg bg-risk text-white text-[11px] font-bold shrink-0">Open</span>
          </Link>
        )}

        {/* Active / Paused Guardian Quick Widget */}
        {activeGuard && (
          <div className="card mt-3 border-teal/30 flex items-center justify-between gap-2 py-3">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="text-sm">🛡️</span>
                <p className="font-bold text-xs text-navy truncate">{activeGuard.session_label}</p>
                <Badge variant={activeGuard.status === 'active' ? 'safe' : 'caution'}>
                  {String(activeGuard.status).toUpperCase()}
                </Badge>
              </div>
              <p className="text-[11px] text-gray-500 mt-0.5">
                {activeGuard.status === 'paused'
                  ? 'Paused — monitoring suspended'
                  : (activeGuard.progress?.is_checkin_overdue
                    ? `Overdue by ${activeGuard.progress.overdue_minutes} min`
                    : `Next check-in in ${activeGuard.progress?.checkin_due_in_minutes ?? 0} min`)}
              </p>
            </div>
            <div className="flex gap-1.5 shrink-0">
              <button
                onClick={async () => {
                  try {
                    await api.post(`/api/guardian/sessions/${activeGuard.id}/checkin`, { status: 'checked_in_safe', note: 'Dashboard quick check-in' })
                    reloadGuardian()
                  } catch { /* handled on Guardian page */ }
                }}
                className="px-2.5 py-1.5 rounded-lg bg-teal text-white text-[11px] font-semibold"
              >
                ✅ Safe
              </button>
              <Link to="/guardian" className="px-2.5 py-1.5 rounded-lg bg-navy text-white text-[11px] font-semibold">
                Open
              </Link>
            </div>
          </div>
        )}

        {/* Emergency contacts banner */}
        {profile.emergency_contact && (
          <>
            <SectionTitle>Emergency</SectionTitle>
            <div className="card flex items-center gap-3 mb-4">
              <div className="w-9 h-9 rounded-full bg-risk/10 flex items-center justify-center text-lg shrink-0">🆘</div>
              <div className="min-w-0">
                <p className="text-xs text-gray-500">Personal SOS Contact</p>
                <a href={`tel:${profile.emergency_contact}`}
                  className="font-semibold text-risk text-sm truncate block hover:underline">
                  {profile.emergency_contact}
                </a>
              </div>
              <a href={`tel:${profile.emergency_contact}`}
                className="ml-auto shrink-0 bg-risk/10 text-risk text-xs font-bold px-3 py-1.5 rounded-lg hover:bg-risk/20">
                Call
              </a>
            </div>
          </>
        )}

        {/* National helplines */}
        <SectionTitle>National Helplines (India)</SectionTitle>
        <div className="grid grid-cols-2 gap-3 mb-4">
          {[
            ['Women Helpline', '1091'],
            ['Police',         '100'],
            ['Ambulance',      '108'],
            ['CHILDLINE',      '1098'],
          ].map(([lbl, num]) => (
            <a key={num} href={`tel:${num}`}
              className="card flex items-center gap-2 hover:shadow-card-hover transition-shadow">
              <div className="w-8 h-8 rounded-lg bg-teal/10 flex items-center justify-center text-sm shrink-0">📞</div>
              <div className="min-w-0">
                <p className="text-xs text-gray-500 leading-none">{lbl}</p>
                <p className="font-bold text-navy text-sm">{num}</p>
              </div>
            </a>
          ))}
        </div>

        {/* Active trips */}
        <SectionTitle>Your Trips</SectionTitle>
        {trips.length === 0 ? (
          <EmptyState
            icon="🧳"
            title="No trips yet"
            body="Plan your first safety-aware journey."
            action={<Link to="/trips/new" className="btn-primary text-center block">Plan a Trip</Link>}
          />
        ) : (
          <div className="space-y-3 mb-4">
            {trips.slice(0, 5).map(t => (
              <Link key={t.id} to={`/trips/${t.id}`} className="list-item">
                <div className="w-10 h-10 rounded-xl bg-teal/10 flex items-center justify-center text-xl shrink-0">🗺️</div>
                <div className="flex-1 min-w-0">
                  <p className="font-semibold text-navy text-sm truncate">{t.title}</p>
                  <p className="text-xs text-gray-500 truncate">{t.origin_name} → {t.destination_name}</p>
                </div>
                <Badge variant="teal">{t.status ?? 'planned'}</Badge>
              </Link>
            ))}
            <Link to="/trips" className="block text-center text-sm font-semibold text-teal py-2 hover:underline">
              View all trips →
            </Link>
          </div>
        )}
      </div>

      <BottomNav />
    </div>
  )
}

function StatTile({ value, label, color }) {
  const colors = {
    teal:    'from-teal/10 to-teal/5 text-teal-dark',
    lavender:'from-lavender/10 to-lavender/5 text-lavender-dark',
    safe:    'from-safe/10 to-safe/5 text-safe',
  }
  return (
    <div className={`card bg-gradient-to-br ${colors[color]} text-center py-4`}>
      <p className="text-2xl font-extrabold">{value}</p>
      <p className="text-xs font-medium mt-0.5 opacity-80">{label}</p>
    </div>
  )
}
