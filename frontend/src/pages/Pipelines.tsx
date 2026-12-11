import { useEffect, useMemo, useState } from 'react'
import { Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { useAuth } from '../App'
import CodeEditor from '../components/CodeEditor'
import { Field, Modal, MultiSelect, PageHead, Tabs, useLoad, useToast, When } from '../components/ui'
import { api, fmtNum } from '../lib/api'

const KIND_LABEL: Record<string, string> = { materialized_view: 'view materializada', streaming_table: 'streaming', temporary_view: 'view temporária' }
const STATUS_LABEL: Record<string, string> = { success: 'sucesso', failed: 'falhou', partial: 'parcial', running: 'rodando', queued: 'na fila',
  skipped: 'pulado', view: 'view', not_selected: 'não selecionado' }

export default function PipelinesPage() {
  return (
    <Routes>
      <Route path="/" element={<PipelineList />} />
      <Route path="/:pid" element={<PipelineEditor />} />
    </Routes>
  )
}

function StatusBadge({ s }: { s?: string }) {
  if (!s) return <span className="muted small">—</span>
  const cls = s === 'success' ? 'ok' : s === 'failed' ? 'failed' : s === 'partial' ? 'running' : ['running', 'queued'].includes(s) ? 'running' : ''
  return <span className={`badge ${cls}`}>{STATUS_LABEL[s] ?? s}</span>
}

function PipelineList() {
  const nav = useNavigate()
  const { can } = useAuth()
  const { data, reload } = useLoad(() => api.get('/pipelines'))
  useEffect(() => {
    const t = setInterval(() => { if ((data ?? []).some((p: any) => ['queued', 'running'].includes(p.last_run?.status))) reload() }, 4000)
    return () => clearInterval(t)
  }, [data, reload])
  return (
    <>
      <PageHead title="Pipelines" sub="Bronze → silver → gold declarados em SQL: a plataforma descobre a ordem, roda só o que mudou e mede a qualidade"
        actions={can('sql_ddl') && <button className="primary" onClick={() => nav('/pipelines/novo')}>Novo pipeline</button>} />
      <div className="content">
        <div className="card" style={{ padding: 0 }}>
          <table className="tbl"><thead><tr><th>Pipeline</th><th>Destino padrão</th><th>Quando roda</th><th>Última execução</th><th>Situação</th><th>Datasets</th></tr></thead><tbody>
            {(data ?? []).map((p: any) => {
              const ds = Object.values(p.last_run?.stats?.datasets ?? {}) as any[]
              const okn = ds.filter(d => d.status === 'success').length
              return (
                <tr key={p.id} style={{ cursor: 'pointer' }} onClick={() => nav(`/pipelines/${p.id}`)}>
                  <td><b>{p.name}</b>{!p.enabled && <span className="badge" style={{ marginLeft: 6 }}>pausado</span>}<div className="muted small">{p.description}</div></td>
                  <td className="mono small">{p.catalog}.{p.target_schema}</td>
                  <td className="small">{[p.schedule_cron && <span key="c" className="mono">{p.schedule_cron}</span>,
                    p.trigger_connector_ids.length > 0 && <span key="t"> ao terminar {p.trigger_connector_ids.length} conector(es)</span>].filter(Boolean)}
                    {!p.schedule_cron && !p.trigger_connector_ids.length && <span className="muted">manual</span>}</td>
                  <td><When v={p.last_run?.finished_at ?? p.last_run?.created_at} /></td>
                  <td><StatusBadge s={p.last_run?.status} /></td>
                  <td className="small">{ds.length ? `${okn} de ${ds.filter(d => d.status !== 'view').length} ok` : '—'}</td>
                </tr>
              )
            })}
            {!(data ?? []).length && <tr><td colSpan={6} className="empty">Nenhum pipeline. Crie o primeiro: declare as tabelas silver e gold em SQL com regras de qualidade.</td></tr>}
          </tbody></table>
        </div>
      </div>
    </>
  )
}

// ----------------------------------------------------------------------------- grafo
type GNode = { id: string; name: string; kind: string; level: number; keys: string[]; expectations: any[]; last?: any; comment?: string; line?: number }
type Graph = { error: string | null; nodes: GNode[]; edges: { from: string; to: string; stream: boolean }[]; sources: string[] }

function PipelineGraph({ g, selected, onSelect }: { g: Graph; selected?: string; onSelect: (id: string) => void }) {
  const W = 210, H = 66, GX = 70, GY = 22
  const layout = useMemo(() => {
    const cols: Record<number, string[]> = { 0: g.sources }
    g.nodes.forEach(n => { (cols[n.level] = cols[n.level] || []).push(n.id) })
    const pos: Record<string, { x: number; y: number }> = {}
    Object.entries(cols).forEach(([lvl, ids]) => ids.forEach((id, i) => { pos[id] = { x: 16 + Number(lvl) * (W + GX), y: 16 + i * (H + GY) } }))
    const maxRows = Math.max(1, ...Object.values(cols).map(c => c.length))
    const maxLvl = Math.max(0, ...Object.keys(cols).map(Number))
    return { pos, width: 32 + (maxLvl + 1) * W + maxLvl * GX, height: 32 + maxRows * H + (maxRows - 1) * GY }
  }, [g])
  const byId = Object.fromEntries(g.nodes.map(n => [n.id, n]))
  return (
    <div style={{ overflow: 'auto', border: '1px solid var(--line)', borderRadius: 8, background: 'var(--panel-2)' }}>
      <svg width={layout.width} height={layout.height} role="img" aria-label="Grafo do pipeline">
        <defs><marker id="pa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M1 1L9 5L1 9" fill="none" stroke="var(--ink-3)" strokeWidth="1.5" /></marker></defs>
        {g.edges.map((e, i) => {
          const a = layout.pos[e.from], b = layout.pos[e.to]
          if (!a || !b) return null
          const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x - 4, y2 = b.y + H / 2, mx = (x1 + x2) / 2
          return <path key={i} d={`M${x1} ${y1} C${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`} fill="none" stroke="var(--ink-3)"
            strokeWidth="1.2" strokeDasharray={e.stream ? '5 4' : undefined} markerEnd="url(#pa)" />
        })}
        {g.sources.map(s => {
          const p = layout.pos[s]
          return <g key={s} transform={`translate(${p.x},${p.y})`}>
            <rect width={W} height={H} rx="8" fill="var(--panel)" stroke="var(--line-strong)" strokeDasharray="4 3" />
            <text x="12" y="24" fontSize="11" fill="var(--ink-3)">origem</text>
            <text x="12" y="44" fontSize="12.5" fill="var(--ink)" fontFamily="var(--mono)">{s.length > 28 ? '…' + s.slice(-27) : s}</text>
          </g>
        })}
        {g.nodes.map(n => {
          const p = layout.pos[n.id]
          const st = n.last?.status
          const color = st === 'success' ? 'var(--ok-fill)' : st === 'failed' ? 'var(--danger-fill)' : st === 'skipped' ? 'var(--warn-fill)' : 'var(--line-strong)'
          const exps = (n.last?.expectations ?? []) as any[]
          const worst = exps.length ? Math.min(...exps.map(e => e.pct_passed)) : null
          return <g key={n.id} transform={`translate(${p.x},${p.y})`} style={{ cursor: 'pointer' }} onClick={() => onSelect(n.id)}>
            <rect width={W} height={H} rx="8" fill="var(--panel)" stroke={selected === n.id ? 'var(--brand)' : 'var(--line)'} strokeWidth={selected === n.id ? 2 : 1} />
            <rect width="5" height={H} rx="2" fill={color} />
            <text x="14" y="20" fontSize="11" fill="var(--ink-3)">{KIND_LABEL[n.kind]}{n.keys.length ? ' · por chave' : ''}</text>
            <text x="14" y="39" fontSize="13" fontWeight="600" fill="var(--ink)">{n.name.length > 24 ? n.name.slice(0, 23) + '…' : n.name}</text>
            <text x="14" y="57" fontSize="11" fill="var(--ink-2)">
              {n.kind === 'temporary_view' ? 'não gravada' : st ? `${fmtNum(n.last.rows_written ?? 0)} linhas · ${STATUS_LABEL[st] ?? st}` : 'ainda não rodou'}
              {worst !== null ? ` · qualidade ${worst}%` : ''}
            </text>
          </g>
        })}
      </svg>
    </div>
  )
}

// ----------------------------------------------------------------------------- editor
function PipelineEditor() {
  const { pid } = useParams()
  const isNew = pid === 'novo'
  const nav = useNavigate()
  const toast = useToast()
  const { can, user } = useAuth()
  const catalogs = useLoad(() => api.get('/catalog/tree'))
  const connectors = useLoad(() => api.get('/connectors'))
  const [pl, setPl] = useState<any>(null)
  const [graph, setGraph] = useState<Graph | null>(null)
  const [tab, setTab] = useState<'grafo' | 'execucoes' | 'qualidade'>('grafo')
  const [sel, setSel] = useState<string | undefined>()
  const [busy, setBusy] = useState(false)
  const runs = useLoad(() => isNew ? Promise.resolve([]) : api.get(`/pipelines/${pid}/runs`), [pid])
  const quality = useLoad(() => isNew ? Promise.resolve({}) : api.get(`/pipelines/${pid}/quality`), [pid])
  const [logOf, setLogOf] = useState<any>(null)

  const load = async () => {
    if (isNew) {
      const ex = await api.get('/pipelines/example')
      setPl({ name: '', description: '', catalog: '', target_schema: 'silver', definition: ex.definition, schedule_cron: '',
        trigger_connector_ids: [], quarantine: true, enabled: true })
    } else {
      setPl(await api.get('/pipelines').then((l: any[]) => l.find(x => String(x.id) === pid)))
      setGraph(await api.get(`/pipelines/${pid}/graph`))
    }
  }
  useEffect(() => { load() }, [pid]) // eslint-disable-line
  useEffect(() => {
    if (!pl?.last_run || !['queued', 'running'].includes(pl.last_run.status)) return
    const t = setInterval(() => { load(); runs.reload(); quality.reload() }, 3000)
    return () => clearInterval(t)
  }, [pl?.last_run?.status]) // eslint-disable-line

  if (!pl) return null
  const editable = isNew || (can('sql_ddl') && (user.profile === 'admin' || pl.owner === user.username))
  const validate = async () => {
    if (!pl.catalog) return toast('escolha o catálogo', true)
    const g = await api.post('/pipelines/validate', { definition: pl.definition, catalog: pl.catalog, target_schema: pl.target_schema })
    setGraph(g)
    if (g.error) toast(g.error, true); else toast(`${g.nodes.length} dataset(s), sem erros`)
  }
  const save = async () => {
    setBusy(true)
    try {
      const body = { ...pl, schedule_cron: pl.schedule_cron || null }
      const r = isNew ? await api.post('/pipelines', body) : await api.put(`/pipelines/${pid}`, body)
      toast('pipeline salvo')
      if (isNew) nav(`/pipelines/${r.id}`, { replace: true }); else { setPl(r); setGraph(await api.get(`/pipelines/${pid}/graph`)) }
    } catch (e: any) { toast(e.message, true) } finally { setBusy(false) }
  }
  const run = async (opts: any = {}) => {
    try { const r = await api.post(`/pipelines/${pid}/run`, opts); toast('execução enviada'); setPl({ ...pl, last_run: r }); runs.reload() }
    catch (e: any) { toast(e.message, true) }
  }
  const node = graph?.nodes.find(n => n.id === sel)
  const catOptions = (catalogs.data ?? []).map((c: any) => c.name)
  const schemaOptions = ((catalogs.data ?? []).find((c: any) => c.name === pl.catalog)?.schemas ?? []).map((s: any) => s.name)

  return (
    <>
      <PageHead title={isNew ? 'Novo pipeline' : pl.name} sub={isNew ? 'declare as tabelas em SQL; valide para ver o grafo' : `${pl.catalog}.${pl.target_schema} · v${pl.version} · dono ${pl.owner ?? '—'}`}
        actions={<div className="row">
          <button onClick={() => nav('/pipelines')}>← Pipelines</button>
          <button onClick={validate}>Validar</button>
          {editable && <button className="primary" disabled={busy} onClick={save}>Salvar</button>}
          {!isNew && can('sql_write') && <button className="primary" onClick={() => run()}>▶ Executar</button>}
          {!isNew && can('sql_write') && <button onClick={() => confirm('Carga completa: recalcula tudo e relê as origens inteiras das streaming tables. Continuar?') && run({ full_refresh: true })}>Carga completa</button>}
        </div>} />
      <div className="content">
        <div className="grid" style={{ gridTemplateColumns: 'minmax(420px, 5fr) 6fr', alignItems: 'start' }}>
          <div className="card stack">
            <div className="grid g2">
              <Field label="Nome"><input value={pl.name} disabled={!isNew} onChange={e => setPl({ ...pl, name: e.target.value })} /></Field>
              <Field label="Descrição"><input value={pl.description ?? ''} disabled={!editable} onChange={e => setPl({ ...pl, description: e.target.value })} /></Field>
              <Field label="Catálogo padrão"><select value={pl.catalog} disabled={!editable} onChange={e => setPl({ ...pl, catalog: e.target.value })}>
                <option value="">—</option>{catOptions.map((c: string) => <option key={c}>{c}</option>)}</select></Field>
              <Field label="Schema padrão" hint="para nomes sem schema"><input list="pl-schemas" value={pl.target_schema} disabled={!editable} onChange={e => setPl({ ...pl, target_schema: e.target.value })} />
                <datalist id="pl-schemas">{schemaOptions.map((s: string) => <option key={s} value={s} />)}</datalist></Field>
              <Field label="Agenda (cron)" hint="vazio = manual; aceita também o cron do Elastic"><input className="mono" value={pl.schedule_cron ?? ''} disabled={!editable} onChange={e => setPl({ ...pl, schedule_cron: e.target.value })} placeholder="0 */2 * * *" /></Field>
              <div className="stack" style={{ paddingTop: 18 }}>
                <label className="check"><input type="checkbox" checked={pl.quarantine} disabled={!editable} onChange={e => setPl({ ...pl, quarantine: e.target.checked })} /> Quarentena das linhas descartadas</label>
                <label className="check"><input type="checkbox" checked={pl.enabled} disabled={!editable} onChange={e => setPl({ ...pl, enabled: e.target.checked })} /> Ativo</label>
              </div>
            </div>
            <Field label="Rodar quando estes conectores terminarem">
              <MultiSelect options={(connectors.data ?? []).map((c: any) => ({ id: c.id, name: c.name }))} value={pl.trigger_connector_ids}
                onChange={v => editable && setPl({ ...pl, trigger_connector_ids: v })} />
            </Field>
            <div style={{ height: 460, border: '1px solid var(--line)', borderRadius: 6, overflow: 'hidden' }}>
              <CodeEditor value={pl.definition} onChange={v => setPl({ ...pl, definition: v })} readOnly={!editable} onRun={() => validate()} />
            </div>
            <details className="small"><summary>Sintaxe</summary>
              <ul style={{ margin: '6px 0 0', paddingLeft: 18, lineHeight: 1.7 }}>
                <li><code>CREATE MATERIALIZED VIEW nome AS SELECT …</code>: recalculada a cada execução; com <code>KEYS (col)</code> atualiza por chave.</li>
                <li><code>CREATE STREAMING TABLE nome AS SELECT … FROM STREAM(origem)</code>: processa só as linhas novas (coluna <code>_ingested_at</code>).</li>
                <li><code>CREATE TEMPORARY VIEW nome AS SELECT …</code>: etapa intermediária, não é gravada.</li>
                <li><code>CONSTRAINT nome EXPECT (condição) [ON VIOLATION DROP ROW | FAIL UPDATE]</code> entre parênteses depois do nome.</li>
                <li>Opcionais antes do AS: <code>COMMENT '…'</code>, <code>KEYS (…)</code>, <code>CLUSTER BY (…)</code>.</li>
              </ul></details>
          </div>
          <div className="stack">
            <Tabs value={tab} onChange={setTab} items={[['grafo', 'Grafo'], ['execucoes', 'Execuções'], ['qualidade', 'Qualidade dos dados']]} />
            {tab === 'grafo' && <>
              {pl.last_run && <div className="row small"><StatusBadge s={pl.last_run.status} /> última execução <When v={pl.last_run.finished_at ?? pl.last_run.created_at} />
                {pl.last_run.error && <span className="muted">· {pl.last_run.error}</span>}
                <button className="sm ghost" onClick={() => setLogOf(pl.last_run)}>ver log</button></div>}
              {graph?.error && <div className="alert err">{graph.error}</div>}
              {graph && !graph.error && <PipelineGraph g={graph} selected={sel} onSelect={setSel} />}
              {!graph && <div className="empty">Clique em <b>Validar</b> para desenhar o grafo.</div>}
              <div className="muted small">Linha tracejada = leitura incremental (STREAM). Cor da borda esquerda = situação na última execução.</div>
              {node && <div className="card stack">
                <div className="row"><h3 style={{ margin: 0, flex: 1 }}>{node.name}</h3><span className="badge">{KIND_LABEL[node.kind]}</span></div>
                <div className="mono small muted">{node.id}{node.line ? ` · linha ${node.line}` : ''}</div>
                {node.comment && <div className="small">{node.comment}</div>}
                {node.last?.error && <div className="alert err small">{node.last.error}</div>}
                {node.last && node.kind !== 'temporary_view' && <div className="kv">
                  <div>Situação</div><div><StatusBadge s={node.last.status} /></div>
                  <div>Linhas gravadas</div><div>{fmtNum(node.last.rows_written ?? 0)} {node.last.mode && <span className="muted small">({node.last.mode})</span>}</div>
                  {node.last.rows_in !== undefined && <><div>Linhas avaliadas</div><div>{fmtNum(node.last.rows_in)}</div></>}
                  {node.last.quarantined !== undefined && <><div>Em quarentena</div><div>{fmtNum(node.last.quarantined)} <span className="muted small">({node.name}_quarentena)</span></div></>}
                  <div>Duração</div><div>{node.last.duration_ms ?? 0} ms</div>
                </div>}
                {(node.expectations.length > 0) && <table className="tbl small"><thead><tr><th>Expectativa</th><th>Ação</th><th>Aprovadas</th><th>Violaram</th></tr></thead><tbody>
                  {node.expectations.map((e: any) => {
                    const r = (node.last?.expectations ?? []).find((x: any) => x.name === e.name)
                    return <tr key={e.name}><td><b>{e.name}</b><div className="mono muted">{e.expr}</div></td>
                      <td>{e.action === 'drop' ? 'descarta a linha' : e.action === 'fail' ? 'falha o dataset' : 'só avisa'}</td>
                      <td>{r ? `${r.pct_passed}%` : '—'}</td><td>{r ? fmtNum(r.failed) : '—'}</td></tr>
                  })}</tbody></table>}
                {!isNew && can('sql_write') && node.kind !== 'temporary_view' && <div className="row">
                  <button className="sm" onClick={() => run({ only: node.id })}>Atualizar a partir daqui</button>
                  {node.kind === 'streaming_table' && editable && <button className="sm" onClick={() => confirm('Zerar a marca d\'água? A próxima execução relê toda a origem.') &&
                    api.post(`/pipelines/${pid}/reset`, { dataset: node.id }).then(() => toast('marca zerada'))}>Zerar marca d'água</button>}
                </div>}
              </div>}
            </>}
            {tab === 'execucoes' && <div className="card" style={{ padding: 0 }}>
              <table className="tbl"><thead><tr><th>#</th><th>Início</th><th>Gatilho</th><th>Situação</th><th>Datasets</th><th /></tr></thead><tbody>
                {(runs.data ?? []).map((r: any) => {
                  const ds = Object.entries(r.stats?.datasets ?? {}) as [string, any][]
                  return <tr key={r.id}><td>{r.id}</td><td><When v={r.started_at ?? r.created_at} /></td>
                    <td className="small">{r.trigger}{r.full_refresh && ' · completa'}{r.only && ` · a partir de ${r.only.split('.').pop()}`}</td>
                    <td><StatusBadge s={r.status} /></td>
                    <td className="small">{ds.filter(([, d]) => d.status !== 'view').map(([k, d]) => <span key={k} className={`badge ${d.status === 'success' ? 'ok' : d.status === 'failed' ? 'failed' : ''}`} style={{ marginRight: 4 }}>{k.split('.').pop()}</span>)}</td>
                    <td><button className="sm" onClick={() => setLogOf(r)}>Log</button></td></tr>
                })}
                {!(runs.data ?? []).length && <tr><td colSpan={6} className="empty">Nenhuma execução.</td></tr>}
              </tbody></table></div>}
            {tab === 'qualidade' && <div className="card" style={{ padding: 0 }}>
              <table className="tbl"><thead><tr><th>Dataset · expectativa</th><th>Ação</th><th>Última</th><th>Tendência (últimas execuções)</th></tr></thead><tbody>
                {Object.entries(quality.data ?? {}).map(([k, pts]: [string, any]) => {
                  const last = pts[pts.length - 1]
                  const xs = pts.map((p: any) => p.pct_passed)
                  const path = xs.map((v: number, i: number) => `${i === 0 ? 'M' : 'L'}${4 + i * (152 / Math.max(1, xs.length - 1))} ${30 - (v / 100) * 26}`).join(' ')
                  return <tr key={k}><td className="small"><span className="mono">{k.split(' · ')[0].split('.').slice(1).join('.')}</span> · <b>{k.split(' · ')[1]}</b></td>
                    <td className="small">{last.action === 'drop' ? 'descarta' : last.action === 'fail' ? 'falha' : 'avisa'}</td>
                    <td><span className={`badge ${last.pct_passed >= 99 ? 'ok' : last.pct_passed >= 95 ? 'running' : 'failed'}`}>{last.pct_passed}%</span></td>
                    <td><svg width="160" height="34"><path d={path} fill="none" stroke="var(--brand)" strokeWidth="1.5" /></svg></td></tr>
                })}
                {!Object.keys(quality.data ?? {}).length && <tr><td colSpan={4} className="empty">Sem expectativas avaliadas ainda.</td></tr>}
              </tbody></table></div>}
          </div>
        </div>
      </div>
      {logOf && <Modal title={`Execução #${logOf.id}`} onClose={() => setLogOf(null)} wide>
        <pre className="log">{logOf.log || 'sem log'}</pre>
      </Modal>}
    </>
  )
}
