import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Chart, { ChartKind } from '../components/Chart'
import CodeEditor, { setSqlCompletions } from '../components/CodeEditor'
import { Field, Modal, PageHead, ResultGrid, Tabs, useLoad, useToast } from '../components/ui'
import { api, fmtDate } from '../lib/api'

type Result = { columns: { name: string; type: string }[]; rows: unknown[][]; row_count: number; truncated: boolean;
  message?: string; duration_ms: number; tables: string[]; session: Record<string, string> }

const TABS_KEY = 'lake.sql.tabs'
const OLD_DRAFT_KEY = 'lake.sql.draft'

type QueryTab = {
  id: string; title: string; sql: string; saved?: any; ctx: { catalog?: string; schema?: string }
  res?: Result | null; err?: string; busy?: boolean; view?: 'grid' | 'chart'; chartKind?: ChartKind
}

const newId = () => Math.random().toString(36).slice(2, 10)
const blank = (n: number, sql = ''): QueryTab => ({ id: newId(), title: `Consulta ${n}`, sql, ctx: {} })

function loadTabs(initialSql: string | null): { tabs: QueryTab[]; active: string } {
  let tabs: QueryTab[] = []
  let active = ''
  try {
    const raw = localStorage.getItem(TABS_KEY)
    if (raw) { const j = JSON.parse(raw); tabs = j.tabs ?? []; active = j.active ?? '' }
  } catch { /* storage indisponível */ }
  if (!tabs.length) {
    const old = safeGet(OLD_DRAFT_KEY)
    tabs = [blank(1, old || 'SHOW CATALOGS')]
  }
  if (initialSql) { const t = blank(tabs.length + 1, initialSql); tabs = [...tabs, t]; active = t.id }
  if (!tabs.some(t => t.id === active)) active = tabs[0].id
  return { tabs, active }
}

export default function SqlPage() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [state, setState] = useState(() => loadTabs(params.get('q')))
  const { tabs, active } = state
  const tab = tabs.find(t => t.id === active) ?? tabs[0]
  const [side, setSide] = useState<'saved' | 'history'>('saved')
  const [saveOpen, setSaveOpen] = useState(false)
  const [renaming, setRenaming] = useState<string | null>(null)
  const saved = useLoad(() => api.get('/sql/saved'))
  const history = useLoad(() => api.get('/sql/history?limit=80'))

  useEffect(() => { api.get('/sql/autocomplete').then(setSqlCompletions).catch(() => {}) }, [])
  useEffect(() => { if (params.get('q')) setParams({}, { replace: true }) }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    // guarda as abas (sem os resultados) para reabrir do mesmo jeito
    const slim = tabs.map(({ id, title, sql, saved, ctx }) => ({ id, title, sql, saved: saved ? { id: saved.id, name: saved.name, folder: saved.folder, mine: saved.mine, shared_group_ids: saved.shared_group_ids } : undefined, ctx }))
    try { localStorage.setItem(TABS_KEY, JSON.stringify({ tabs: slim, active })) } catch { /* ignore */ }
  }, [tabs, active])

  const patch = useCallback((id: string, p: Partial<QueryTab>) =>
    setState(s => ({ ...s, tabs: s.tabs.map(t => t.id === id ? { ...t, ...p } : t) })), [])
  const openTab = (t: QueryTab) => setState(s => ({ tabs: [...s.tabs, t], active: t.id }))
  const newTab = (sql = '') => {
    const n = Math.max(0, ...tabs.map(t => Number(/^Consulta (\d+)$/.exec(t.title)?.[1] ?? 0))) + 1
    openTab(blank(n, sql))
  }
  const closeTab = (id: string) => setState(s => {
    const left = s.tabs.filter(t => t.id !== id)
    if (!left.length) { const t = blank(1); return { tabs: [t], active: t.id } }
    const idx = s.tabs.findIndex(t => t.id === id)
    return { tabs: left, active: s.active === id ? left[Math.max(0, idx - 1)].id : s.active }
  })
  const openSaved = (q: any) => {
    const exists = tabs.find(t => t.saved?.id === q.id)
    if (exists) return setState(s => ({ ...s, active: exists.id }))
    openTab({ id: newId(), title: q.name, sql: q.sql, saved: q, ctx: {} })
  }

  const run = useCallback(async (text?: string) => {
    const id = tab.id
    const q = (text ?? tab.sql).trim()
    if (!q) return
    patch(id, { busy: true, err: '' })
    try {
      const r: Result = await api.post('/sql/execute', { sql: q, catalog: tab.ctx.catalog, schema_: tab.ctx.schema })
      patch(id, { res: r, busy: false, ...(r.session && Object.keys(r.session).length ? { ctx: { ...tab.ctx, ...r.session } } : {}) })
      if (r.message && !r.columns.length) toast(r.message)
      history.reload()
    } catch (e: any) { patch(id, { err: e.message, res: null, busy: false }) }
  }, [tab, patch, toast, history])

  // Ctrl/Cmd+Alt+N: nova consulta
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === 'n') { e.preventDefault(); newTab() } }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const exportCsv = () => api.download('/sql/export', { sql: tab.sql, catalog: tab.ctx.catalog, schema_: tab.ctx.schema }, 'resultado.csv').catch(e => toast(e.message, true))
  const removeSaved = (q: any) => confirm(`Excluir a consulta salva "${q.name}"?`) && api.del(`/sql/saved/${q.id}`).then(() => {
    toast('consulta excluída'); saved.reload()
    setState(s => ({ ...s, tabs: s.tabs.map(t => t.saved?.id === q.id ? { ...t, saved: undefined } : t) }))
  }).catch(e => toast(e.message, true))
  const res = tab.res, err = tab.err, view = tab.view ?? 'grid', chartKind = tab.chartKind ?? 'bar'

  return (
    <>
      <PageHead title="Editor SQL" sub="Spark SQL sobre as tabelas Delta · Ctrl/⌘+Enter executa (ou só o trecho selecionado) · Ctrl/⌘+Alt+N nova consulta"
        actions={<button className="primary" onClick={() => newTab()}>+ Nova consulta</button>} />
      <div className="content full">
        <div className="sql-layout">
          <div className="side-list">
            <div style={{ padding: '8px 8px 0' }}><Tabs value={side} onChange={setSide} items={[['saved', 'Salvas'], ['history', 'Histórico']]} /></div>
            {side === 'saved' && (saved.data ?? []).map((q: any) => (
              <div key={q.id} className="item row-hover" onClick={() => openSaved(q)}>
                <div className="row" style={{ flexWrap: 'nowrap' }}>
                  <b style={{ flex: 1, minWidth: 0 }}>{q.folder ? `${q.folder} / ` : ''}{q.name}</b>
                  {!q.mine && <span className="badge">compartilhada</span>}
                  {q.mine && <button className="sm ghost item-tool" title="Excluir" onClick={e => { e.stopPropagation(); removeSaved(q) }}>✕</button>}
                </div>
                <span className="mono">{q.sql}</span>
              </div>
            ))}
            {side === 'saved' && !(saved.data ?? []).length && <div className="empty small">Nenhuma consulta salva.</div>}
            {side === 'history' && (history.data ?? []).map((h: any) => (
              <div key={h.id} className="item" onClick={() => newTab(h.sql)} title="Abrir numa nova aba">
                <span className={`badge ${h.status}`}>{h.status}</span> <span className="muted small">{fmtDate(h.created_at)} · {h.duration_ms} ms</span>
                <span className="mono">{h.sql}</span>
              </div>
            ))}
          </div>
          <div className="sql-main with-tabs">
            <div className="qtabs" role="tablist">
              {tabs.map(t => (
                <div key={t.id} role="tab" aria-selected={t.id === tab.id} className={`qtab ${t.id === tab.id ? 'on' : ''}`}
                  onClick={() => setState(s => ({ ...s, active: t.id }))} onDoubleClick={() => setRenaming(t.id)} title="Clique duas vezes para renomear">
                  {t.busy && <span className="spin" />}
                  {renaming === t.id
                    ? <input autoFocus defaultValue={t.title} onBlur={e => { patch(t.id, { title: e.target.value.trim() || t.title }); setRenaming(null) }}
                        onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); if (e.key === 'Escape') setRenaming(null) }} />
                    : <span className="qtab-title">{t.saved ? '★ ' : ''}{t.title}</span>}
                  <button className="qtab-x" aria-label={`Fechar ${t.title}`} onClick={e => { e.stopPropagation(); closeTab(t.id) }}>×</button>
                </div>
              ))}
              <button className="qtab-add" title="Nova consulta (Ctrl/⌘+Alt+N)" aria-label="Nova consulta" onClick={() => newTab()}>+</button>
            </div>
            <div className="sql-toolbar">
              <button className="primary" onClick={() => run()} disabled={tab.busy}>{tab.busy ? 'Executando…' : '▶ Executar'}</button>
              <button onClick={() => setSaveOpen(true)}>{tab.saved?.mine ? 'Salvar' : 'Salvar como…'}</button>
              <span className="muted small">Contexto: <b>{tab.ctx.catalog ?? '—'}</b>{tab.ctx.schema ? `.${tab.ctx.schema}` : ''} <span title="use USE catalogo.schema">ⓘ</span></span>
              <div style={{ flex: 1 }} />
              {tab.saved && <span className="muted small">salva como <b>{tab.saved.name}</b>{!tab.saved.mine && ' (compartilhada: salvar cria uma cópia sua)'}</span>}
            </div>
            <div style={{ minHeight: 0, background: 'var(--panel)' }}>
              <CodeEditor key={tab.id} autoFocus value={tab.sql} onChange={v => patch(tab.id, { sql: v })} onRun={run} />
            </div>
            <div className="sql-results">
              <div className="sql-results-head">
                {res && <>
                  <span><b>{res.row_count}</b> linha(s){res.truncated && ' (limitado)'} · {res.duration_ms} ms</span>
                  {res.tables.length > 0 && <span className="muted">tabelas: {res.tables.join(', ')}</span>}
                </>}
                <div style={{ flex: 1 }} />
                {res && res.columns.length > 0 && <>
                  <button className={`sm ${view === 'grid' ? 'primary' : ''}`} onClick={() => patch(tab.id, { view: 'grid' })}>Tabela</button>
                  <button className={`sm ${view === 'chart' ? 'primary' : ''}`} onClick={() => patch(tab.id, { view: 'chart' })}>Gráfico</button>
                  {view === 'chart' && <select style={{ width: 120 }} value={chartKind} onChange={e => patch(tab.id, { chartKind: e.target.value as ChartKind })}>
                    {['bar', 'hbar', 'line', 'area', 'stacked', 'pie'].map(k => <option key={k}>{k}</option>)}</select>}
                  <button className="sm" onClick={exportCsv}>Exportar CSV</button>
                </>}
              </div>
              <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }}>
                {err && <div className="alert err" style={{ margin: 12, whiteSpace: 'pre-wrap' }}>{err}</div>}
                {res && !err && (res.columns.length
                  ? view === 'grid' ? <ResultGrid columns={res.columns} rows={res.rows} /> : <div style={{ height: '100%', padding: 12 }}><Chart kind={chartKind} columns={res.columns} rows={res.rows} /></div>
                  : <div className="empty">{res.message ?? 'Comando executado.'}</div>)}
                {!res && !err && <div className="empty">Escreva uma consulta e execute. Exemplos: <code>SHOW CATALOGS</code>, <code>SHOW TABLES IN seguranca.gold</code>, <code>GRANT SELECT ON SCHEMA seguranca.gold TO analistas</code></div>}
              </div>
            </div>
          </div>
        </div>
      </div>
      {saveOpen && <SaveModal sql={tab.sql} current={tab.saved} onClose={() => setSaveOpen(false)}
        onSaved={q => { patch(tab.id, { saved: q, title: q.name }); saved.reload(); setSaveOpen(false) }} />}
    </>
  )
}

function SaveModal({ sql, current, onClose, onSaved }: { sql: string; current: any; onClose: () => void; onSaved: (q: any) => void }) {
  const toast = useToast()
  const groups = useLoad(() => api.get('/admin/groups'))
  const [v, setV] = useState({ name: current?.mine ? current.name : (current?.name ? `${current.name} (cópia)` : ''), folder: current?.mine ? current.folder ?? '' : '',
    shared_group_ids: current?.mine ? current.shared_group_ids ?? [] : [] as number[] })
  const save = async () => {
    try {
      const qid = current?.mine ? `?qid=${current.id}` : ''
      const r = await api.post(`/sql/saved${qid}`, { ...v, sql })
      toast('consulta salva')
      onSaved({ ...v, sql, id: r.id, mine: true })
    } catch (e: any) { toast(e.message, true) }
  }
  return (
    <Modal title="Salvar consulta" onClose={onClose} footer={<><button onClick={onClose}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
      <div className="stack">
        <Field label="Nome"><input value={v.name} onChange={e => setV({ ...v, name: e.target.value })} /></Field>
        <Field label="Pasta"><input value={v.folder} onChange={e => setV({ ...v, folder: e.target.value })} /></Field>
        <Field label="Compartilhar com grupos">
          <div className="row">{(groups.data ?? []).map((g: any) => {
            const on = v.shared_group_ids.includes(g.id)
            return <button key={g.id} className={`sm ${on ? 'primary' : ''}`} onClick={() => setV({ ...v, shared_group_ids: on ? v.shared_group_ids.filter((x: number) => x !== g.id) : [...v.shared_group_ids, g.id] })}>{g.name}</button>
          })}</div>
        </Field>
      </div>
    </Modal>
  )
}

function safeGet(k: string) { try { return localStorage.getItem(k) } catch { return null } }
function safeSet(k: string, v: string) { try { localStorage.setItem(k, v) } catch { /* ignore */ } }
