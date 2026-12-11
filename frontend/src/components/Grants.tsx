import { useState } from 'react'
import { api, fmtDate } from '../lib/api'
import { Field, useLoad, useToast } from './ui'

export default function GrantsPanel({ type, id }: { type: 'catalog' | 'schema' | 'table'; id: number }) {
  const toast = useToast()
  const { data, error, reload } = useLoad(() => api.get(`/catalog/grants/${type}/${id}`), [type, id])
  const groups = useLoad(() => api.get('/admin/groups'))
  const [groupId, setGroupId] = useState<number | ''>('')
  const [privs, setPrivs] = useState<string[]>(['SELECT'])
  const [expires, setExpires] = useState('')

  if (error) return <div className="alert">{error}</div>
  if (!data) return null
  const add = async () => {
    if (!groupId) return toast('escolha um grupo', true)
    try {
      await api.post('/catalog/grants', { securable_type: type, securable_id: id, group_id: groupId, privileges: privs,
        expires_at: expires ? new Date(expires).toISOString() : null })
      toast('acesso concedido')
      reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const revoke = async (gid: number) => {
    try { await api.del(`/catalog/grants/${gid}`); reload() } catch (e: any) { toast(e.message, true) }
  }
  return (
    <div className="stack">
      <table className="tbl">
        <thead><tr><th>Grupo</th><th>Privilégio</th><th>Expira</th><th>Concedido por</th><th /></tr></thead>
        <tbody>
          {data.grants.map((g: any) => (
            <tr key={g.id}><td>{g.group}</td><td><span className="badge brand">{g.privilege}</span></td><td>{fmtDate(g.expires_at)}</td>
              <td className="muted">{g.granted_by}</td><td><button className="sm danger" onClick={() => revoke(g.id)}>Revogar</button></td></tr>
          ))}
          {!data.grants.length && <tr><td colSpan={5} className="empty">Nenhum acesso concedido.</td></tr>}
        </tbody>
      </table>
      <div className="card soft">
        <h3>Conceder acesso</h3>
        <div className="grid g3">
          <Field label="Grupo"><select value={groupId} onChange={e => setGroupId(Number(e.target.value) || '')}>
            <option value="">—</option>{(groups.data ?? []).map((g: any) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select></Field>
          <Field label="Expira em (opcional)"><input type="date" value={expires} onChange={e => setExpires(e.target.value)} /></Field>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          {data.privileges.map((p: string) => {
            const on = privs.includes(p)
            return <button key={p} className={`sm ${on ? 'primary' : ''}`} onClick={() => setPrivs(on ? privs.filter(x => x !== p) : [...privs, p])}>{p}</button>
          })}
        </div>
        <p className="small muted">Para ler uma tabela o grupo precisa de USE_CATALOG no catálogo, USE_SCHEMA no schema e SELECT na tabela (ou no nível acima).</p>
        <button className="primary" onClick={add}>Conceder</button>
      </div>
    </div>
  )
}
