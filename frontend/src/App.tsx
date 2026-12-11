import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { HashRouter, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Icons } from './components/icons'
import { api, getToken, setToken, setUnauthorizedHandler, User } from './lib/api'
import { applyTheme, AUTO, savedTheme, saveThemeLocal } from './lib/themes'
import RequiredStep from './pages/RequiredStep'
import AccessPage from './pages/Access'
import AuditPage from './pages/Audit'
import CatalogPage from './pages/Catalog'
import ConnectorsPage from './pages/Connectors'
import DashboardsPage from './pages/Dashboards'
import LoginPage from './pages/Login'
import ManualPage from './pages/Manual'
import NotebooksPage from './pages/Notebooks'
import OverviewPage from './pages/Overview'
import PipelinesPage from './pages/Pipelines'
import SettingsPage from './pages/Settings'
import SqlPage from './pages/Sql'
import StoragePage from './pages/Storage'
import VaultsPage from './pages/Vaults'
import VolumesPage from './pages/Volumes'
import PerformancePage from './pages/Performance'
import IngestionsPage from './pages/Ingestions'

type AuthCtx = { user: User; can: (cap: string) => boolean; logout: (reason?: string) => void; theme: string; setTheme: (id: string) => void }
const Ctx = createContext<AuthCtx>(null as unknown as AuthCtx)
export const useAuth = () => useContext(Ctx)

const NAV: { group: string; items: { to: string; label: string; icon: keyof typeof Icons; cap?: string }[] }[] = [
  { group: 'Dados', items: [
    { to: '/', label: 'Visão geral', icon: 'home' },
    { to: '/catalogo', label: 'Catálogo', icon: 'catalog' },
    { to: '/volumes', label: 'Volumes', icon: 'box' },
    { to: '/sql', label: 'Editor SQL', icon: 'sql', cap: 'sql_read' },
    { to: '/notebooks', label: 'Notebooks', icon: 'notebook', cap: 'notebooks' },
    { to: '/paineis', label: 'Painéis', icon: 'chart', cap: 'dashboards_view' },
  ] },
  { group: 'Ingestão', items: [
    { to: '/conectores', label: 'Conectores de API', icon: 'plug', cap: 'run_connectors' },
    { to: '/bancos', label: 'Bancos de dados', icon: 'db', cap: 'run_connectors' },
    { to: '/arquivos', label: 'Arquivos e eventos', icon: 'files', cap: 'run_connectors' },
    { to: '/pipelines', label: 'Pipelines', icon: 'flow', cap: 'sql_read' },
    { to: '/ingestoes', label: 'Execuções', icon: 'activity', cap: 'run_connectors' },
  ] },
  { group: 'Administração', items: [
    { to: '/cofres', label: 'Cofres e credenciais', icon: 'vault', cap: 'manage_credentials' },
    { to: '/storage', label: 'Storage', icon: 'storage', cap: 'manage_storage' },
    { to: '/desempenho', label: 'Desempenho', icon: 'gauge', cap: 'sql_read' },
    { to: '/acessos', label: 'Acessos', icon: 'users' },
    { to: '/auditoria', label: 'Auditoria', icon: 'audit', cap: 'audit_read' },
    { to: '/configuracoes', label: 'Configurações', icon: 'settings' },
  ] },
  { group: 'Ajuda', items: [
    { to: '/manual', label: 'Manual', icon: 'book' },
  ] },
]

export type SessionPayload = { access_token: string; user: User; idle_minutes?: number; mfa_setup_required?: boolean; password_change_required?: boolean }

const IDLE_KEY = 'lake.idle'
const COLLAPSE_KEY = 'lake.sidebar'
function local(k: string) { try { return localStorage.getItem(k) } catch { return null } }
function setLocal(k: string, v: string) { try { localStorage.setItem(k, v) } catch { /* sem storage */ } }

function Shell({ user, onLogout, theme, setTheme, platformName }: {
  user: User; onLogout: (reason?: string) => void; theme: string; setTheme: (id: string) => void; platformName: string
}) {
  const can = (c: string) => user.capabilities.includes(c)
  const nav = useNavigate()
  const loc = useLocation()
  const [collapsed, setCollapsed] = useState<boolean>(() => user.prefs?.sidebar_collapsed ?? local(COLLAPSE_KEY) === '1')
  const toggle = useCallback(() => setCollapsed(c => {
    const n = !c
    setLocal(COLLAPSE_KEY, n ? '1' : '0')
    api.put('/auth/prefs', { sidebar_collapsed: n }).catch(() => {})
    setTimeout(() => window.dispatchEvent(new Event('resize')), 200)  // gráficos e editor se ajustam à nova largura
    return n
  }), [])

  // atalho: Ctrl+B (Cmd+B no Mac) recolhe/expande o menu
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'b') {
        const tag = (e.target as HTMLElement)?.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.closest?.('.monaco-editor')) return
        e.preventDefault(); toggle()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle])

  // sessão: renova enquanto a pessoa usa; encerra após o tempo de inatividade configurado
  const lastActivity = useRef(Date.now())
  useEffect(() => {
    const mark = () => { lastActivity.current = Date.now() }
    const evs = ['mousedown', 'keydown', 'wheel', 'touchstart']
    evs.forEach(e => window.addEventListener(e, mark, { passive: true }))
    const t = setInterval(() => {
      const idle = Number(sessionStorage.getItem(IDLE_KEY) || 30)
      const idleMs = Date.now() - lastActivity.current
      if (idle > 0 && idleMs > idle * 60_000) { onLogout('Sessão encerrada por inatividade.'); return }
      if (idleMs < 5 * 60_000) {
        api.post<SessionPayload>('/auth/refresh').then(r => {
          setToken(r.access_token)
          if (r.idle_minutes !== undefined) sessionStorage.setItem(IDLE_KEY, String(r.idle_minutes))
        }).catch(e => { if (e.status === 401) onLogout(e.message) })
      }
    }, 60_000 * 4)
    return () => { clearInterval(t); evs.forEach(e => window.removeEventListener(e, mark)) }
  }, [onLogout])

  const full = ['/catalogo', '/sql', '/notebooks', '/manual'].some(p => loc.pathname.startsWith(p))
  const initials = (user.full_name || user.username).split(/[\s.]+/).filter(Boolean).slice(0, 2).map(x => x[0]?.toUpperCase()).join('')
  return (
    <Ctx.Provider value={{ user, can, logout: onLogout, theme, setTheme }}>
      <div className={`shell ${collapsed ? 'collapsed' : ''}`}>
        <aside className="side" aria-label="Menu principal">
          <div className="brand">
            <div className="brand-mark" title={platformName}><svg width="16" height="16" viewBox="0 0 32 32"><path d="M5 23l7-12 5 7 4-5 6 10z" fill="currentColor" /></svg></div>
            <span className="brand-name">{platformName}</span>
            <button className="side-toggle" onClick={toggle} title={collapsed ? 'Expandir menu (Ctrl+B)' : 'Recolher menu (Ctrl+B)'}
              aria-label={collapsed ? 'Expandir menu' : 'Recolher menu'} aria-expanded={!collapsed}>
              {collapsed ? <Icons.panelOpen /> : <Icons.panelClose />}
            </button>
          </div>
          {NAV.map(g => {
            const items = g.items.filter(i => !i.cap || can(i.cap))
            if (!items.length) return null
            return (
              <div key={g.group}>
                <div className="nav-group">{g.group}</div>
                <nav className="nav">
                  {items.map(i => {
                    const I = Icons[i.icon]
                    return <NavLink key={i.to} to={i.to} end={i.to === '/'} title={collapsed ? i.label : undefined} aria-label={i.label}>
                      <I /><span className="nav-label">{i.label}</span></NavLink>
                  })}
                </nav>
              </div>
            )
          })}
          <div className="side-foot">
            {collapsed && <div className="avatar" title={`${user.full_name || user.username} (${user.profile})`}>{initials}</div>}
            <div className="who"><b>{user.full_name || user.username}</b><span>{user.profile}</span></div>
            <div style={{ marginTop: 8 }}><button className="sm" title="Sair" onClick={() => { onLogout(); nav('/') }}><Icons.logout /><span className="sair-label">Sair</span></button></div>
          </div>
        </aside>
        <main className="main" style={full ? { overflow: 'hidden' } : undefined}>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/catalogo/*" element={<CatalogPage />} />
            <Route path="/sql" element={<SqlPage />} />
            <Route path="/notebooks" element={<NotebooksPage />} />
            <Route path="/paineis/*" element={<DashboardsPage />} />
            <Route path="/conectores" element={<ConnectorsPage kind="http" />} />
            <Route path="/bancos" element={<ConnectorsPage kind="jdbc" />} />
            <Route path="/arquivos" element={<ConnectorsPage kind="files" />} />
            <Route path="/pipelines/*" element={<PipelinesPage />} />
            <Route path="/ingestoes" element={<IngestionsPage />} />
            <Route path="/cofres" element={<VaultsPage />} />
            <Route path="/storage" element={<StoragePage />} />
            <Route path="/volumes" element={<VolumesPage />} />
            <Route path="/desempenho" element={<PerformancePage />} />
            <Route path="/acessos" element={<AccessPage />} />
            <Route path="/auditoria" element={<AuditPage />} />
            <Route path="/configuracoes" element={<SettingsPage />} />
            <Route path="/manual" element={<ManualPage />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </main>
      </div>
    </Ctx.Provider>
  )
}

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [restricted, setRestricted] = useState<'mfa_setup' | 'password_change' | null>(null)
  const [ready, setReady] = useState(false)
  const [notice, setNotice] = useState('')
  const [appearance, setAppearance] = useState<{ platform_name: string; default_theme: string }>({ platform_name: 'Lakehouse', default_theme: 'azul-claro' })
  const [theme, setThemeState] = useState<string>(() => savedTheme() || AUTO)

  useEffect(() => { applyTheme(theme) }, [theme])
  useEffect(() => {
    // "Automático" acompanha o claro/escuro do sistema operacional
    const mq = window.matchMedia?.('(prefers-color-scheme: dark)')
    const on = () => theme === AUTO && applyTheme(AUTO)
    mq?.addEventListener?.('change', on)
    return () => mq?.removeEventListener?.('change', on)
  }, [theme])

  const setTheme = useCallback((id: string) => {
    setThemeState(id)
    saveThemeLocal(id)
    if (getToken()) api.put('/auth/prefs', { theme: id }).catch(() => {})
  }, [])

  const accept = useCallback((r: SessionPayload) => {
    setToken(r.access_token)
    sessionStorage.setItem(IDLE_KEY, String(r.idle_minutes ?? 30))
    setRestricted(r.mfa_setup_required ? 'mfa_setup' : r.password_change_required ? 'password_change' : null)
    if (r.user.prefs?.theme) { setThemeState(r.user.prefs.theme); saveThemeLocal(r.user.prefs.theme) }
    setUser(r.user)
  }, [])

  const logout = useCallback((reason?: string) => {
    api.post('/auth/logout').catch(() => {})
    setToken(null); setUser(null); setRestricted(null)
    if (reason) setNotice(reason)
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(() => { setUser(null); setRestricted(null) })
    api.get('/public/appearance').then(a => {
      setAppearance(a)
      if (!savedTheme() && a.default_theme) setThemeState(a.default_theme)
      document.title = a.platform_name || 'Lakehouse'
    }).catch(() => {})
    const hash = window.location.hash
    const code = /[#&?]code=([^&]+)/.exec(hash)
    const ssoErr = /[#&?]sso_error=([^&]+)/.exec(hash)
    if (ssoErr) {
      setNotice(ssoErr[1] === 'usuario_desativado' ? 'Seu usuário está desativado na plataforma.' : `Falha no login Microsoft: ${decodeURIComponent(ssoErr[1])}`)
      history.replaceState(null, '', window.location.pathname + '#/')
    }
    if (hash.startsWith('#/sso') && code) {
      // troca o código de uso único pela sessão e limpa a URL (nada sensível fica no histórico)
      history.replaceState(null, '', window.location.pathname + '#/')
      api.post<SessionPayload>('/auth/oidc/exchange', { code: decodeURIComponent(code[1]) })
        .then(accept).catch(e => setNotice(e.message)).finally(() => setReady(true))
      return
    }
    if (getToken()) api.get<User>('/auth/me').then(u => {
      setUser(u)
      if (u.prefs?.theme) { setThemeState(u.prefs.theme); saveThemeLocal(u.prefs.theme) }
    }).catch(e => {
      // sessão restrita (troca de senha / MFA pendente) não acessa as telas: volta ao login
      setToken(null); if (e.status === 403) setNotice(e.message)
    }).finally(() => setReady(true))
    else setReady(true)
  }, [accept])

  if (!ready) return null
  return (
    <HashRouter>
      {user && restricted ? <RequiredStep step={restricted} user={user} onDone={accept} onCancel={() => logout()} />
        : user ? <Shell user={user} onLogout={logout} theme={theme} setTheme={setTheme} platformName={appearance.platform_name} />
          : <LoginPage onLogin={accept} notice={notice} platformName={appearance.platform_name} />}
    </HashRouter>
  )
}
