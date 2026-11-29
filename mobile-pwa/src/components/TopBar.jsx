import { useNavigate } from 'react-router-dom'

export default function TopBar({ title, subtitle, back, action }) {
  const navigate = useNavigate()
  return (
    <header className="sticky top-0 z-40 bg-navy text-white px-4 pt-safe-top pb-3 flex items-center gap-3 shadow-md">
      {back && (
        <button
          onClick={() => navigate(-1)}
          className="p-1.5 -ml-1.5 rounded-lg hover:bg-white/10 transition-colors"
        >
          <svg className="w-5 h-5" fill="none" stroke="currentColor" strokeWidth={2.5} viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 19.5L8.25 12l7.5-7.5" />
          </svg>
        </button>
      )}
      <div className="flex-1 min-w-0">
        <h1 className="text-base font-bold leading-tight truncate">{title}</h1>
        {subtitle && <p className="text-xs text-teal-light/80 mt-0.5 truncate">{subtitle}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </header>
  )
}
