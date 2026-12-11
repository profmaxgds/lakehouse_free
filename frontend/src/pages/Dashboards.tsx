import { useCallback, useEffect, useMemo, useState } from 'react'
import { Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { useAuth } from '../App'
import Chart, { ChartKind, Kpi } from '../components/Chart'
import CodeEditor from '../components/CodeEditor'
import { Field, Modal, MultiSelect, PageHead, ResultGrid, Tabs, useLoad, useToast, When } from '../components/ui'
import { api } from '../lib/api'

const TYPES: [ChartKind, string][] = [['kpi', 'Número (KPI)'], ['line', 'Linha'], ['area', 'Área'], ['bar', 'Barras'], ['hbar', 'Barras horizontais'],
  ['stacked', 'Barras empilhadas'], ['pie', 'Rosca'], ['gauge', 'Medidor'], ['heatmap', 'Mapa de calor'], ['table', 'Tabela'], ['text', 'Texto']]

export default function DashboardsPage() {
  return (
    <Routes>
      <Route index element={<DashboardList />} />
      <Route path=":id" element={<DashboardView />} />
    </Routes>
  )
}

function DashboardList() {
  const { can } = useAuth()
  const toast = useToast()
  const nav = useNavigate()
  const [tab, setTab] = useState<'dash' | 'metrics' | 'alerts'>('dash')
  const { data, reload } = useLoad(() => api.get('/dashboards'))
  const create = async () => {
    const name = prompt('Nome do painel')
    if (!name) return
    try { const r = await api.post('/dashboards', { name, widgets: [], filters: [] }); nav(`/paineis/${r.id}`) } catch (e: any) { toast(e.message, true) }
  }
  return (
    <>
      <PageHead title="Painéis" sub="Indicadores sobre as tabelas gold · as permissões de quem vê valem em cada gráfico"
        actions={<><Tabs value={tab} onChange={setTab} items={[['dash', 'Painéis'], ['metrics', 'Métricas'], ['alerts', 'Alertas']]} />
          {tab === 'dash' && can('dashboards_edit') && <button className="primary" onClick={create}>Novo painel</button>}</>} />
      <div className="content">
        {tab === 'dash' && <div className="grid g3">
          {(data ?? []).map((d: any) => (
            <div key={d.id} className="card" style={{ cursor: 'pointer' }} onClick={() => nav(`/paineis/${d.id}`)}>
              <h2 style={{ marginBottom: 4 }}>{d.name}</h2>
              <div className="muted small">{d.description || 'Sem descrição'}</div>
              <div className="muted small" style={{ marginTop: 10 }}>{d.widgets} widget(s) · atualizado <When v={d.updated_at} /></div>
              {can('dashboards_edit') && <button className="sm danger" style={{ marginTop: 10 }} onClick={e => { e.stopPropagation(); confirm('Remover painel?') && api.del(`/dashboards/${d.id}`).then(reload) }}>Remover</button>}
            </div>
          ))}
          {!(data ?? []).length && <div className="card empty">Nenhum painel. Crie o primeiro e adicione widgets com SQL ou métricas.</div>}
        </div>}
        {tab === 'metrics' && <Metrics />}
        {tab === 'alerts' && <Alerts />}
      </div>
    </>
  )
}

/* ------------------------------------------------------------------------ painel */
function DashboardView() {
  const { id } = useParams()
  const toast = useToast()
  const nav = useNavigate()
  const { data: d, reload, setData } = useLoad(() => api.get(`/dashboards/${id}`), [id])
  const metrics = useLoad(() => api.get('/metrics'))
  const groups = useLoad(() => api.get('/admin/groups'))
  const [editing, setEditing] = useState(false)
  const [widgetEdit, setWidgetEdit] = useState<any>(null)
  const [settings, setSettings] = useState(false)
  const [params, setParams] = useState<Record<string, string>>({})
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => { if (d) setParams(Object.fromEntries((d.filters ?? []).map((f: any) => [f.name, f.default ?? '']))) }, [d?.id]) // eslint-disable-line

  if (!d) return null
  const persist = async (next: any) => {
    try {
      await api.post(`/dashboards?did=${d.id}`, { name: next.name, description: next.description, widgets: next.widgets, filters: next.filters, shared_group_ids: next.shared_group_ids })
      setData({ ...next, version: d.version + 1 }); toast('painel salvo')
    } catch (e: any) { toast(e.message, true) }
  }
  const saveWidget = (w: any) => {
    const widgets = w.__new ? [...d.widgets, { ...w, __new: undefined, id: `w${Date.now()}` }] : d.widgets.map((x: any) => x.id === w.id ? w : x)
    persist({ ...d, widgets }); setWidgetEdit(null)
  }
  const removeWidget = (wid: string) => persist({ ...d, widgets: d.widgets.filter((w: any) => w.id !== wid) })
  const nextY = Math.max(0, ...d.widgets.map((w: any) => (w.y ?? 0) + (w.h ?? 3)))

  return (
    <>
      <PageHead title={d.name} sub={d.description} actions={<>
        <button onClick={() => nav('/paineis')}>← Painéis</button>
        <button onClick={() => setRefreshKey(k => k + 1)}>Atualizar</button>
        {d.can_edit && <button className={editing ? 'primary' : ''} onClick={() => setEditing(!editing)}>{editing ? 'Concluir edição' : 'Editar'}</button>}
        {d.can_edit && editing && <>
          <button onClick={() => setWidgetEdit({ __new: true, type: 'kpi', title: 'Novo indicador', sql: 'SELECT count(*) AS value FROM catalogo.gold.tabela', x: 0, y: nextY, w: 3, h: 2, options: {} })}>+ Widget</button>
          <button onClick={() => setSettings(true)}>Filtros e compartilhamento</button></>}
      </>} />
      <div className="content">
        {(d.filters ?? []).length > 0 && <div className="card row" style={{ marginBottom: 14 }}>
          {d.filters.map((f: any) => (
            <label key={f.name} className="f" style={{ minWidth: 180 }}><span>{f.label || f.name}</span>
              <input value={params[f.name] ?? ''} onChange={e => setParams({ ...params, [f.name]: e.target.value })} /></label>
          ))}
          <button className="primary" style={{ alignSelf: 'flex-end' }} onClick={() => setRefreshKey(k => k + 1)}>Aplicar</button>
        </div>}
        <div className="dash-grid">
          {d.widgets.map((w: any) => (
            <div key={w.id} className="widget" style={{ gridColumn: `${(w.x ?? 0) + 1} / span ${w.w ?? 4}`, gridRow: `${(w.y ?? 0) + 1} / span ${w.h ?? 3}` }}>
              <div className="widget-title">{w.title}</div>
              <div className="widget-body"><Widget w={w} params={params} refreshKey={refreshKey} metrics={metrics.data ?? []} /></div>
              {editing && <div className="widget-tools" style={{ display: 'flex' }}>
                <button className="sm" onClick={() => setWidgetEdit({ ...w })}>Editar</button>
                <button className="sm danger" onClick={() => removeWidget(w.id)}>✕</button></div>}
            </div>
          ))}
        </div>
        {!d.widgets.length && <div className="card empty">Painel vazio. {d.can_edit && 'Clique em Editar → + Widget.'}</div>}
      </div>
      {widgetEdit && <WidgetEditor w={widgetEdit} metrics={metrics.data ?? []} params={params} onClose={() => setWidgetEdit(null)} onSave={saveWidget} />}
      {settings && <DashSettings d={d} groups={groups.data ?? []} onClose={() => setSettings(false)} onSave={(n: any) => { persist(n); setSettings(false); reload() }} />}
    </>
  )
}

function useWidgetData(w: any, params: Record<string, string>, refreshKey: number) {
  const [state, setState] = useState<{ data?: any; error?: string; loading: boolean }>({ loading: true })
  const body = useMemo(() => JSON.stringify({ sql: w.metric_id ? null : w.sql, metric_id: w.metric_id || null, params }), [w.sql, w.metric_id, params])
  const load = useCallback(() => {
    if (w.type === 'text') return setState({ loading: false })
    setState(s => ({ ...s, loading: true }))
    api.post('/dashboards/query', JSON.parse(body)).then(data => setState({ data, loading: false })).catch(e => setState({ error: e.message, loading: false }))
  }, [body, w.type])
  useEffect(() => { load() }, [load, refreshKey])
  return state
}

function Widget({ w, params, refreshKey, metrics }: { w: any; params: Record<string, string>; refreshKey: number; metrics: any[] }) {
  const { data, error, loading } = useWidgetData(w, params, refreshKey)
  if (w.type === 'text') return <div className="small" style={{ whiteSpace: 'pre-wrap' }}>{w.options?.text}</div>
  if (loading && !data) return <div className="muted small">carregando…</div>
  if (error) return <div className="alert err small">{error}</div>
  if (!data) return null
  const format = w.options?.format ?? metrics.find(m => m.id === w.metric_id)?.format
  if (w.type === 'kpi') return <Kpi rows={data.rows} columns={data.columns} format={format} />
  if (w.type === 'table') return <ResultGrid columns={data.columns} rows={data.rows} />
  return <Chart kind={w.type} columns={data.columns} rows={data.rows} options={w.options} />
}

function WidgetEditor({ w, metrics, params, onClose, onSave }: { w: any; metrics: any[]; params: Record<string, string>; onClose: () => void; onSave: (w: any) => void }) {
  const [v, setV] = useState<any>({ ...w, options: { ...(w.options ?? {}) } })
  const [src, setSrc] = useState<'sql' | 'metric'>(w.metric_id ? 'metric' : 'sql')
  const [preview, setPreview] = useState(0)
  const setOpt = (p: any) => setV({ ...v, options: { ...v.options, ...p } })
  return (
    <Modal wide title="Widget" onClose={onClose} footer={<><button onClick={onClose}>Cancelar</button><button className="primary" onClick={() => onSave({ ...v, metric_id: src === 'metric' ? v.metric_id : null, sql: src === 'sql' ? v.sql : null })}>Aplicar</button></>}>
      <div className="grid g2">
        <div className="stack">
          <div className="grid g2">
            <Field label="Título"><input value={v.title} onChange={e => setV({ ...v, title: e.target.value })} /></Field>
            <Field label="Tipo"><select value={v.type} onChange={e => setV({ ...v, type: e.target.value })}>{TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          </div>
          {v.type === 'text' ? <Field label="Texto"><textarea value={v.options.text ?? ''} onChange={e => setOpt({ text: e.target.value })} /></Field> : <>
            <div className="row"><button className={`sm ${src === 'sql' ? 'primary' : ''}`} onClick={() => setSrc('sql')}>SQL</button><button className={`sm ${src === 'metric' ? 'primary' : ''}`} onClick={() => setSrc('metric')}>Métrica</button></div>
            {src === 'metric' ? <Field label="Métrica"><select value={v.metric_id ?? ''} onChange={e => setV({ ...v, metric_id: Number(e.target.value) || null })}>
              <option value="">—</option>{metrics.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}</select></Field> : <>
              <div style={{ height: 220, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor value={v.sql ?? ''} onChange={sql => setV({ ...v, sql })} /></div>
              <p className="muted small" style={{ margin: 0 }}>KPI: coluna <code>value</code> (e opcional <code>previous</code>). Gráficos: 1ª coluna = categoria, demais = séries. Mapa de calor: x, y, valor. Filtros: <code>{'{{nome}}'}</code>.</p></>}
            <div className="grid g3">
              {v.type === 'kpi' && <Field label="Formato"><select value={v.options.format ?? ''} onChange={e => setOpt({ format: e.target.value || undefined })}>
                <option value="">número</option><option value="percent">percentual</option><option value="currency">moeda (R$)</option></select></Field>}
              {v.type === 'gauge' && <><Field label="Mínimo"><input type="number" value={v.options.min ?? 0} onChange={e => setOpt({ min: Number(e.target.value) })} /></Field>
                <Field label="Máximo"><input type="number" value={v.options.max ?? 100} onChange={e => setOpt({ max: Number(e.target.value) })} /></Field>
                <Field label="Sufixo"><input value={v.options.suffix ?? ''} onChange={e => setOpt({ suffix: e.target.value })} /></Field></>}
            </div>
          </>}
          <div className="grid g4">
            {(['x', 'y', 'w', 'h'] as const).map(k => <Field key={k} label={{ x: 'Coluna (0–11)', y: 'Linha', w: 'Largura (1–12)', h: 'Altura' }[k]}>
              <input type="number" value={v[k]} onChange={e => setV({ ...v, [k]: Number(e.target.value) })} /></Field>)}
          </div>
          {v.type !== 'text' && <button onClick={() => setPreview(p => p + 1)}>Pré-visualizar</button>}
        </div>
        <div className="widget" style={{ minHeight: 320 }}>
          <div className="widget-title">{v.title}</div>
          <div className="widget-body">{preview > 0 || v.type === 'text' ? <Widget w={{ ...v, metric_id: src === 'metric' ? v.metric_id : null, sql: src === 'sql' ? v.sql : null }} params={params} refreshKey={preview} metrics={metrics} /> : <div className="empty small">Clique em Pré-visualizar.</div>}</div>
        </div>
      </div>
    </Modal>
  )
}

function DashSettings({ d, groups, onClose, onSave }: { d: any; groups: any[]; onClose: () => void; onSave: (d: any) => void }) {
  const [v, setV] = useState<any>({ ...d, filters: [...(d.filters ?? [])] })
  return (
    <Modal title="Filtros e compartilhamento" onClose={onClose} footer={<><button onClick={onClose}>Cancelar</button><button className="primary" onClick={() => onSave(v)}>Salvar</button></>}>
      <div className="stack">
        <Field label="Nome"><input value={v.name} onChange={e => setV({ ...v, name: e.target.value })} /></Field>
        <Field label="Descrição"><input value={v.description ?? ''} onChange={e => setV({ ...v, description: e.target.value })} /></Field>
        <Field label="Compartilhar com grupos"><MultiSelect options={groups} value={v.shared_group_ids ?? []} onChange={x => setV({ ...v, shared_group_ids: x })} /></Field>
        <h3>Filtros globais</h3>
        <p className="muted small" style={{ margin: 0 }}>Cada filtro vira <code>{'{{nome}}'}</code> no SQL dos widgets (texto escapado).</p>
        {v.filters.map((f: any, i: number) => (
          <div key={i} className="grid g4">
            <input placeholder="nome" value={f.name} onChange={e => setV({ ...v, filters: v.filters.map((x: any, j: number) => j === i ? { ...x, name: e.target.value } : x) })} />
            <input placeholder="rótulo" value={f.label ?? ''} onChange={e => setV({ ...v, filters: v.filters.map((x: any, j: number) => j === i ? { ...x, label: e.target.value } : x) })} />
            <input placeholder="padrão" value={f.default ?? ''} onChange={e => setV({ ...v, filters: v.filters.map((x: any, j: number) => j === i ? { ...x, default: e.target.value } : x) })} />
            <button className="sm danger" onClick={() => setV({ ...v, filters: v.filters.filter((_: any, j: number) => j !== i) })}>Remover</button>
          </div>
        ))}
        <div><button className="sm" onClick={() => setV({ ...v, filters: [...v.filters, { name: '', label: '', default: '' }] })}>+ Filtro</button></div>
      </div>
    </Modal>
  )
}

/* ------------------------------------------------------------------------ métricas e alertas */
function Metrics() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/metrics'))
  const [edit, setEdit] = useState<any>(null)
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><p className="muted small" style={{ flex: 1, margin: 0 }}>Camada semântica: cada indicador é definido uma única vez e reutilizado em qualquer painel.</p>
        {can('dashboards_edit') && <button className="primary" onClick={() => setEdit({ name: '', label: '', description: '', sql: 'SELECT ... AS value', format: 'number' })}>Nova métrica</button>}</div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Métrica</th><th>SQL</th><th>Formato</th><th>Dono</th><th /></tr></thead><tbody>
          {(data ?? []).map((m: any) => (
            <tr key={m.id}><td><b>{m.label}</b><div className="mono small muted">{m.name}</div><div className="small">{m.description}</div></td>
              <td className="mono small" style={{ maxWidth: 420, whiteSpace: 'pre-wrap' }}>{m.sql}</td><td>{m.format}</td><td>{m.owner}</td>
              <td className="row">{can('dashboards_edit') && <><button className="sm" onClick={() => setEdit(m)}>Editar</button>
                <button className="sm danger" onClick={() => api.del(`/metrics/${m.id}`).then(reload).catch(e => toast(e.message, true))}>Remover</button></>}</td></tr>
          ))}
          {!(data ?? []).length && <tr><td colSpan={5} className="empty">Nenhuma métrica.</td></tr>}
        </tbody></table>
      </div>
      {edit && <Modal wide title="Métrica" onClose={() => setEdit(null)} footer={<><button onClick={() => setEdit(null)}>Cancelar</button>
        <button className="primary" onClick={() => api.post(`/metrics${edit.id ? `?mid=${edit.id}` : ''}`, edit).then(() => { toast('métrica salva'); setEdit(null); reload() }).catch(e => toast(e.message, true))}>Salvar</button></>}>
        <div className="stack">
          <div className="grid g3">
            <Field label="Identificador" hint="ex.: cobertura_edr"><input className="mono" value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Rótulo"><input value={edit.label} onChange={e => setEdit({ ...edit, label: e.target.value })} /></Field>
            <Field label="Formato"><select value={edit.format} onChange={e => setEdit({ ...edit, format: e.target.value })}><option value="number">número</option><option value="percent">percentual</option><option value="currency">moeda</option></select></Field>
          </div>
          <Field label="Descrição"><input value={edit.description ?? ''} onChange={e => setEdit({ ...edit, description: e.target.value })} /></Field>
          <div style={{ height: 240, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor value={edit.sql} onChange={sql => setEdit({ ...edit, sql })} /></div>
        </div>
      </Modal>}
    </>
  )
}

function Alerts() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/alerts'))
  const [edit, setEdit] = useState<any>(null)
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><p className="muted small" style={{ flex: 1, margin: 0 }}>O orquestrador avalia cada alerta na agenda e avisa no Teams ou por e-mail quando a condição muda de estado.</p>
        {can('dashboards_edit') && <button className="primary" onClick={() => setEdit({ name: '', sql: 'SELECT count(*) AS value FROM ...', operator: '>', threshold: 0, channel: 'teams', target: '', schedule_cron: '*/15 * * * *', enabled: true })}>Novo alerta</button>}</div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Alerta</th><th>Condição</th><th>Canal</th><th>Agenda</th><th>Estado</th><th>Último valor</th><th /></tr></thead><tbody>
          {(data ?? []).map((a: any) => (
            <tr key={a.id}><td><b>{a.name}</b>{!a.enabled && <span className="badge" style={{ marginLeft: 6 }}>pausado</span>}</td><td className="mono">value {a.operator} {a.threshold}</td>
              <td>{a.channel}</td><td className="mono small">{a.schedule_cron}</td>
              <td>{a.last_state ? <span className={`badge ${a.last_state === 'triggered' ? 'failed' : 'ok'}`}>{a.last_state === 'triggered' ? 'disparado' : 'normal'}</span> : '—'}</td>
              <td>{a.last_value ?? '—'} <When v={a.last_checked} /></td>
              <td className="row">{can('dashboards_edit') && <><button className="sm" onClick={() => setEdit(a)}>Editar</button>
                <button className="sm danger" onClick={() => api.del(`/alerts/${a.id}`).then(reload)}>Remover</button></>}</td></tr>
          ))}
          {!(data ?? []).length && <tr><td colSpan={7} className="empty">Nenhum alerta.</td></tr>}
        </tbody></table>
      </div>
      {edit && <Modal wide title="Alerta" onClose={() => setEdit(null)} footer={<><button onClick={() => setEdit(null)}>Cancelar</button>
        <button className="primary" onClick={() => api.post(`/alerts${edit.id ? `?aid=${edit.id}` : ''}`, edit).then(() => { toast('alerta salvo'); setEdit(null); reload() }).catch(e => toast(e.message, true))}>Salvar</button></>}>
        <div className="stack">
          <Field label="Nome"><input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
          <div style={{ height: 180, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor value={edit.sql} onChange={sql => setEdit({ ...edit, sql })} /></div>
          <div className="grid g4">
            <Field label="Operador"><select value={edit.operator} onChange={e => setEdit({ ...edit, operator: e.target.value })}>{['>', '>=', '<', '<=', '==', '!='].map(o => <option key={o}>{o}</option>)}</select></Field>
            <Field label="Limite"><input type="number" value={edit.threshold} onChange={e => setEdit({ ...edit, threshold: Number(e.target.value) })} /></Field>
            <Field label="Canal"><select value={edit.channel} onChange={e => setEdit({ ...edit, channel: e.target.value })}><option value="teams">Teams</option><option value="email">E-mail</option></select></Field>
            <Field label="Agenda (cron)"><input className="mono" value={edit.schedule_cron} onChange={e => setEdit({ ...edit, schedule_cron: e.target.value })} /></Field>
          </div>
          <Field label="Destino" hint="e-mails separados por vírgula; para Teams, vazio = webhook padrão de Configurações"><input value={edit.target ?? ''} onChange={e => setEdit({ ...edit, target: e.target.value })} /></Field>
          <label className="check"><input type="checkbox" checked={edit.enabled} onChange={e => setEdit({ ...edit, enabled: e.target.checked })} /> Ativo</label>
        </div>
      </Modal>}
    </>
  )
}
