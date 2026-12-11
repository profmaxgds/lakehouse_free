import { useState } from 'react'
import { useAuth } from '../App'
import { Field, Modal, MultiSelect, PageHead, Tabs, useLoad, useToast, When } from '../components/ui'
import { api, fmtDate } from '../lib/api'

const FIELD_LABEL: Record<string, string> = { api_key: 'API key', username: 'Usuário', password: 'Senha', token: 'Token',
  client_id: 'Client ID', client_secret: 'Client secret', tenant_id: 'Tenant ID', key_id: 'Key ID (kid)',
  private_key: 'Chave privada (PEM) ou segredo HMAC', account_key: 'Account key do storage' }

export default function VaultsPage() {
  const [tab, setTab] = useState<'creds' | 'vaults'>('creds')
  return (
    <>
      <PageHead title="Cofres e credenciais" sub="Senhas e chaves ficam só no Azure Key Vault; a plataforma guarda apenas a referência"
        actions={<Tabs value={tab} onChange={setTab} items={[['creds', 'Credenciais'], ['vaults', 'Cofres']]} />} />
      <div className="content">{tab === 'creds' ? <Credentials /> : <Vaults />}</div>
    </>
  )
}

function Vaults() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/vaults'))
  const [edit, setEdit] = useState<any>(null)
  const [results, setResults] = useState<Record<number, any>>({})
  const test = async (v: any) => {
    setResults(r => ({ ...r, [v.id]: { testing: true } }))
    const r = await api.post(`/vaults/${v.id}/test`).catch(e => ({ ok: false, error: e.message }))
    setResults(x => ({ ...x, [v.id]: r }))
  }
  const save = async () => {
    try {
      if (edit.id) await api.put(`/vaults/${edit.id}`, edit)
      else await api.post('/vaults', edit)
      toast('cofre salvo'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}>
        <p className="muted small" style={{ flex: 1, margin: 0 }}>No AKS, use <b>Managed Identity / Workload Identity</b>: a identidade do pod recebe a função
          <i> Key Vault Secrets Officer</i> (ou <i>User</i> para só leitura) e nenhuma chave fica salva.</p>
        {can('manage_vaults') && <button className="primary" onClick={() => setEdit({ name: '', provider: 'azure_keyvault', vault_url: '', auth_mode: 'managed_identity', is_default: false })}>Conectar cofre</button>}
      </div>
      <div className="grid g2">
        {(data ?? []).map((v: any) => (
          <div className="card" key={v.id}>
            <div className="row"><h2 style={{ margin: 0, flex: 1 }}>{v.name}</h2>{v.is_default && <span className="badge brand">padrão</span>}
              <span className="badge">{v.provider === 'azure_keyvault' ? 'Azure Key Vault' : 'local (dev)'}</span></div>
            <div className="kv" style={{ marginTop: 12 }}>
              {v.provider === 'azure_keyvault' && <><div>URL</div><div className="mono">{v.config.vault_url}</div>
                <div>Autenticação</div><div>{v.config.auth_mode}</div>
                {v.config.client_id && <><div>Client ID</div><div className="mono">{v.config.client_id}</div></>}</>}
              {v.provider === 'local' && <><div>Aviso</div><div>cofre local cifrado no Postgres — use só em desenvolvimento</div></>}
            </div>
            {results[v.id] && !results[v.id].testing && <div className={`alert ${results[v.id].ok ? 'ok' : 'err'}`} style={{ marginTop: 10 }}>
              {results[v.id].ok ? `Conectado · ${results[v.id].secrets} segredo(s) visíveis` : results[v.id].error}</div>}
            <div className="row" style={{ marginTop: 12 }}>
              <button className="sm" onClick={() => test(v)} disabled={results[v.id]?.testing}>{results[v.id]?.testing ? 'Testando…' : 'Testar conexão'}</button>
              {can('manage_vaults') && <button className="sm" onClick={() => setEdit({ ...v, ...v.config, client_secret: '' })}>Editar</button>}
              {can('manage_vaults') && <button className="sm danger" onClick={() => confirm('Remover este cofre?') && api.del(`/vaults/${v.id}`).then(reload).catch(e => toast(e.message, true))}>Remover</button>}
            </div>
          </div>
        ))}
      </div>
      {edit && <Modal title={edit.id ? `Cofre ${edit.name}` : 'Conectar Azure Key Vault'} onClose={() => setEdit(null)}
        footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          <div className="grid g2">
            <Field label="Nome"><input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Tipo"><select value={edit.provider} onChange={e => setEdit({ ...edit, provider: e.target.value })}>
              <option value="azure_keyvault">Azure Key Vault</option><option value="local">Local (só desenvolvimento)</option></select></Field>
          </div>
          {edit.provider === 'azure_keyvault' && <>
            <Field label="URL do Key Vault" hint="https://<nome-do-cofre>.vault.azure.net/"><input className="mono" value={edit.vault_url ?? ''} onChange={e => setEdit({ ...edit, vault_url: e.target.value })} /></Field>
            <Field label="Autenticação"><select value={edit.auth_mode} onChange={e => setEdit({ ...edit, auth_mode: e.target.value })}>
              <option value="managed_identity">Managed Identity / Workload Identity (recomendado no AKS)</option>
              <option value="service_principal">Service Principal (tenant + client id + secret)</option>
              <option value="default">DefaultAzureCredential (variáveis de ambiente / az login)</option></select></Field>
            <div className="grid g2">
              {edit.auth_mode !== 'default' && <Field label="Client ID" hint={edit.auth_mode === 'managed_identity' ? 'da identidade gerenciada (user-assigned); vazio = system-assigned' : undefined}>
                <input className="mono" value={edit.client_id ?? ''} onChange={e => setEdit({ ...edit, client_id: e.target.value })} /></Field>}
              {edit.auth_mode === 'service_principal' && <Field label="Tenant ID"><input className="mono" value={edit.tenant_id ?? ''} onChange={e => setEdit({ ...edit, tenant_id: e.target.value })} /></Field>}
            </div>
            {edit.auth_mode === 'service_principal' && <Field label="Client secret" hint={edit.has_client_secret ? 'já configurado; preencha só para trocar' : 'gravado cifrado; nunca é exibido de novo'}>
              <input type="password" value={edit.client_secret ?? ''} onChange={e => setEdit({ ...edit, client_secret: e.target.value })} /></Field>}
          </>}
          <label className="check"><input type="checkbox" checked={edit.is_default} onChange={e => setEdit({ ...edit, is_default: e.target.checked })} /> Cofre padrão para novas credenciais</label>
        </div>
      </Modal>}
    </>
  )
}

function Credentials() {
  const { can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/credentials'))
  const vaults = useLoad(() => api.get('/vaults'))
  const kinds = useLoad(() => api.get('/credentials/kinds'))
  const groups = useLoad(() => api.get('/admin/groups'))
  const [edit, setEdit] = useState<any>(null)
  const [secretNames, setSecretNames] = useState<string[]>([])

  const startNew = () => {
    const def = (vaults.data ?? []).find((v: any) => v.is_default) ?? (vaults.data ?? [])[0]
    setEdit({ __new: true, name: '', vault_id: def?.id, kind: 'api_key', secret_name: '', use_existing_secret: false, value: {}, description: '', allowed_group_ids: [], expires_at: '' })
  }
  const loadNames = async (vid: number) => { try { setSecretNames((await api.get(`/vaults/${vid}/secrets`)).names) } catch (e: any) { toast(e.message, true) } }
  const save = async () => {
    const body = { ...edit, expires_at: edit.expires_at ? new Date(edit.expires_at).toISOString() : null }
    try {
      if (edit.__new) await api.post('/credentials', body)
      else await api.put(`/credentials/${edit.id}`, { description: body.description, allowed_group_ids: body.allowed_group_ids, expires_at: body.expires_at,
        value: Object.values(edit.value ?? {}).some(Boolean) ? edit.value : null })
      toast(edit.__new ? 'credencial criada; valor gravado no cofre' : 'credencial atualizada'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const fields: string[] = kinds.data?.[edit?.kind] ?? []
  const now = Date.now()
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><div style={{ flex: 1 }} />{can('manage_credentials') && <button className="primary" onClick={startNew}>Nova credencial</button>}</div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Nome</th><th>Tipo</th><th>Cofre / segredo</th><th>Uso restrito a</th><th>Expira</th><th>Atualizada</th><th /></tr></thead><tbody>
          {(data ?? []).map((c: any) => {
            const expired = c.expires_at && new Date(c.expires_at).getTime() < now
            return (
              <tr key={c.id}><td><b>{c.name}</b><div className="muted small">{c.description}</div></td><td><span className="badge">{c.kind}</span></td>
                <td className="mono small">{c.vault_name} / {c.secret_name}</td>
                <td className="small">{c.allowed_group_ids.map((id: number) => (groups.data ?? []).find((g: any) => g.id === id)?.name).join(', ') || 'todos'}</td>
                <td>{c.expires_at ? <span className={`badge ${expired ? 'failed' : ''}`}>{fmtDate(c.expires_at)}</span> : '—'}</td>
                <td><When v={c.updated_at} /></td>
                <td className="row">{can('manage_credentials') && <>
                  <button className="sm" onClick={() => setEdit({ ...c, value: {}, expires_at: c.expires_at ? c.expires_at.slice(0, 10) : '' })}>Editar / rotacionar</button>
                  <button className="sm danger" onClick={() => confirm('Remover a referência? O segredo continua no Key Vault.') && api.del(`/credentials/${c.id}`).then(reload).catch(e => toast(e.message, true))}>Remover</button></>}</td></tr>
            )
          })}
          {!(data ?? []).length && <tr><td colSpan={7} className="empty">Nenhuma credencial cadastrada.</td></tr>}
        </tbody></table>
      </div>
      {edit && <Modal title={edit.__new ? 'Nova credencial' : `Credencial ${edit.name}`} onClose={() => setEdit(null)}
        footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          {edit.__new && <>
            <div className="grid g2">
              <Field label="Nome" hint="ex.: crowdstrike-api, qualys-svc"><input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
              <Field label="Tipo"><select value={edit.kind} onChange={e => setEdit({ ...edit, kind: e.target.value, value: {} })}>
                {Object.keys(kinds.data ?? {}).map(k => <option key={k}>{k}</option>)}</select></Field>
            </div>
            <div className="grid g2">
              <Field label="Cofre"><select value={edit.vault_id} onChange={e => setEdit({ ...edit, vault_id: Number(e.target.value) })}>
                {(vaults.data ?? []).map((v: any) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
              <Field label="Nome do segredo no Key Vault" hint="vazio = lake-<nome>"><input className="mono" value={edit.secret_name} list="secret-names" onChange={e => setEdit({ ...edit, secret_name: e.target.value })} />
                <datalist id="secret-names">{secretNames.map(n => <option key={n} value={n} />)}</datalist></Field>
            </div>
            <label className="check"><input type="checkbox" checked={edit.use_existing_secret} onChange={e => { setEdit({ ...edit, use_existing_secret: e.target.checked }); if (e.target.checked) loadNames(edit.vault_id) }} />
              Vincular a um segredo que já existe no Key Vault (não grava nada)</label>
          </>}
          {!edit.use_existing_secret && <div className="card soft">
            <h3>{edit.__new ? 'Valor do segredo' : 'Rotacionar (deixe vazio para manter)'}</h3>
            <div className="grid g2">{fields.map(f => (
              <Field key={f} label={FIELD_LABEL[f] ?? f}>{f === 'private_key'
                ? <textarea value={edit.value?.[f] ?? ''} onChange={e => setEdit({ ...edit, value: { ...edit.value, [f]: e.target.value } })} />
                : <input type={/secret|password|key|token/.test(f) && f !== 'key_id' ? 'password' : 'text'} autoComplete="off" value={edit.value?.[f] ?? ''} onChange={e => setEdit({ ...edit, value: { ...edit.value, [f]: e.target.value } })} />}</Field>
            ))}</div>
            <p className="muted small" style={{ marginBottom: 0 }}>O valor vai direto para o cofre e nunca mais é exibido pela plataforma.</p>
          </div>}
          <Field label="Descrição"><input value={edit.description ?? ''} onChange={e => setEdit({ ...edit, description: e.target.value })} /></Field>
          <div className="grid g2">
            <Field label="Expira em"><input type="date" value={edit.expires_at ?? ''} onChange={e => setEdit({ ...edit, expires_at: e.target.value })} /></Field>
          </div>
          <Field label="Grupos que podem usar" hint="vazio = qualquer engenheiro de dados pode escolher esta credencial em um conector">
            <MultiSelect options={groups.data ?? []} value={edit.allowed_group_ids ?? []} onChange={v => setEdit({ ...edit, allowed_group_ids: v })} /></Field>
        </div>
      </Modal>}
    </>
  )
}
