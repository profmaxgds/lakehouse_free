import { useState } from 'react'
import { Field, Modal, PageHead, useLoad, useToast } from '../components/ui'
import { api } from '../lib/api'

export default function StoragePage() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/storages'))
  const creds = useLoad(() => api.get('/credentials'))
  const [edit, setEdit] = useState<any>(null)
  const [res, setRes] = useState<Record<number, any>>({})

  const save = async () => {
    try {
      if (edit.id) await api.put(`/storages/${edit.id}`, edit)
      else await api.post('/storages', edit)
      toast('storage salvo'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const test = async (s: any) => {
    setRes(r => ({ ...r, [s.id]: { testing: true } }))
    const r = await api.post(`/storages/${s.id}/test`).catch(e => ({ ok: false, error: e.message }))
    setRes(x => ({ ...x, [s.id]: r }))
  }
  return (
    <>
      <PageHead title="Storage" sub="Onde as tabelas Delta são gravadas: ADLS Gen2 (abfss://)"
        actions={<button className="primary" onClick={() => setEdit({ name: '', kind: 'adls', account: '', container: 'lake', base_path: '', auth_mode: 'workload_identity', is_default: false })}>Novo storage</button>} />
      <div className="content">
        <div className="grid g2">
          {(data ?? []).map((s: any) => (
            <div className="card" key={s.id}>
              <div className="row"><h2 style={{ margin: 0, flex: 1 }}>{s.name}</h2>{s.is_default && <span className="badge brand">padrão</span>}<span className="badge">{s.kind === 'adls' ? 'ADLS Gen2' : 'local'}</span></div>
              <div className="kv" style={{ marginTop: 12 }}>
                <div>Caminho base</div><div className="mono small">{s.base_path ?? s.error}</div>
                {s.kind === 'adls' && <><div>Autenticação</div><div>{s.config.auth_mode}</div>
                  <div>Notebooks</div><div>{s.config.access_mode === 'governado' ? 'governado (SAS temporário)' : 'identidade do cluster'}</div></>}
              </div>
              {res[s.id] && !res[s.id].testing && <div className={`alert ${res[s.id].ok ? 'ok' : 'err'}`} style={{ marginTop: 10 }}>
                {res[s.id].ok ? `Gravação e leitura OK em ${res[s.id].path}` : res[s.id].error}</div>}
              <div className="row" style={{ marginTop: 12 }}>
                <button className="sm" onClick={() => test(s)} disabled={res[s.id]?.testing}>{res[s.id]?.testing ? 'Testando…' : 'Testar gravação'}</button>
                <button className="sm" onClick={() => setEdit({ id: s.id, name: s.name, kind: s.kind, is_default: s.is_default, ...s.config })}>Editar</button>
              </div>
            </div>
          ))}
        </div>
        <div className="card" style={{ marginTop: 16 }}>
          <h2>Como os dados ficam organizados</h2>
          <pre className="mono" style={{ margin: 0 }}>{`abfss://<contêiner>@<conta>.dfs.core.windows.net/<caminho base>/
  <catálogo>/<schema>/<tabela>/      ← uma pasta Delta por tabela
  ex.: seguranca/bronze_crowdstrike/hosts/
       seguranca/gold/ativo_360/`}</pre>
          <p className="small muted">Azure Files guarda os notebooks (volume do JupyterHub) e Disk/Elastic SAN serve o disco local dos workers Spark e do PostgreSQL. As tabelas ficam sempre no ADLS Gen2.</p>
        </div>
      </div>
      {edit && <Modal title={edit.id ? `Storage ${edit.name}` : 'Novo storage'} onClose={() => setEdit(null)}
        footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          <div className="grid g2">
            <Field label="Nome"><input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Tipo"><select value={edit.kind} onChange={e => setEdit({ ...edit, kind: e.target.value })}><option value="adls">ADLS Gen2</option><option value="local">Pasta local (dev)</option></select></Field>
          </div>
          {edit.kind === 'adls' ? <>
            <div className="grid g3">
              <Field label="Conta de armazenamento"><input className="mono" value={edit.account ?? ''} onChange={e => setEdit({ ...edit, account: e.target.value })} /></Field>
              <Field label="Contêiner"><input className="mono" value={edit.container ?? ''} onChange={e => setEdit({ ...edit, container: e.target.value })} /></Field>
              <Field label="Caminho base (opcional)"><input className="mono" value={edit.base_path ?? ''} onChange={e => setEdit({ ...edit, base_path: e.target.value })} /></Field>
            </div>
            <Field label="Autenticação do Spark no ADLS"><select value={edit.auth_mode} onChange={e => setEdit({ ...edit, auth_mode: e.target.value })}>
              <option value="workload_identity">Workload Identity do AKS (recomendado)</option>
              <option value="managed_identity">Managed Identity da VM/nó</option>
              <option value="service_principal">Service Principal (credencial do cofre)</option>
              <option value="account_key">Account key (credencial do cofre)</option></select></Field>
            <div className="grid g2">
              {['managed_identity', 'workload_identity'].includes(edit.auth_mode) && <>
                <Field label="Client ID da identidade"><input className="mono" value={edit.client_id ?? ''} onChange={e => setEdit({ ...edit, client_id: e.target.value })} /></Field>
                <Field label="Tenant ID"><input className="mono" value={edit.tenant_id ?? ''} onChange={e => setEdit({ ...edit, tenant_id: e.target.value })} /></Field></>}
              {['service_principal', 'account_key'].includes(edit.auth_mode) && <Field label="Credencial do cofre">
                <select value={edit.credential_id ?? ''} onChange={e => setEdit({ ...edit, credential_id: Number(e.target.value) || null })}>
                  <option value="">—</option>{(creds.data ?? []).filter((c: any) => c.kind === (edit.auth_mode === 'account_key' ? 'account_key' : 'service_principal'))
                    .map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>}
            </div>
            <Field label="Acesso dos notebooks aos arquivos" hint="o SQL e os conectores sempre passam pela plataforma">
              <select value={edit.access_mode ?? 'identidade_do_servidor'} onChange={e => setEdit({ ...edit, access_mode: e.target.value })}>
                <option value="identidade_do_servidor">Identidade do cluster (padrão)</option>
                <option value="governado">Governado: SAS temporário por tabela (credential vending)</option></select></Field>
            {edit.access_mode === 'governado' && <div className="alert info-box small">
              No modo governado o Spark dos notebooks não tem acesso próprio ao contêiner: a cada consulta autorizada a plataforma
              emite um SAS de delegação de usuário (15 min, só leitura ou leitura e escrita) apenas para a pasta da tabela.
              Tabelas com filtro de linha ou máscara são calculadas pela plataforma. A identidade precisa também da função
              <b> Storage Blob Delegator</b> na conta. Retire do Spark dos notebooks a identidade com acesso ao contêiner.</div>}
            <p className="small muted">A identidade precisa da função <b>Storage Blob Data Contributor</b> no contêiner. Usuários nunca recebem chave da conta.</p>
          </> : <Field label="Pasta" hint="dentro dos contêineres Spark e da API"><input className="mono" value={edit.path ?? '/data/lake'} onChange={e => setEdit({ ...edit, path: e.target.value })} /></Field>}
          <label className="check"><input type="checkbox" checked={edit.is_default} onChange={e => setEdit({ ...edit, is_default: e.target.checked })} /> Storage padrão para novos catálogos</label>
        </div>
      </Modal>}
    </>
  )
}
