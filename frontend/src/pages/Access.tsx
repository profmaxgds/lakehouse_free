import { useState } from 'react'
import { useAuth } from '../App'
import { Field, Modal, MultiSelect, PageHead, Status, Tabs, useLoad, useToast, When } from '../components/ui'
import { api } from '../lib/api'

export default function AccessPage() {
  const { can } = useAuth()
  const items: [any, string][] = [['requests', 'Pedidos de acesso']]
  if (can('manage_users')) items.unshift(['users', 'Usuários'], ['groups', 'Grupos'])
  items.push(['masks', 'Máscaras de coluna'], ['profiles', 'Perfis'])
  const [tab, setTab] = useState<string>(items[0][0])
  return (
    <>
      <PageHead title="Acessos" sub="Perfis dizem o que a pessoa pode fazer; grupos recebem permissões sobre catálogos, schemas e tabelas"
        actions={<Tabs value={tab} onChange={setTab} items={items} />} />
      <div className="content">
        {tab === 'users' && <Users />}
        {tab === 'groups' && <Groups />}
        {tab === 'requests' && <Requests />}
        {tab === 'masks' && <Masks />}
        {tab === 'profiles' && <Profiles />}
      </div>
    </>
  )
}

function Users() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/admin/users'))
  const groups = useLoad(() => api.get('/admin/groups'))
  const profiles = useLoad(() => api.get('/admin/profiles'))
  const [edit, setEdit] = useState<any>(null)
  const [q, setQ] = useState('')
  const save = async () => {
    let attributes = {}
    try { attributes = JSON.parse(edit.attributesText || '{}') } catch { return toast('atributos: JSON inválido', true) }
    const body = { username: edit.username, email: edit.email, full_name: edit.full_name, profile: edit.profile, password: edit.password || null,
      group_ids: edit.group_ids, attributes, is_active: edit.is_active }
    try {
      if (edit.id) await api.put(`/admin/users/${edit.id}`, body)
      else await api.post('/admin/users', body)
      toast('usuário salvo'); setEdit(null); reload(); groups.reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const rows = (data ?? []).filter((u: any) => !q || `${u.username} ${u.full_name ?? ''} ${u.email ?? ''}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}>
        <input placeholder="Buscar usuário…" value={q} onChange={e => setQ(e.target.value)} style={{ maxWidth: 280 }} /><div style={{ flex: 1 }} />
        <button className="primary" onClick={() => setEdit({ username: '', email: '', full_name: '', profile: 'analyst', password: '', group_ids: [], attributesText: '{}', is_active: true })}>Novo usuário</button>
      </div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Usuário</th><th>Perfil</th><th>Grupos</th><th>Login</th><th>MFA</th><th>Último acesso</th><th /></tr></thead><tbody>
          {rows.map((u: any) => (
            <tr key={u.id}><td><b>{u.username}</b>{!u.is_active && <span className="badge failed" style={{ marginLeft: 6 }}>inativo</span>}
              {u.locked && <span className="badge pending" style={{ marginLeft: 6 }}>bloqueado</span>}<div className="muted small">{u.full_name} {u.email && `· ${u.email}`}</div></td>
              <td><span className="badge brand">{u.profile}</span></td><td className="small">{u.groups.map((g: any) => g.name).join(', ')}</td>
              <td className="small">{u.auth_source === 'oidc' ? 'SSO Entra ID' : 'local'}</td><td>{u.mfa_enabled ? '✓' : '—'}</td><td><When v={u.last_login} /></td>
              <td className="row">
                <button className="sm" onClick={() => setEdit({ ...u, password: '', group_ids: u.groups.map((g: any) => g.id), attributesText: JSON.stringify(u.attributes, null, 2) })}>Editar</button>
                {u.locked && <button className="sm" onClick={() => api.post(`/admin/users/${u.id}/unlock`).then(reload)}>Desbloquear</button>}
                {u.mfa_enabled && <button className="sm" onClick={() => confirm('Reiniciar o MFA deste usuário?') && api.post(`/admin/users/${u.id}/reset-mfa`).then(reload)}>Reiniciar MFA</button>}
              </td></tr>
          ))}
        </tbody></table>
      </div>
      {edit && <Modal title={edit.id ? `Usuário ${edit.username}` : 'Novo usuário'} onClose={() => setEdit(null)}
        footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          <div className="grid g2">
            <Field label="Usuário (login)"><input value={edit.username} disabled={!!edit.id} onChange={e => setEdit({ ...edit, username: e.target.value })} /></Field>
            <Field label="Nome completo"><input value={edit.full_name ?? ''} onChange={e => setEdit({ ...edit, full_name: e.target.value })} /></Field>
            <Field label="E-mail"><input value={edit.email ?? ''} onChange={e => setEdit({ ...edit, email: e.target.value })} /></Field>
            <Field label="Perfil"><select value={edit.profile} onChange={e => setEdit({ ...edit, profile: e.target.value })}>
              {(profiles.data ?? []).map((p: any) => <option key={p.key} value={p.key}>{p.label}</option>)}</select></Field>
          </div>
          <Field label={edit.id ? 'Nova senha (opcional)' : 'Senha'} hint="mínimo 10 caracteres, com maiúscula, minúscula e número. Vazio = usuário só entra por SSO.">
            <input type="password" autoComplete="new-password" value={edit.password} onChange={e => setEdit({ ...edit, password: e.target.value })} /></Field>
          <Field label="Grupos"><MultiSelect options={groups.data ?? []} value={edit.group_ids} onChange={v => setEdit({ ...edit, group_ids: v })} /></Field>
          <Field label="Atributos (JSON)" hint='usados nos filtros de linha, ex.: {"unidade": "SP", "diretoria": "TI"}'><textarea value={edit.attributesText} onChange={e => setEdit({ ...edit, attributesText: e.target.value })} /></Field>
          <label className="check"><input type="checkbox" checked={edit.is_active} onChange={e => setEdit({ ...edit, is_active: e.target.checked })} /> Ativo</label>
        </div>
      </Modal>}
    </>
  )
}

function Groups() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/admin/groups'))
  const users = useLoad(() => api.get('/admin/users'))
  const [edit, setEdit] = useState<any>(null)
  const save = async () => {
    try {
      if (edit.id) await api.put(`/admin/groups/${edit.id}`, edit)
      else await api.post('/admin/groups', edit)
      toast('grupo salvo'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const userOpts = (users.data ?? []).map((u: any) => ({ id: u.id, name: u.username }))
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><div style={{ flex: 1 }} /><button className="primary" onClick={() => setEdit({ name: '', description: '', external_id: '', member_ids: [] })}>Novo grupo</button></div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Grupo</th><th>Descrição</th><th>ID no Entra ID</th><th>Membros</th><th /></tr></thead><tbody>
          {(data ?? []).map((g: any) => (
            <tr key={g.id}><td><b>{g.name}</b></td><td>{g.description}</td><td className="mono small">{g.external_id ?? '—'}</td><td className="small">{g.members.join(', ') || '—'}</td>
              <td className="row"><button className="sm" onClick={() => setEdit({ ...g, member_ids: (users.data ?? []).filter((u: any) => g.members.includes(u.username)).map((u: any) => u.id) })}>Editar</button>
                {g.name !== 'admins' && <button className="sm danger" onClick={() => confirm(`Remover o grupo ${g.name}? As permissões dele somem.`) && api.del(`/admin/groups/${g.id}`).then(reload)}>Remover</button>}</td></tr>
          ))}
        </tbody></table>
      </div>
      {edit && <Modal title={edit.id ? `Grupo ${edit.name}` : 'Novo grupo'} onClose={() => setEdit(null)}
        footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          <Field label="Nome"><input value={edit.name} disabled={!!edit.id} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
          <Field label="Descrição"><input value={edit.description ?? ''} onChange={e => setEdit({ ...edit, description: e.target.value })} /></Field>
          <Field label="Object ID do grupo no Entra ID" hint="opcional: sincroniza membros no login por SSO"><input className="mono" value={edit.external_id ?? ''} onChange={e => setEdit({ ...edit, external_id: e.target.value })} /></Field>
          <Field label="Membros"><MultiSelect options={userOpts} value={edit.member_ids} onChange={v => setEdit({ ...edit, member_ids: v })} /></Field>
        </div>
      </Modal>}
    </>
  )
}

function Requests() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/catalog/access-requests'))
  const decide = (id: number, approve: boolean) => api.post(`/catalog/access-requests/${id}/decide`, { approve })
    .then(() => { toast(approve ? 'acesso aprovado' : 'pedido negado'); reload() }).catch(e => toast(e.message, true))
  return (
    <div className="card" style={{ padding: 0 }}>
      <table className="tbl"><thead><tr><th>Quando</th><th>Quem</th><th>Grupo</th><th>Objeto</th><th>Privilégio</th><th>Justificativa</th><th>Status</th><th /></tr></thead><tbody>
        {(data ?? []).map((r: any) => (
          <tr key={r.id}><td><When v={r.created_at} /></td><td>{r.user}</td><td>{r.group}</td><td className="mono small">{r.object}</td><td>{r.privilege}</td><td className="small">{r.justification}</td>
            <td><Status s={r.status} />{r.decided_by && <div className="muted small">{r.decided_by}</div>}</td>
            <td className="row">{r.status === 'pending' && r.can_decide && <><button className="sm primary" onClick={() => decide(r.id, true)}>Aprovar</button><button className="sm danger" onClick={() => decide(r.id, false)}>Negar</button></>}</td></tr>
        ))}
        {!(data ?? []).length && <tr><td colSpan={8} className="empty">Nenhum pedido.</td></tr>}
      </tbody></table>
    </div>
  )
}

function Masks() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/catalog/masks'))
  const groups = useLoad(() => api.get('/admin/groups'))
  const [edit, setEdit] = useState<any>(null)
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><p className="muted small" style={{ flex: 1, margin: 0 }}>Toda coluna marcada com a tag (no Catálogo) aparece mascarada para quem não está nos grupos isentos — no SQL, nos notebooks e nos painéis.</p>
        {can('manage_policies') && <button className="primary" onClick={() => setEdit({ tag: '', mask_expression: "'***'", exempt_group_ids: [], enabled: true })}>Nova máscara</button>}</div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Tag</th><th>Expressão</th><th>Isentos</th><th>Ativa</th><th /></tr></thead><tbody>
          {(data ?? []).map((m: any) => (
            <tr key={m.id}><td><span className="tag">{m.tag}</span></td><td className="mono">{m.mask_expression}</td>
              <td className="small">{m.exempt_group_ids.map((id: number) => (groups.data ?? []).find((g: any) => g.id === id)?.name).join(', ') || '—'}</td>
              <td>{m.enabled ? '✓' : '—'}</td>
              <td>{can('manage_policies') && <button className="sm" onClick={() => setEdit(m)}>Editar</button>}</td></tr>
          ))}
        </tbody></table>
      </div>
      {edit && <Modal title="Máscara de coluna" onClose={() => setEdit(null)} footer={<>
        {edit.id && <button className="danger" style={{ marginRight: 'auto' }} onClick={() => api.del(`/catalog/masks/${edit.id}`).then(() => { setEdit(null); reload() })}>Remover</button>}
        <button onClick={() => setEdit(null)}>Cancelar</button>
        <button className="primary" onClick={() => api.post(`/catalog/masks${edit.id ? `?mid=${edit.id}` : ''}`, edit).then(() => { toast('máscara salva'); setEdit(null); reload() }).catch(e => toast(e.message, true))}>Salvar</button></>}>
        <div className="stack">
          <Field label="Tag"><input value={edit.tag} onChange={e => setEdit({ ...edit, tag: e.target.value })} /></Field>
          <Field label="Expressão" hint="{col} = coluna original. Ex.: '***' · concat(substr({col},1,3),'***') · sha2(cast({col} as string),256)"><input className="mono" value={edit.mask_expression} onChange={e => setEdit({ ...edit, mask_expression: e.target.value })} /></Field>
          <Field label="Grupos isentos"><MultiSelect options={groups.data ?? []} value={edit.exempt_group_ids} onChange={v => setEdit({ ...edit, exempt_group_ids: v })} /></Field>
          <label className="check"><input type="checkbox" checked={edit.enabled} onChange={e => setEdit({ ...edit, enabled: e.target.checked })} /> Ativa</label>
        </div>
      </Modal>}
    </>
  )
}

function Profiles() {
  const { data } = useLoad(() => api.get('/admin/profiles'))
  const caps = [...new Set((data ?? []).flatMap((p: any) => p.capabilities))].sort() as string[]
  return (
    <div className="card" style={{ padding: 0, overflow: 'auto' }}>
      <table className="tbl"><thead><tr><th>Capacidade</th>{(data ?? []).map((p: any) => <th key={p.key}>{p.label}</th>)}</tr></thead><tbody>
        {caps.map(c => <tr key={c}><td className="mono small">{c}</td>{(data ?? []).map((p: any) => <td key={p.key}>{p.capabilities.includes(c) ? '✓' : ''}</td>)}</tr>)}
      </tbody></table>
    </div>
  )
}
