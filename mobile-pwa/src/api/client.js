/**
 * SHE-Route API client
 * - Wraps fetch with Bearer auth header
 * - Unwraps { ok, data } / { ok, error } envelope
 * - On 401: clears stored token and reloads to trigger login
 * - Never caches auth responses or sensitive data
 */

const BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const TOKEN_KEY = 'she_route_token'

export const tokenStore = {
  get: ()         => localStorage.getItem(TOKEN_KEY) ?? '',
  set: (t)        => localStorage.setItem(TOKEN_KEY, t),
  clear: ()       => localStorage.removeItem(TOKEN_KEY),
}

class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
    this.name = 'ApiError'
  }
}

async function request(method, path, { body, params, signal } = {}) {
  let url = `${BASE_URL}${path}`
  if (params) {
    const qs = new URLSearchParams(
      Object.fromEntries(Object.entries(params).filter(([, v]) => v != null))
    )
    if ([...qs].length) url += `?${qs}`
  }

  const headers = { 'Content-Type': 'application/json' }
  const token = tokenStore.get()
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  })

  // Handle non-JSON / network errors
  let payload
  try {
    payload = await res.json()
  } catch {
    throw new ApiError(`Server returned non-JSON response (HTTP ${res.status})`, res.status)
  }

  // 401 → session expired; clear token and trigger full reload to login
  if (res.status === 401 && path !== '/api/auth/login' && path !== '/api/auth/register') {
    tokenStore.clear()
    window.location.href = '/login'
    return null
  }

  if (!res.ok || !payload.ok) {
    throw new ApiError(payload.error ?? `Request failed (HTTP ${res.status})`, res.status)
  }

  return payload.data
}

export const api = {
  get:    (path, { params, signal } = {})   => request('GET',    path, { params, signal }),
  post:   (path, body, { signal } = {})     => request('POST',   path, { body, signal }),
  put:    (path, body, { signal } = {})     => request('PUT',    path, { body, signal }),
  patch:  (path, body, { signal } = {})     => request('PATCH',  path, { body, signal }),
  delete: (path, { signal } = {})           => request('DELETE', path, { signal }),
}

export { ApiError }
