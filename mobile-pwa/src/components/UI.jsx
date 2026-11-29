/** Shared UI atoms */

export function Spinner({ size = 'md', className = '' }) {
  const s = { sm: 'h-4 w-4', md: 'h-8 w-8', lg: 'h-12 w-12' }[size]
  return (
    <div className={`${s} ${className} animate-spin rounded-full border-2 border-teal border-t-transparent`} />
  )
}

export function PageLoader() {
  return (
    <div className="flex items-center justify-center min-h-dvh bg-cream">
      <Spinner size="lg" />
    </div>
  )
}

export function ErrorBanner({ message, onDismiss }) {
  if (!message) return null
  return (
    <div className="mx-4 mt-3 flex items-start gap-2 rounded-xl bg-risk/10 border border-risk/20 px-4 py-3 text-sm text-risk">
      <span className="mt-0.5">⚠️</span>
      <span className="flex-1">{message}</span>
      {onDismiss && (
        <button onClick={onDismiss} className="ml-2 font-bold opacity-70 hover:opacity-100">✕</button>
      )}
    </div>
  )
}

export function EmptyState({ icon = '🔍', title, body, action }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center px-6">
      <div className="text-5xl mb-4">{icon}</div>
      <p className="font-semibold text-navy text-lg">{title}</p>
      {body && <p className="text-gray-500 text-sm mt-1">{body}</p>}
      {action && <div className="mt-5 w-48">{action}</div>}
    </div>
  )
}

export function Badge({ children, variant = 'teal' }) {
  const styles = {
    teal:    'badge-teal',
    safe:    'badge-safe',
    caution: 'badge-caution',
    risk:    'badge-risk',
    purple:  'badge-purple',
    gray:    'badge-gray',
  }
  return <span className={styles[variant] ?? 'badge-gray'}>{children}</span>
}

export function SectionTitle({ children }) {
  return <p className="section-title">{children}</p>
}

export function Divider() {
  return <hr className="border-gray-100 my-3" />
}

export function InfoBox({ children, variant = 'info' }) {
  const styles = {
    info:    'bg-teal/8 border-teal/20 text-teal-dark',
    warn:    'bg-caution/10 border-caution/20 text-amber-700',
    success: 'bg-safe/10 border-safe/20 text-safe',
    error:   'bg-risk/10 border-risk/20 text-risk',
  }
  return (
    <div className={`rounded-xl border px-4 py-3 text-sm ${styles[variant]}`}>
      {children}
    </div>
  )
}
