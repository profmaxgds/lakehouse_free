import { useState } from 'react'
import { Field, Modal, PageHead, Tabs, useLoad, useToast } from '../components/ui'
import { api, fmtDate } from '../lib/api'

const CATS = ['', 'access', 'governance', 'data', 'structure', 'connector', 'export', 'config']
const CAT_LABEL: Record<string, string> = { '': 'todas', access: 'acesso', governance: 'governança', data: 'dados', structure: 'estrutura',
  connector: 'conectores', export: 'exportação', config: 'configuração' }

export default function AuditPage() {
  const toast = useToast()
  const [tab, setTab] = useState<'events' | 'reports'>('events')
  const [f, setF] = useState({ category: '', username: '', action: '', q: '', since: '', until: '' })
  const [applied, setApplied] = useState(f)
  const [page, setPage] = useState(0)
  const qs = new URLSearchParams(Object.entries({ ...applied, since: applied.since ? new Date(applied.since).toISOString() : '',
    until: applied.until ? new Date(applied.until + 'T23:59:59').toISOString() : '' }).filter(([, v]) => v)).toString()
  const { data } = useLoad(() => api.get(`/audit?${qs}&limit=100&offset=${page * 100}`), [qs, page])
  const [detail, setDetail] = useState<any>(null)
  const [verify, setVerify] = useState<any>(null)

  return (
    <>
      <PageHead title="Auditoria" sub="Trilha imutável com encadeamento por hash; exportada para Delta (system.audit.events)" actions={<>
        <Tabs value={tab} onChange={setTab} items={[['events', 'Eventos'], ['reports', 'Relatórios']]} />
        <button onClick={() => api.get('/audit/verify').then(setVerify).catch(e => toast(e.message, true))}>Verificar integridade</button>
        <button onClick={() => api.download(`/audit/export?${qs}`, undefined, 'auditoria.csv').catch(e => toast(e.message, true))}>Exportar CSV</button>
      </>} />
      <div className="content">
        {verify && <div className={`alert ${verify.ok ? 'ok' : 'err'}`} style={{ marginBottom: 12 }}>
          {verify.ok ? `Cadeia íntegra: ${verify.checked} eventos verificados.` : `Cadeia quebrada no evento #${verify.broken_at}: houve alteração retroativa.`}</div>}
        {tab === 'events' ? <>
          <div className="card" style={{ marginBottom: 12 }}>
            <div className="grid g4" style={{ gridTemplateColumns: 'repeat(6, minmax(0,1fr))' }}>
              <Field label="Categoria"><select value={f.category} onChange={e => setF({ ...f, category: e.target.value })}>{CATS.map(c => <option key={c} value={c}>{CAT_LABEL[c]}</option>)}</select></Field>
              <Field label="Usuário"><input value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></Field>
              <Field label="Ação"><input value={f.action} onChange={e => setF({ ...f, action: e.target.value })} /></Field>
              <Field label="Objeto"><input value={f.q} onChange={e => setF({ ...f, q: e.target.value })} /></Field>
              <Field label="De"><input type="date" value={f.since} onChange={e => setF({ ...f, since: e.target.value })} /></Field>
              <Field label="Até"><input type="date" value={f.until} onChange={e => setF({ ...f, until: e.target.value })} /></Field>
            </div>
            <div className="row end" style={{ marginTop: 10 }}><button className="primary" onClick={() => { setPage(0); setApplied(f) }}>Filtrar</button></div>
          </div>
          <div className="card" style={{ padding: 0 }}>
            <table className="tbl"><thead><tr><th>Quando</th><th>Usuário</th><th>IP</th><th>Categoria</th><th>Ação</th><th>Objeto</th><th>Resultado</th><th>Hash</th></tr></thead><tbody>
              {(data?.events ?? []).map((e: any) => (
                <tr key={e.id} style={{ cursor: 'pointer' }} onClick={() => setDetail(e)}><td className="small">{fmtDate(e.ts)}</td><td>{e.username}</td><td className="mono small">{e.ip}</td>
                  <td><span className="badge">{CAT_LABEL[e.category] ?? e.category}</span></td><td className="mono small">{e.action}</td>
                  <td className="small" style={{ maxWidth: 320, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.object_name}</td>
                  <td><span className={`badge ${e.result === 'success' ? 'ok' : e.result}`}>{e.result}</span></td><td className="mono small muted">{e.hash}</td></tr>
              ))}
            </tbody></table>
          </div>
          <div className="row" style={{ marginTop: 10 }}>
            <span className="muted small">{data?.total ?? 0} evento(s)</span><div style={{ flex: 1 }} />
            <button className="sm" disabled={page === 0} onClick={() => setPage(p => p - 1)}>← Anterior</button>
            <button className="sm" disabled={(page + 1) * 100 >= (data?.total ?? 0)} onClick={() => setPage(p => p + 1)}>Próxima →</button>
          </div>
        </> : <Reports />}
      </div>
      {detail && <Modal title={`Evento #${detail.id}`} onClose={() => setDetail(null)}>
        <div className="kv">
          <div>Quando</div><div>{fmtDate(detail.ts)}</div><div>Usuário</div><div>{detail.username}</div><div>Grupos</div><div>{detail.groups?.join(', ')}</div>
          <div>IP</div><div>{detail.ip}</div><div>Ação</div><div className="mono">{detail.category} / {detail.action}</div>
          <div>Objeto</div><div>{detail.object_type} {detail.object_name}</div><div>Resultado</div><div>{detail.result}</div>
        </div>
        <pre className="log" style={{ marginTop: 12 }}>{JSON.stringify(detail.detail, null, 2)}</pre>
      </Modal>}
    </>
  )
}

function Reports() {
  const [r, setR] = useState<'logins' | 'denied' | 'exports' | 'off_hours'>('logins')
  const { data } = useLoad(() => api.get(`/audit/reports/${r}?days=30`), [r])
  return (
    <>
      <Tabs value={r} onChange={setR} items={[['logins', 'Logins por usuário'], ['denied', 'Acessos negados'], ['exports', 'Exportações'], ['off_hours', 'Consultas fora do horário']]} />
      <div className="card" style={{ padding: 0 }}>
        {r === 'logins' ? (
          <table className="tbl"><thead><tr><th>Usuário</th><th>Ação</th><th>Quantidade (30 dias)</th></tr></thead><tbody>
            {(data ?? []).map((x: any, i: number) => <tr key={i}><td>{x.username}</td><td className="mono small">{x.action}</td><td>{x.count}</td></tr>)}</tbody></table>
        ) : (
          <table className="tbl"><thead><tr><th>Quando</th><th>Usuário</th><th>Ação</th><th>Objeto</th><th>Detalhe</th></tr></thead><tbody>
            {(data ?? []).map((e: any) => <tr key={e.id}><td className="small">{fmtDate(e.ts)}</td><td>{e.username}</td><td className="mono small">{e.action}</td><td className="small">{e.object_name}</td>
              <td className="mono small" style={{ maxWidth: 380, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.detail?.sql ?? e.detail?.error ?? ''}</td></tr>)}
            {!(data ?? []).length && <tr><td colSpan={5} className="empty">Nada nos últimos 30 dias.</td></tr>}</tbody></table>
        )}
      </div>
    </>
  )
}
