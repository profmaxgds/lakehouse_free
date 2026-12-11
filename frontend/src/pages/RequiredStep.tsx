import { FormEvent, useEffect, useState } from 'react'
import type { SessionPayload } from '../App'
import { api, User } from '../lib/api'

/** Etapa obrigatória antes de usar a plataforma: trocar a senha (definida pelo administrador ou vencida)
 *  ou cadastrar o MFA (quando a política exige). O servidor só libera as outras telas depois disso. */
export default function RequiredStep({ step, user, onDone, onCancel }: {
  step: 'mfa_setup' | 'password_change'; user: User; onDone: (r: SessionPayload) => void; onCancel: () => void
}) {
  return (
    <div className="login-wrap">
      <div className="login-card stack" style={{ width: 440 }}>
        {step === 'password_change' ? <PasswordStep user={user} onDone={onDone} /> : <MfaStep onDone={onDone} />}
        <button className="ghost sm" type="button" onClick={onCancel}>Sair</button>
      </div>
    </div>
  )
}

function PasswordStep({ user, onDone }: { user: User; onDone: (r: SessionPayload) => void }) {
  const [cur, setCur] = useState('')
  const [n1, setN1] = useState('')
  const [n2, setN2] = useState('')
  const [err, setErr] = useState('')
  const [pol, setPol] = useState<{ min_length: number; require_symbol: boolean }>({ min_length: 12, require_symbol: true })
  useEffect(() => { api.get('/auth/password-policy').then(setPol).catch(() => {}) }, [])
  const rules = [
    [n1.length >= pol.min_length, `${pol.min_length} caracteres ou mais`],
    [/[A-Z]/.test(n1) && /[a-z]/.test(n1), 'letras maiúsculas e minúsculas'],
    [/\d/.test(n1), 'um número'],
    ...(pol.require_symbol ? [[/[^A-Za-z0-9]/.test(n1), 'um símbolo (! @ # $ % …)']] : []),
    [!n1.toLowerCase().includes(user.username.split('@')[0].toLowerCase()), 'sem o nome de usuário'],
    [n1.length > 0 && n1 === n2, 'confirmação igual'],
  ] as [boolean, string][]
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr('')
    try { onDone(await api.post('/auth/change-password', { current: cur, new: n1 })) } catch (e: any) { setErr(e.message) }
  }
  return (
    <form className="stack" onSubmit={submit}>
      <h2 style={{ margin: 0 }}>Troque sua senha</h2>
      <p className="muted small" style={{ margin: 0 }}>Sua senha foi definida por um administrador ou venceu. Escolha uma nova para continuar.</p>
      <label className="f"><span>Senha atual</span><input type="password" autoFocus autoComplete="current-password" value={cur} onChange={e => setCur(e.target.value)} /></label>
      <label className="f"><span>Nova senha</span><input type="password" autoComplete="new-password" value={n1} onChange={e => setN1(e.target.value)} /></label>
      <label className="f"><span>Confirme a nova senha</span><input type="password" autoComplete="new-password" value={n2} onChange={e => setN2(e.target.value)} /></label>
      <ul className="small" style={{ margin: 0, paddingLeft: 0, listStyle: 'none' }}>
        {rules.map(([ok, t]) => <li key={t} style={{ color: ok ? 'var(--ok)' : 'var(--ink-3)' }}>{ok ? '✓' : '•'} {t}</li>)}
      </ul>
      {err && <div className="alert err">{err}</div>}
      <button className="primary" style={{ justifyContent: 'center' }} disabled={!rules.every(r => r[0]) || !cur}>Salvar e continuar</button>
    </form>
  )
}

function MfaStep({ onDone }: { onDone: (r: SessionPayload) => void }) {
  const [mfa, setMfa] = useState<{ secret: string; otpauth_uri: string } | null>(null)
  const [code, setCode] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { api.post('/auth/mfa/setup').then(setMfa).catch(e => setErr(e.message)) }, [])
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr('')
    try { onDone(await api.post('/auth/mfa/enable', { code: code.trim() })) } catch (e: any) { setErr(e.message) }
  }
  return (
    <form className="stack" onSubmit={submit}>
      <h2 style={{ margin: 0 }}>Cadastre a autenticação em dois fatores</h2>
      <p className="muted small" style={{ margin: 0 }}>A política da plataforma exige MFA para a sua conta. No Microsoft Authenticator (ou similar), adicione uma conta pela chave abaixo e digite o código gerado.</p>
      {mfa && <>
        <div className="card soft"><div className="small muted">Chave</div><div className="mono" style={{ wordBreak: 'break-all', fontSize: 15 }}>{mfa.secret.match(/.{1,4}/g)?.join(' ')}</div></div>
        <a className="small" href={mfa.otpauth_uri}>Abrir no aplicativo autenticador (no celular)</a>
      </>}
      <label className="f"><span>Código de 6 dígitos</span><input inputMode="numeric" autoComplete="one-time-code" autoFocus value={code} onChange={e => setCode(e.target.value)} /></label>
      {err && <div className="alert err">{err}</div>}
      <button className="primary" style={{ justifyContent: 'center' }} disabled={code.trim().length < 6}>Ativar e continuar</button>
    </form>
  )
}
