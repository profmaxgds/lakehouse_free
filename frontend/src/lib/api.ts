export type User = {
  id: number
  username: string
  full_name?: string
  profile: string
  groups: string[]
  capabilities: string[]
  mfa_enabled: boolean
  auth_source: string
  prefs?: { theme?: string; sidebar_collapsed?: boolean; [k: string]: unknown }
}

const TOKEN_KEY = 'lake.token'

export function getToken(): string | null {
  try { return sessionStorage.getItem(TOKEN_KEY) } catch { return null }
}
export function setToken(t: string | null) {
  try { t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY) } catch { /* sem storage */ }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, msg: string) { super(msg); this.status = status }
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn }

async function request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  const headers: Record<string, string> = {}
  const tok = getToken()
  if (tok) headers.Authorization = `Bearer ${tok}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const r = await fetch(`/api${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  if (r.status === 401 && !path.startsWith('/auth/login')) {
    setToken(null)
    onUnauthorized()
  }
  if (!r.ok) {
    let msg = `HTTP ${r.status}`
    try {
      const j = await r.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch { /* corpo vazio */ }
    throw new ApiError(r.status, msg)
  }
  if (raw) return (await r.blob()) as unknown as T
  if (r.status === 204) return undefined as T
  return r.json()
}

export const api = {
  get: <T = any>(p: string) => request<T>('GET', p),
  post: <T = any>(p: string, b?: unknown) => request<T>('POST', p, b ?? {}),
  put: <T = any>(p: string, b?: unknown) => request<T>('PUT', p, b ?? {}),
  del: <T = any>(p: string) => request<T>('DELETE', p),
  download: async (p: string, body: unknown, filename: string) => {
    const blob = await request<Blob>(body === undefined ? 'GET' : 'POST', p, body, true)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  },
  upload: async <T = any>(p: string, form: FormData): Promise<T> => {
    const headers: Record<string, string> = {}
    const tok = getToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const r = await fetch(`/api${p}`, { method: 'POST', headers, body: form })
    if (!r.ok) {
      let msg = `HTTP ${r.status}`
      try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j) } catch { /* vazio */ }
      throw new ApiError(r.status, msg)
    }
    return r.json()
  },
}

export function fmtDate(v?: string | null) {
  if (!v) return '—'
  const d = new Date(v)
  return d.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
}

export function fmtNum(v: unknown) {
  if (typeof v !== 'number') return String(v ?? '—')
  return v.toLocaleString('pt-BR', { maximumFractionDigits: 2 })
}
