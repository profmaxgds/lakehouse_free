import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../App'
import GrantsPanel from '../components/Grants'
import { Field, Modal, PageHead, ResultGrid, Tabs, useLoad, useToast, When } from '../components/ui'
import { api } from '../lib/api'

type Sel = { type: 'catalog' | 'schema' | 'table' | 'search'; id: number } | null

export default function CatalogPage() {
  const { can } = useAuth()
  const nav = useNavigate()
  const tree = useLoad(() => api.get('/catalog/tree'))
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [sel, setSel] = useState<Sel>(null)
  const [params, setParams] = useSearchParams()
  useEffect(() => {  // links de outras telas: /catalogo?t=<id da tabela>
    const t = Number(params.get('t'))
    if (t) { setSel({ type: 'table', id: t }); setParams({}, { replace: true }) }
  }, [params, setParams])
  const [filter, setFilter] = useState('')
  const [modal, setModal] = useState<'catalog' | 'schema' | null>(null)

  const cats: any[] = tree.data ?? []
  const f = filter.toLowerCase()
  const visible = useMemo(() => cats.map(c => ({
    ...c, schemas: c.schemas.map((s: any) => ({ ...s, tables: s.tables.filter((t: any) => !f || t.full_name.includes(f)) }))
      .filter((s: any) => !f || s.tables.length || `${c.name}.${s.name}`.includes(f)),
  })).filter(c => !f || c.schemas.length || c.name.includes(f)), [cats, f])

  const selCatalog = sel?.type === 'catalog' ? cats.find(c => c.id === sel.id) : null
  const selSchema = sel?.type === 'schema' ? cats.flatMap(c => c.schemas.map((s: any) => ({ ...s, catalog: c.name }))).find(s => s.id === sel.id) : null

  return (
    <>
      <PageHead title="Catálogo" sub="catálogo → schema → tabela · volumes · linhagem" actions={<>
        <button className={sel?.type === 'search' ? 'primary' : ''} onClick={() => setSel({ type: 'search', id: 0 })}>Descobrir dados</button>
        {can('create_catalog') && <button onClick={() => setModal('catalog')}>Novo catálogo</button>}
        {can('sql_ddl') && <button onClick={() => setModal('schema')}>Novo schema</button>}
      </>} />
      <div className="content full">
        <div className="split">
          <div className="tree">
            <input placeholder="Buscar tabela…" value={filter} onChange={e => setFilter(e.target.value)} style={{ marginBottom: 8 }} />
            {visible.map(c => (
              <div key={c.id}>
                <div className={`tree-item ${sel?.type === 'catalog' && sel.id === c.id ? 'sel' : ''}`}
                  onClick={() => { setOpen(o => ({ ...o, [`c${c.id}`]: !o[`c${c.id}`] })); setSel({ type: 'catalog', id: c.id }) }}>
                  <span className="caret">{open[`c${c.id}`] || f ? '▾' : '▸'}</span>🗂 {c.name}
                </div>
                {(open[`c${c.id}`] || f) && c.schemas.map((s: any) => (
                  <div key={s.id} style={{ paddingLeft: 14 }}>
                    <div className={`tree-item ${sel?.type === 'schema' && sel.id === s.id ? 'sel' : ''}`}
                      onClick={() => { setOpen(o => ({ ...o, [`s${s.id}`]: !o[`s${s.id}`] })); setSel({ type: 'schema', id: s.id }) }}>
                      <span className="caret">{open[`s${s.id}`] || f ? '▾' : '▸'}</span>📁 {s.name}
                    </div>
                    {(open[`s${s.id}`] || f) && (s.volumes ?? []).map((v: any) => (
                      <div key={'v' + v.id} style={{ paddingLeft: 18 }} className="tree-item" title={v.path}
                        onClick={() => nav(`/volumes?path=${encodeURIComponent(v.path)}`)}>📦 {v.name}</div>
                    ))}
                    {(open[`s${s.id}`] || f) && s.tables.map((t: any) => (
                      <div key={t.id} style={{ paddingLeft: 18 }} className={`tree-item ${sel?.type === 'table' && sel.id === t.id ? 'sel' : ''}`}
                        onClick={() => setSel({ type: 'table', id: t.id })} title={t.full_name}>
                        {t.kind === 'view' ? '👁' : '▦'} {t.name}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ))}
            {!cats.length && !tree.loading && <div className="empty small">Nenhum catálogo visível para você.</div>}
          </div>
          <div className="pane">
            {(!sel || sel.type === 'search') && <Discover onOpen={id => setSel({ type: 'table', id })} />}
            {sel?.type === 'table' && <TableDetail id={sel.id} onDropped={() => { setSel(null); tree.reload() }} />}
            {selCatalog && <ContainerDetail kind="catalog" obj={selCatalog} onChange={tree.reload} />}
            {selSchema && <ContainerDetail kind="schema" obj={selSchema} onChange={tree.reload} />}
          </div>
        </div>
      </div>
      {modal && <CreateModal kind={modal} catalogs={cats} onClose={() => setModal(null)} onDone={() => { setModal(null); tree.reload() }} />}
    </>
  )
}

function CreateModal({ kind, catalogs, onClose, onDone }: { kind: 'catalog' | 'schema'; catalogs: any[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const groups = useLoad(() => api.get('/admin/groups'))
  const storages = useLoad(() => api.get('/storages').catch(() => []))
  const [v, setV] = useState<any>({ name: '', comment: '', catalog: catalogs[0]?.name ?? '', owner_group_id: null, storage_id: null })
  const save = async () => {
    try {
      if (kind === 'catalog') await api.post('/catalog/catalogs', v)
      else await api.post('/catalog/schemas', v)
      toast(`${kind === 'catalog' ? 'Catálogo' : 'Schema'} criado`)
      onDone()
    } catch (e: any) { toast(e.message, true) }
  }
  return (
    <Modal title={kind === 'catalog' ? 'Novo catálogo' : 'Novo schema'} onClose={onClose}
      footer={<><button onClick={onClose}>Cancelar</button><button className="primary" onClick={save}>Criar</button></>}>
      <div className="stack">
        {kind === 'schema' && <Field label="Catálogo"><select value={v.catalog} onChange={e => setV({ ...v, catalog: e.target.value })}>
          {catalogs.map(c => <option key={c.id}>{c.name}</option>)}</select></Field>}
        <Field label="Nome" hint="letras minúsculas, números e _ (ex.: seguranca, bronze_tanium, gold)"><input value={v.name} onChange={e => setV({ ...v, name: e.target.value })} /></Field>
        <Field label="Descrição"><input value={v.comment} onChange={e => setV({ ...v, comment: e.target.value })} /></Field>
        <Field label="Grupo dono" hint="o grupo dono tem todos os privilégios e concede acesso aos demais">
          <select value={v.owner_group_id ?? ''} onChange={e => setV({ ...v, owner_group_id: Number(e.target.value) || null })}>
            <option value="">—</option>{(groups.data ?? []).map((g: any) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select></Field>
        {kind === 'catalog' && <Field label="Storage" hint="vazio = storage padrão">
          <select value={v.storage_id ?? ''} onChange={e => setV({ ...v, storage_id: Number(e.target.value) || null })}>
            <option value="">padrão</option>{(storages.data ?? []).map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></Field>}
      </div>
    </Modal>
  )
}

function ContainerDetail({ kind, obj, onChange }: { kind: 'catalog' | 'schema'; obj: any; onChange: () => void }) {
  const [tab, setTab] = useState<'info' | 'acessos'>('info')
  const toast = useToast()
  const name = kind === 'catalog' ? obj.name : `${obj.catalog}.${obj.name}`
  const del = async () => {
    if (!confirm(`Remover ${name}? Só é possível se estiver vazio.`)) return
    try { await api.del(`/catalog/${kind === 'catalog' ? 'catalogs' : 'schemas'}/${obj.id}`); toast('removido'); onChange() } catch (e: any) { toast(e.message, true) }
  }
  return (
    <div>
      <div className="row" style={{ marginBottom: 12 }}><h2 style={{ margin: 0 }}>{kind === 'catalog' ? '🗂' : '📁'} {name}</h2><div style={{ flex: 1 }} /><button className="sm danger" onClick={del}>Remover</button></div>
      <Tabs value={tab} onChange={setTab} items={[['info', 'Informações'], ['acessos', 'Acessos']]} />
      {tab === 'info' && <div className="card">
        <div className="kv"><div>Tipo</div><div>{kind}</div><div>Descrição</div><div>{obj.comment || '—'}</div>
          <div>{kind === 'catalog' ? 'Schemas' : 'Tabelas'}</div><div>{kind === 'catalog' ? obj.schemas.length : obj.tables.length}</div></div>
        <p className="small muted" style={{ marginTop: 12 }}>SQL: <code>{kind === 'catalog' ? `SHOW SCHEMAS IN ${name}` : `SHOW TABLES IN ${name}`}</code></p>
      </div>}
      {tab === 'acessos' && <GrantsPanel type={kind} id={obj.id} />}
    </div>
  )
}

function TableDetail({ id, onDropped }: { id: number; onDropped: () => void }) {
  const toast = useToast()
  const nav = useNavigate()
  const { data: t, error, reload } = useLoad(() => api.get(`/catalog/tables/${id}`), [id])
  const [tab, setTab] = useState<'cols' | 'sample' | 'history' | 'lineage' | 'impact' | 'grants' | 'filters'>('cols')
  const [props, setProps] = useState<any>(null)
  const [sample, setSample] = useState<any>(null)
  const [history, setHistory] = useState<any>(null)
  const [edit, setEdit] = useState<any>(null)

  useEffect(() => { setSample(null); setHistory(null); setTab('cols') }, [id])
  useEffect(() => {
    if (tab === 'sample' && !sample) api.get(`/catalog/tables/${id}/preview`).then(setSample).catch(e => setSample({ error: e.message }))
    if (tab === 'history' && !history) api.get(`/catalog/tables/${id}/history`).then(setHistory).catch(e => setHistory({ error: e.message }))
  }, [tab, id, sample, history])

  if (error) return <div className="alert err">{error}</div>
  if (!t) return null
  const saveMeta = async () => {
    try {
      await api.put(`/catalog/tables/${id}`, edit)
      toast('metadados salvos'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const startEdit = () => setEdit({ comment: t.comment ?? '', tags: t.tags ?? [], column_tags: { ...t.column_tags },
    column_comments: Object.fromEntries((t.columns ?? []).map((c: any) => [c.name, c.comment ?? ''])) })

  return (
    <div>
      <div className="row" style={{ marginBottom: 6 }}>
        <h2 style={{ margin: 0 }}>{t.kind === 'view' ? '👁' : '▦'} {t.full_name}</h2>
        {t.selo && <span className={'badge ' + (t.selo === 'certificada' ? 'ok' : 'warn')} title={t.selo === 'certificada' ? 'fonte oficial' : 'não use em coisas novas'}>{t.selo === 'certificada' ? '✔ certificada' : '⚠ obsoleta'}</span>}
        {t.pipeline && <span className="badge brand" title="mantida por um pipeline declarativo">pipeline {t.pipeline}</span>}
        <div style={{ flex: 1 }} />
        <button className="sm" onClick={() => nav(`/sql?q=${encodeURIComponent(`SELECT * FROM ${t.full_name} LIMIT 100`)}`)}>Consultar no SQL</button>
        <button className="sm" onClick={() => api.post(`/catalog/tables/${id}/refresh`).then(() => { toast('esquema atualizado'); reload() }).catch(e => toast(e.message, true))}>Atualizar esquema</button>
        {t.can_manage && !edit && <button className="sm" onClick={startEdit}>Editar metadados</button>}
        {t.can_manage && t.kind === 'table' && <button className="sm" onClick={() => setProps({ selo: t.selo ?? '', clustering_columns: (t.clustering_columns ?? []).join(', ') })}>Selo e clusterização</button>}
        {t.can_manage && <button className="sm danger" onClick={() => confirm('Remover do catálogo? Os dados ficam preservados no storage.') && api.del(`/catalog/tables/${id}`).then(onDropped)}>Remover</button>}
      </div>
      <p className="muted small">{t.comment || 'Sem descrição.'} · criada por {t.created_by || '—'} · atualizada <When v={t.updated_at} />
        {t.source_connector_id && <> · origem: conector #{t.source_connector_id}</>}</p>
      <Tabs value={tab} onChange={setTab} items={[['cols', `Colunas (${t.columns.length})`], ['sample', 'Amostra'], ['history', 'Histórico'], ['lineage', 'Linhagem'], ['impact', 'Impacto'], ['grants', 'Acessos'], ['filters', 'Filtros de linha']]} />
      {tab === 'lineage' && <Lineage id={id} onOpen={tid => nav(`/catalogo?t=${tid}`)} />}
      {tab === 'impact' && <Impact id={id} columns={t.columns.map((c: any) => c.name)} />}
      {props && <Modal title="Selo e clusterização" onClose={() => setProps(null)} footer={<><button onClick={() => setProps(null)}>Cancelar</button><button className="primary" onClick={async () => {
        try {
          await api.put(`/catalog/tables/${id}/properties`, { selo: props.selo || null, clustering_columns: props.clustering_columns.split(',').map((x: string) => x.trim()).filter(Boolean) })
          toast('propriedades salvas'); setProps(null); reload()
        } catch (e: any) { toast(e.message, true) }
      }}>Salvar</button></>}>
        <Field label="Selo" hint="aparece na busca e no catálogo; certificadas sobem no ranking"><select value={props.selo} onChange={e => setProps({ ...props, selo: e.target.value })}>
          <option value="">sem selo</option><option value="certificada">Certificada (fonte oficial)</option><option value="obsoleta">Obsoleta (não use em coisas novas)</option></select></Field>
        <Field label="Colunas de clusterização" hint="até 4, separadas por vírgula: a manutenção diária faz OPTIMIZE … ZORDER BY nelas (consultas que filtram por essas colunas leem menos arquivos)">
          <input className="mono" list="cols-dl" value={props.clustering_columns} onChange={e => setProps({ ...props, clustering_columns: e.target.value })} />
          <datalist id="cols-dl">{t.columns.map((c: any) => <option key={c.name} value={c.name} />)}</datalist></Field>
      </Modal>}

      {tab === 'cols' && (edit ? (
        <div className="stack">
          <Field label="Descrição da tabela"><input value={edit.comment} onChange={e => setEdit({ ...edit, comment: e.target.value })} /></Field>
          <table className="tbl"><thead><tr><th>Coluna</th><th>Tipo</th><th>Descrição</th><th>Tags (vírgula) — pii aplica máscara</th></tr></thead><tbody>
            {t.columns.map((c: any) => (
              <tr key={c.name}><td className="mono">{c.name}</td><td className="muted">{c.type}</td>
                <td><input value={edit.column_comments[c.name] ?? ''} onChange={e => setEdit({ ...edit, column_comments: { ...edit.column_comments, [c.name]: e.target.value } })} /></td>
                <td><input value={(edit.column_tags[c.name] ?? []).join(', ')} onChange={e => setEdit({ ...edit, column_tags: { ...edit.column_tags, [c.name]: e.target.value.split(',').map((x: string) => x.trim()).filter(Boolean) } })} /></td></tr>
            ))}</tbody></table>
          <div className="row end"><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={saveMeta}>Salvar</button></div>
        </div>
      ) : (
        <table className="tbl"><thead><tr><th>Coluna</th><th>Tipo</th><th>Descrição</th><th>Tags</th></tr></thead><tbody>
          {t.columns.map((c: any) => (
            <tr key={c.name}><td className="mono">{c.name}</td><td className="muted mono">{c.type}</td><td>{c.comment}</td>
              <td>{(t.column_tags[c.name] ?? []).map((x: string) => <span key={x} className="tag">{x}</span>)}</td></tr>
          ))}
          {!t.columns.length && <tr><td colSpan={4} className="empty">Esquema ainda não lido. Clique em “Atualizar esquema”.</td></tr>}
        </tbody></table>
      ))}
      {t.kind === 'view' && tab === 'cols' && <pre className="card mono" style={{ whiteSpace: 'pre-wrap' }}>{t.view_sql}</pre>}
      {tab === 'sample' && (sample ? sample.error ? <div className="alert err">{sample.error}</div> : <div className="card" style={{ padding: 0, maxHeight: 520, overflow: 'auto' }}><ResultGrid columns={sample.columns} rows={sample.rows} /></div> : <div className="muted">carregando…</div>)}
      {tab === 'history' && (history ? history.error ? <div className="alert err">{history.error}</div> : <div className="card" style={{ padding: 0, maxHeight: 520, overflow: 'auto' }}><ResultGrid columns={history.columns} rows={history.rows} /></div> : <div className="muted">carregando…</div>)}
      {tab === 'grants' && (t.can_manage ? <GrantsPanel type="table" id={id} /> : <RequestAccess tableId={id} />)}
      {tab === 'filters' && <RowFilters tableId={id} canManage={t.can_manage} />}
    </div>
  )
}

function RequestAccess({ tableId }: { tableId: number }) {
  const toast = useToast()
  const groups = useLoad(() => api.get('/admin/groups'))
  const [g, setG] = useState<number | ''>('')
  const [priv, setPriv] = useState('SELECT')
  const [just, setJust] = useState('')
  return (
    <div className="card stack">
      <p className="muted small">Você não gerencia esta tabela. Peça acesso para um dos seus grupos; o dono do catálogo aprova.</p>
      <div className="grid g3">
        <Field label="Grupo"><select value={g} onChange={e => setG(Number(e.target.value) || '')}><option value="">—</option>
          {(groups.data ?? []).map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></Field>
        <Field label="Privilégio"><select value={priv} onChange={e => setPriv(e.target.value)}><option>SELECT</option><option>MODIFY</option></select></Field>
      </div>
      <Field label="Justificativa"><input value={just} onChange={e => setJust(e.target.value)} /></Field>
      <div><button className="primary" disabled={!g} onClick={() => api.post('/catalog/access-requests', { securable_type: 'table', securable_id: tableId, group_id: g, privilege: priv, justification: just })
        .then(() => toast('pedido enviado ao dono')).catch(e => toast(e.message, true))}>Pedir acesso</button></div>
    </div>
  )
}

function RowFilters({ tableId, canManage }: { tableId: number; canManage: boolean }) {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get(`/catalog/row-filters?table_id=${tableId}`), [tableId])
  const groups = useLoad(() => api.get('/admin/groups'))
  const [f, setF] = useState({ name: '', expression: '', exempt_group_ids: [] as number[] })
  return (
    <div className="stack">
      <table className="tbl"><thead><tr><th>Nome</th><th>Expressão</th><th>Isentos</th><th /></tr></thead><tbody>
        {(data ?? []).map((r: any) => (
          <tr key={r.id}><td>{r.name}</td><td className="mono">{r.expression}</td>
            <td>{r.exempt_group_ids.map((id: number) => (groups.data ?? []).find((g: any) => g.id === id)?.name).join(', ') || '—'}</td>
            <td>{canManage && <button className="sm danger" onClick={() => api.del(`/catalog/row-filters/${r.id}`).then(reload)}>Remover</button>}</td></tr>
        ))}
        {!(data ?? []).length && <tr><td colSpan={4} className="empty">Sem filtros: quem tem SELECT vê todas as linhas.</td></tr>}
      </tbody></table>
      {canManage && <div className="card soft">
        <h3>Novo filtro de linha</h3>
        <div className="grid g2">
          <Field label="Nome"><input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Expressão SQL" hint="use {user} e {attr:unidade} (atributos do usuário). Ex.: unidade = {attr:unidade}">
            <input className="mono" value={f.expression} onChange={e => setF({ ...f, expression: e.target.value })} /></Field>
        </div>
        <Field label="Grupos isentos">
          <div className="row">{(groups.data ?? []).map((g: any) => {
            const on = f.exempt_group_ids.includes(g.id)
            return <button key={g.id} className={`sm ${on ? 'primary' : ''}`} onClick={() => setF({ ...f, exempt_group_ids: on ? f.exempt_group_ids.filter(x => x !== g.id) : [...f.exempt_group_ids, g.id] })}>{g.name}</button>
          })}</div>
        </Field>
        <div style={{ marginTop: 10 }}><button className="primary" onClick={() => api.post('/catalog/row-filters', { table_id: tableId, ...f })
          .then(() => { toast('filtro salvo'); reload(); setF({ name: '', expression: '', exempt_group_ids: [] }) }).catch(e => toast(e.message, true))}>Salvar filtro</button></div>
      </div>}
    </div>
  )
}


/* ------------------------------------------------------------------------ descoberta */
function Discover({ onOpen }: { onOpen: (id: number) => void }) {
  const [q, setQ] = useState('')
  const [seal, setSeal] = useState('')
  const [tag, setTag] = useState('')
  const [term, setTerm] = useState('')
  useEffect(() => { const t = setTimeout(() => setTerm(q), 250); return () => clearTimeout(t) }, [q])
  const { data, loading } = useLoad(() => api.get(`/catalog/search?q=${encodeURIComponent(term)}&seal=${seal}&tag=${encodeURIComponent(tag)}`), [term, seal, tag])
  const nav = useNavigate()
  return (
    <div className="stack">
      <div className="row">
        <input autoFocus placeholder="Buscar por nome, descrição, tag ou coluna (ex.: cvss, hostname, pii)…" value={q} onChange={e => setQ(e.target.value)} style={{ flex: 1 }} />
        <select value={seal} onChange={e => setSeal(e.target.value)} style={{ width: 170 }}>
          <option value="">qualquer selo</option><option value="certificada">certificadas</option><option value="obsoleta">obsoletas</option></select>
      </div>
      {!!data?.popular_tags?.length && <div className="row small">tags: {data.popular_tags.map((t: string) => (
        <button key={t} className={'sm ' + (tag === t ? 'primary' : 'ghost')} onClick={() => setTag(tag === t ? '' : t)}>{t}</button>))}</div>}
      <div className="muted small">{loading ? 'buscando…' : `${data?.total ?? 0} resultado(s)`} · ordenados por relevância e uso nos últimos 30 dias</div>
      {(data?.results ?? []).map((r: any) => (
        <div key={r.type + r.id} className="card disc-item" onClick={() => r.type === 'table' ? onOpen(r.id) : nav(`/volumes?path=${encodeURIComponent(r.path)}`)}>
          <div className="row">
            <b className="mono">{r.type === 'volume' ? '📦' : r.kind === 'view' ? '👁' : '▦'} {r.full_name}</b>
            {r.selo && <span className={'badge ' + (r.selo === 'certificada' ? 'ok' : 'warn')}>{r.selo}</span>}
            <span style={{ flex: 1 }} />
            {r.type === 'table' && <span className="muted small">{r.uses_30d} consulta(s) em 30 dias · {r.columns} colunas</span>}
          </div>
          <div className="small muted">{r.comment || 'sem descrição'}</div>
          <div className="row small">{(r.tags ?? []).map((t: string) => <span key={t} className="badge">{t}</span>)}
            {!!r.matched?.length && <span className="muted">encontrado em: {r.matched.join(' · ')}</span>}</div>
        </div>))}
      {data && !data.results.length && <div className="empty">Nada encontrado (só aparecem tabelas que você pode ler).</div>}
    </div>
  )
}

/* ------------------------------------------------------------------------ linhagem e impacto */
function Lineage({ id, onOpen }: { id: number; onOpen: (tableId: number) => void }) {
  const [depth, setDepth] = useState(3)
  const box = useRef<HTMLDivElement>(null)
  const { data, error } = useLoad(() => api.get(`/catalog/tables/${id}/lineage?depth=${depth}`), [id, depth])
  const [col, setCol] = useState('')
  if (error) return <div className="alert err">{error}</div>
  if (!data) return <div className="muted">carregando…</div>
  const levels: Record<number, any[]> = {}
  for (const n of data.nodes) (levels[n.level] = levels[n.level] || []).push(n)
  const keys = Object.keys(levels).map(Number).sort((a, b) => a - b)
  const W = 250, H = 46, GX = 60, GY = 16
  const pos: Record<string, { x: number; y: number }> = {}
  const maxRows = Math.max(1, ...keys.map(k => levels[k].length))
  keys.forEach((k, i) => levels[k].forEach((n, j) => {
    const off = (maxRows - levels[k].length) * (H + GY) / 2
    pos[n.id] = { x: 10 + i * (W + GX), y: 10 + off + j * (H + GY) }
  }))
  const width = 20 + keys.length * (W + GX) - GX, height = 20 + maxRows * (H + GY) - GY
  const me = data.nodes.find((n: any) => n.level === 0)
  setTimeout(() => {  // centraliza a tabela atual quando o grafo é maior que a área
    const el = box.current, p0 = me && pos[me.id]
    if (el && p0 && el.dataset.centered !== String(id) + depth) {
      el.scrollLeft = Math.max(0, p0.x + W / 2 - el.clientWidth / 2)
      el.scrollTop = Math.max(0, p0.y + H / 2 - el.clientHeight / 2)
      el.dataset.centered = String(id) + depth
    }
  }, 0)
  const colEdges = col ? data.columns.filter((c: any) => c.column === col) : []
  const hot = new Set(colEdges.map((c: any) => c.source_table))
  const cols = Array.from(new Set(data.columns.map((c: any) => c.column))) as string[]
  if (data.nodes.length <= 1) return <div className="empty">Sem linhagem registrada ainda. Ela aparece quando a tabela é criada ou atualizada por SQL (CTAS, INSERT, MERGE, VIEW), por um pipeline ou por um conector.</div>
  return (
    <div className="stack">
      <div className="row small">
        <span className="muted">origens à esquerda, destinos à direita</span><span style={{ flex: 1 }} />
        Profundidade <select value={depth} onChange={e => setDepth(Number(e.target.value))} style={{ width: 70 }}>{[1, 2, 3, 4, 6].map(d => <option key={d}>{d}</option>)}</select>
        {!!cols.length && <>Coluna <select value={col} onChange={e => setCol(e.target.value)} style={{ width: 180 }}><option value="">todas</option>{cols.map(c => <option key={c}>{c}</option>)}</select></>}
      </div>
      <div className="card" ref={box} style={{ overflow: 'auto', padding: 8, maxHeight: 560 }}>
        <svg width={width} height={height} className="lineage">
          {data.edges.map((e: any, i: number) => {
            const a = pos[e.from], b = pos[e.to]
            if (!a || !b) return null
            const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2
            const on = !col || (hot.has(e.from) && e.to === data.table)
            return <path key={i} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} className={'edge' + (on ? '' : ' dim')}><title>{e.via}</title></path>
          })}
          {data.nodes.map((n: any) => {
            const p = pos[n.id]
            const me = n.level === 0
            return <g key={n.id} transform={`translate(${p.x},${p.y})`} className={'lnode' + (me ? ' me' : '') + (n.kind === 'origem' ? ' src' : '') + (n.restricted ? ' restricted' : '')}
              onClick={() => n.table_id && !me && !n.restricted && onOpen(n.table_id)} style={{ cursor: n.table_id && !me ? 'pointer' : 'default' }}>
              <rect width={W} height={H} rx={8} />
              <text x={10} y={19} className="t1">{n.kind === 'origem' ? (n.id.split(':')[0] === 'api' ? '⇢ API' : n.id.split(':')[0] === 'files' ? '⇢ arquivos' : n.id.split(':')[0] === 'events' ? '⇢ eventos' : '⇢ origem') : n.kind === 'view' ? '👁 view' : n.restricted ? '🔒 restrita' : '▦ tabela'}{n.selo === 'certificada' ? ' · ✔' : ''}</text>
              <text x={10} y={36} className="t2">{n.id.length > 30 ? '…' + n.id.slice(-29) : n.id}</text>
              <title>{n.id}</title>
            </g>
          })}
        </svg>
      </div>
      {!!data.columns.length && <div className="card" style={{ padding: 0 }}>
        <table className="tbl small"><thead><tr><th>Coluna</th><th>vem de</th><th>por</th></tr></thead><tbody>
          {(col ? colEdges : data.columns).map((c: any, i: number) => <tr key={i}><td className="mono"><b>{c.column}</b></td><td className="mono">{c.source_table}.{c.source_column ?? '*'}</td><td className="muted">{c.via}</td></tr>)}
        </tbody></table></div>}
      {!!data.used_by.length && <details><summary className="small">Colunas desta tabela usadas por outras ({data.used_by.length})</summary>
        <table className="tbl small"><tbody>{data.used_by.map((c: any, i: number) => <tr key={i}><td className="mono">{c.column}</td><td>→</td><td className="mono">{c.target_table}.{c.target_column}</td><td className="muted">{c.via}</td></tr>)}</tbody></table></details>}
    </div>
  )
}

function Impact({ id, columns }: { id: number; columns: string[] }) {
  const [col, setCol] = useState('')
  const { data, error } = useLoad(() => api.get(`/catalog/tables/${id}/impact${col ? `?column=${encodeURIComponent(col)}` : ''}`), [id, col])
  if (error) return <div className="alert err">{error}</div>
  const groups: [string, any[], (x: any) => string][] = data ? [
    ['Tabelas derivadas', data.downstream, (x: any) => `${'· '.repeat(x.level - 1)}${x.table}${x.column ? '.' + x.column : ''}  (${x.via})`],
    ['Painéis', data.dashboards, (x: any) => `${x.dashboard} › ${x.widget ?? 'gráfico'}`],
    ['Métricas', data.metrics, (x: any) => x.name], ['Conjuntos do Power BI', data.bi_datasets, (x: any) => x.name],
    ['Consultas salvas', data.saved_queries, (x: any) => x.name], ['Pipelines', data.pipelines, (x: any) => x.name]] : []
  const total = groups.reduce((n, g) => n + g[1].length, 0)
  return (
    <div className="stack">
      <div className="row small">O que pode quebrar se {col ? <>a coluna <b className="mono">{col}</b></> : 'esta tabela'} mudar ou sumir?
        <span style={{ flex: 1 }} /><select value={col} onChange={e => setCol(e.target.value)} style={{ width: 200 }}><option value="">tabela inteira</option>{columns.map(c => <option key={c}>{c}</option>)}</select></div>
      {data && (total ? <div className="grid g2">{groups.filter(g => g[1].length).map(([title, items, fmt]) => (
        <div key={title} className="card"><h3 style={{ marginTop: 0 }}>{title} <span className="badge">{items.length}</span></h3>
          <ul className="plain mono small">{items.map((x, i) => <li key={i} title={fmt(x)}>{fmt(x)}</li>)}</ul></div>))}</div>
        : <div className="alert ok">Nada depende {col ? 'desta coluna' : 'desta tabela'} (pela linhagem registrada e pelas consultas cadastradas).</div>)}
    </div>
  )
}
