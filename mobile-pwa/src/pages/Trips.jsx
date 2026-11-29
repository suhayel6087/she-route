import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { PageLoader, ErrorBanner, EmptyState, Badge, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const STATUS_BADGE = {
  planned:    'teal',
  active:     'safe',
  completed:  'gray',
  cancelled:  'risk',
}

export default function Trips() {
  const { data: trips, loading, error, run } = useApi(() => api.get('/api/trips'))

  if (loading) return <PageLoader />

  return (
    <div className="page">
      <TopBar
        title="My Trips"
        subtitle={`${trips?.length ?? 0} saved trips`}
        action={
          <Link to="/trips/new"
            className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors">
            + New
          </Link>
        }
      />
      <div className="page-content">
        <ErrorBanner message={error} />
        {!trips?.length ? (
          <EmptyState
            icon="🧳"
            title="No trips planned yet"
            body="Start by creating your first trip to generate safety-aware itineraries."
            action={<Link to="/trips/new" className="btn-primary block text-center">Plan a Trip</Link>}
          />
        ) : (
          <div className="space-y-3 mt-3">
            {trips.map(t => (
              <Link key={t.id} to={`/trips/${t.id}`} className="list-item">
                <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-teal/10 to-lavender/10 flex items-center justify-center text-2xl shrink-0">
                  🗺️
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-semibold text-navy text-sm truncate">{t.title}</p>
                  <p className="text-xs text-gray-500 mt-0.5 truncate">
                    {t.origin_name} → {t.destination_name}
                  </p>
                  <p className="text-xs text-gray-400 mt-0.5">
                    {t.departure_date ?? 'Date TBD'} · {t.num_days ?? '?'} days · {t.preferred_currency ?? 'INR'} {t.available_budget ?? '—'}
                  </p>
                </div>
                <div className="flex flex-col items-end gap-1 shrink-0">
                  <Badge variant={STATUS_BADGE[t.status] ?? 'teal'}>{t.status ?? 'planned'}</Badge>
                  <ChevronRight />
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function ChevronRight() {
  return (
    <svg className="w-4 h-4 text-gray-300" fill="none" stroke="currentColor" strokeWidth={2.5} viewBox="0 0 24 24">
      <path strokeLinecap="round" strokeLinejoin="round" d="M8.25 4.5l7.5 7.5-7.5 7.5" />
    </svg>
  )
}
