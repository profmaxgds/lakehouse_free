import { FormEvent, useEffect, useState } from 'react'
import type { SessionPayload } from '../App'
import { api } from '../lib/api'

export default function LoginPage({ onLogin, notice, platformName }: {
  onLogin: (r: SessionPayload) => void; notice?: string; platformName: string
}) {
  const [username, setU] = useState('')
  const [password, setP] = useState('')
  const [totp, setTotp] = useState('')
  const [needMfa, setNeedMfa] = useState(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [sso, setSso] = useState<{ enabled: boolean; label: string }>({ enabled: false, label: '' })

  useEffect(() => { api.get('/auth/oidc/enabled').then(setSso).catch(() => {}) }, [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      const r = await api.post('/auth/login', { username, password, totp: needMfa ? totp : undefined })
      if (r.mfa_required) { setNeedMfa(true); return }
      setP(''); setTotp('')
      onLogin(r)
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-wrap">
      <form className="login-card stack" onSubmit={submit}>
        <div className="brand"><div className="brand-mark"><svg width="16" height="16" viewBox="0 0 32 32"><path d="M5 23l7-12 5 7 4-5 6 10z" fill="currentColor" /></svg></div>{platformName}</div>
        {notice && !err && <div className="alert">{notice}</div>}
        {sso.enabled && <>
          <a className="btn" style={{ justifyContent: 'center', width: '100%' }} href="/api/auth/oidc/login">{sso.label}</a>
          <div className="muted small" style={{ textAlign: 'center' }}>ou com usuário local</div>
        </>}
        {!needMfa ? <>
          <label className="f"><span>Usuário</span><input autoFocus value={username} onChange={e => setU(e.target.value)} autoComplete="username" /></label>
          <label className="f"><span>Senha</span><input type="password" value={password} onChange={e => setP(e.target.value)} autoComplete="current-password" /></label>
        </> : (
          <label className="f"><span>Código do autenticador (MFA)</span><input autoFocus inputMode="numeric" autoComplete="one-time-code" value={totp} onChange={e => setTotp(e.target.value)} /></label>
        )}
        {err && <div className="alert err">{err}</div>}
        <button className="primary" style={{ width: '100%', justifyContent: 'center' }} disabled={busy}>{busy ? 'Entrando…' : 'Entrar'}</button>
      </form>
    </div>
  )
}
