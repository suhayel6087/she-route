import { useState, useCallback, useRef, useEffect } from 'react'
import { ApiError } from '../api/client'

/**
 * useApi — lightweight hook for data-fetching inside components.
 *
 * Usage:
 *   const { data, loading, error, run } = useApi(apiFn, [deps])
 *
 * - Calls apiFn() on mount if autoRun = true (default).
 * - Cancels in-flight requests on unmount.
 * - Returns { data, loading, error, run, reset }.
 */
export function useApi(apiFn, { autoRun = true, deps = [] } = {}) {
  const [data, setData]       = useState(null)
  const [loading, setLoading] = useState(autoRun)
  const [error, setError]     = useState('')
  const abortRef              = useRef(null)

  const run = useCallback(async (...args) => {
    abortRef.current?.abort()
    abortRef.current = new AbortController()
    setLoading(true)
    setError('')
    try {
      const result = await apiFn(...args, { signal: abortRef.current.signal })
      setData(result)
      return result
    } catch (err) {
      if (err.name === 'AbortError') return
      setError(err instanceof ApiError ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    if (autoRun) run()
    return () => abortRef.current?.abort()
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run])

  const reset = useCallback(() => { setData(null); setError('') }, [])

  return { data, loading, error, run, reset }
}
