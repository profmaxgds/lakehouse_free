import { useEffect, useState } from 'react'
import { useAuth } from '../App'
import CodeEditor from '../components/CodeEditor'
import { Field, Modal, PageHead, ResultGrid, Status, Tabs, useLoad, useToast, When } from '../components/ui'
import { api, fmtNum } from '../lib/api'
import { fmtBytes, RunActions, RunProgress, RunStreams } from '../components/Ingest'

const CRON_HINT = 'ex.: 0 */2 * * * (a cada 2h) · 30 6 * * * (6h30 diário) · vazio = só manual'

type ConnKind = 'http' | 'jdbc' | 'files' | 'events'
const PAGE: Record<string, { title: string; sub: string; newLabel: string }> = {
  http: { title: 'Conectores de API', sub: 'Tanium, Qualys, CrowdStrike, Defender, Trend Micro, CMDB e qualquer API REST', newLabel: 'Novo conector' },
  jdbc: { title: 'Bancos de dados', sub: 'PostgreSQL, SQL Server, MySQL e Oracle via JDBC no cluster Spark', newLabel: 'Novo banco' },
  files: { title: 'Arquivos e eventos', sub: 'Pastas que recebem arquivos (só os novos entram, uma única vez) e fluxos de eventos do Event Hubs ou Kafka', newLabel: 'Nova pasta de arquivos' },
}

export default function ConnectorsPage({ kind }: { kind: 'http' | 'jdbc' | 'files' }) {
  const { can } = useAuth()
  const toast = useToast()
  const list = useLoad(async () => kind === 'files'
    ? [...await api.get('/connectors?kind=files'), ...await api.get('/connectors?kind=events')]
    : api.get(`/connectors?kind=${kind}`), [kind])
  const [filesOf, setFilesOf] = useState<any>(null)
  const meta = useLoad(() => api.get('/connectors/meta'))
  const [edit, setEdit] = useState<any>(null)
  const [runsOf, setRunsOf] = useState<any>(null)

  useEffect(() => {
    const t = setInterval(() => { if ((list.data ?? []).some((c: any) => ['queued', 'running'].includes(c.last_run?.status))) list.reload() }, 3000)
    return () => clearInterval(t)
  }, [list])

  const runNow = async (c: any, streams?: string) => {
    try { await api.post(`/connectors/${c.id}/run`, streams ? { streams } : {}); toast(`execução de ${c.name} enviada${streams ? ` (${streams})` : ''}`); list.reload() } catch (e: any) { toast(e.message, true) }
  }
  const page = PAGE[kind]
  return (
    <>
      <PageHead title={page.title} sub={page.sub}
        actions={can('manage_connectors') && meta.data && <>
          {kind === 'files' && <button onClick={() => setEdit({ __new: true, kind: 'events' })}>Novo fluxo de eventos</button>}
          <button className="primary" onClick={() => setEdit({ __new: true, kind })}>{page.newLabel}</button></>} />
      <div className="content">
        <div className="card" style={{ padding: 0 }}>
          <table className="tbl">
            <thead><tr><th>Nome</th><th>Destino</th><th>Agenda</th><th>Última execução</th><th>Registros</th><th>Status</th><th /></tr></thead>
            <tbody>
              {(list.data ?? []).map((c: any) => (
                <tr key={c.id}>
                  <td><b>{c.name}</b>{!c.enabled && <span className="badge" style={{ marginLeft: 6 }}>desativado</span>}
                    <div className="muted small">{kind === 'files' && <span className="badge" style={{ marginRight: 4 }}>{c.kind === 'events' ? 'eventos' : 'arquivos'}</span>}
                      {c.template ? meta.data?.templates[c.kind]?.[c.template]?.label ?? c.template : 'personalizado'} · v{c.version}
                      {c.config?.continuous && <span className="badge brand" style={{ marginLeft: 4 }}>contínuo</span>}</div></td>
                  <td className="mono small">{c.target_catalog}.{c.target_schema}</td>
                  <td className="mono small">{c.config?.continuous ? 'contínuo (30 s)' : c.schedule_cron || 'manual'}</td>
                  <td><When v={c.last_run?.finished_at ?? c.last_run?.created_at} /></td>
                  <td>{c.last_run ? fmtNum(c.last_run.rows) : '—'}</td>
                  <td><Status s={c.last_run?.status} />
                    {c.last_run?.status === 'running' && <RunProgress compact run={c.last_run} />}
                    {c.last_run?.status === 'queued' && c.last_run?.not_before && <div className="muted small">nova tentativa às {new Date(c.last_run.not_before).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}</div>}</td>
                  <td className="row" style={{ justifyContent: 'flex-end' }}>
                    <button className="sm" onClick={() => runNow(c)}>Executar</button>
                    {c.kind === 'files' && <button className="sm" onClick={() => setFilesOf(c)}>Arquivos</button>}
                    {['http', 'jdbc'].includes(c.kind) && <button className="sm ghost" title="Executar só alguns endpoints (vírgulas, curingas * e exclusão com -)" onClick={() => {
                      const s = prompt('Quais endpoints executar? Ex.: hosts*,-hosts_antigos  (vírgulas, curinga * e exclusão com -)')
                      if (s && s.trim()) runNow(c, s.trim())
                    }}>Só alguns…</button>}
                    <button className="sm" onClick={() => setRunsOf(c)}>Execuções</button>
                    {can('manage_connectors') && <button className="sm" onClick={() => setEdit(c)}>Editar</button>}
                  </td>
                </tr>
              ))}
              {!(list.data ?? []).length && <tr><td colSpan={7} className="empty">Nenhum cadastrado ainda.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
      {edit && meta.data && <ConnectorEditor initial={edit} meta={meta.data} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); list.reload() }} />}
      {runsOf && <RunsModal conn={runsOf} onClose={() => setRunsOf(null)} />}
      {filesOf && <FilesManifest conn={filesOf} onClose={() => setFilesOf(null)} />}
    </>
  )
}

/* ------------------------------------------------------------------------ editor */
function ConnectorEditor({ initial, meta, onClose, onSaved }: { initial: any; meta: any; onClose: () => void; onSaved: () => void }) {
  const toast = useToast()
  const kind: ConnKind = initial.kind
  const creds = useLoad(() => api.get('/credentials'))
  const isNew = !!initial.__new
  const [c, setC] = useState<any>(() => isNew ? {
    name: '', kind, template: null, description: '', config: DEFAULT_CONFIG(kind, meta),
    credential_id: null, target_catalog: 'seguranca', target_schema: '', table_prefix: '', write_mode: 'append', schedule_cron: '', enabled: true,
  } : JSON.parse(JSON.stringify(initial)))
  const [tab, setTab] = useState<'geral' | 'origem' | 'gravacao' | 'execucao' | 'json' | 'teste' | 'versoes'>(isNew ? 'geral' : 'origem')
  const [jsonText, setJsonText] = useState('')
  const [test, setTest] = useState<any>(null)
  const [testing, setTesting] = useState(false)

  const cfg = c.config
  const setCfg = (patch: any) => setC({ ...c, config: { ...cfg, ...patch } })
  const templates = meta.templates[kind] as Record<string, any>

  const applyTemplate = (key: string) => {
    const t = templates[key]
    if (!t) return setC({ ...c, template: null })
    setC({ ...c, template: key, config: JSON.parse(JSON.stringify(t.config)), target_schema: c.target_schema || t.target_schema || '',
      name: c.name || key.replace(/_/g, '-') })
  }

  useEffect(() => { if (tab === 'json') setJsonText(JSON.stringify(cfg, null, 2)) }, [tab]) // eslint-disable-line

  const commitJson = () => {
    try { setC({ ...c, config: JSON.parse(jsonText) }); toast('JSON aplicado') } catch (e: any) { toast('JSON inválido: ' + e.message, true) }
  }

  const save = async () => {
    const body = { ...c, schedule_cron: c.schedule_cron || null, table_prefix: c.table_prefix || null }
    delete body.__new
    try {
      if (isNew) await api.post('/connectors', body)
      else await api.put(`/connectors/${c.id}`, body)
      toast('conector salvo (nova versão registrada)')
      onSaved()
    } catch (e: any) { toast(e.message, true) }
  }
  const runTest = async (endpoint?: string) => {
    setTesting(true); setTest(null); setTab('teste')
    try { setTest(await api.post('/connectors/test', { kind, config: cfg, credential_id: c.credential_id, endpoint })) }
    catch (e: any) { setTest({ ok: false, error: e.message }) } finally { setTesting(false) }
  }
  const remove = async () => {
    if (!confirm(`Remover o conector ${c.name}? As tabelas já gravadas continuam no catálogo.`)) return
    try { await api.del(`/connectors/${c.id}`); onSaved() } catch (e: any) { toast(e.message, true) }
  }

  const neededKind = c.template ? templates[c.template]?.credential_kind : undefined
  return (
    <Modal wide title={isNew ? 'Novo conector' : `Conector ${c.name}`} onClose={onClose} footer={<>
      {!isNew && <button className="danger" onClick={remove} style={{ marginRight: 'auto' }}>Remover</button>}
      <button onClick={() => runTest()} disabled={testing}>{testing ? 'Testando…' : 'Testar conexão'}</button>
      <button onClick={onClose}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
      <Tabs value={tab} onChange={setTab} items={[['geral', 'Geral e destino'], ['origem', ORIGIN_LABEL[kind]], ['json', 'Avançado (JSON)'], ['teste', 'Teste'], ...(isNew ? [] : [['gravacao', 'Gravação e incremental'], ['execucao', 'Execução'], ['versoes', 'Versões']] as any)]} />

      {tab === 'geral' && <div className="stack">
        <div className="grid g2">
          <Field label="Modelo" hint="preenche autenticação, endpoints e paginação; tudo continua editável">
            <select value={c.template ?? ''} onChange={e => applyTemplate(e.target.value)}>
              <option value="">— personalizado —</option>
              {Object.entries(Object.entries(templates).reduce((acc: Record<string, [string, any][]>, [k, t]: any) => {
                const g = t.category || 'Outros'; (acc[g] = acc[g] || []).push([k, t]); return acc
              }, {})).sort(([a], [b]) => a.localeCompare(b)).map(([g, items]) => (
                <optgroup key={g} label={g}>{items.map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</optgroup>
              ))}
            </select></Field>
          <Field label="Nome"><input value={c.name} onChange={e => setC({ ...c, name: e.target.value })} disabled={!isNew} /></Field>
        </div>
        {c.template && templates[c.template]?.pattern && <div className="alert info-box"><b>{kind === 'http' ? 'Padrão da API' : 'Como funciona'}:</b> {templates[c.template].pattern}</div>}
        <Field label="Descrição"><input value={c.description ?? ''} onChange={e => setC({ ...c, description: e.target.value })} /></Field>
        <Field label="Credencial do cofre" hint={neededKind ? `este modelo espera uma credencial do tipo ${neededKind}` : 'a senha nunca aparece aqui: só o nome da credencial'}>
          <select value={c.credential_id ?? ''} onChange={e => setC({ ...c, credential_id: Number(e.target.value) || null })}>
            <option value="">— sem credencial —</option>
            {(creds.data ?? []).map((x: any) => <option key={x.id} value={x.id}>{x.name} ({x.kind} · {x.vault_name})</option>)}
          </select></Field>
        <h3 style={{ marginTop: 8 }}>Destino</h3>
        <div className="grid g3">
          <Field label="Catálogo"><input value={c.target_catalog} onChange={e => setC({ ...c, target_catalog: e.target.value })} /></Field>
          <Field label="Schema" hint="criado automaticamente se não existir"><input value={c.target_schema} onChange={e => setC({ ...c, target_schema: e.target.value })} /></Field>
          <Field label="Prefixo das tabelas (opcional)"><input value={c.table_prefix ?? ''} onChange={e => setC({ ...c, table_prefix: e.target.value })} /></Field>
        </div>
        <div className="grid g3">
          <Field label="Modo de gravação padrão" hint={meta.write_mode_help?.[c.write_mode]}><select value={c.write_mode} onChange={e => setC({ ...c, write_mode: e.target.value })}>
            {Object.entries(meta.write_modes).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}</select></Field>
          {['files', 'events'].includes(kind) && cfg.continuous
            ? <Field label="Agenda" hint="modo contínuo: verifica de novo assim que a execução anterior termina (a cada 30 s)"><input disabled value="contínuo" /></Field>
            : <Field label="Agenda (cron)" hint={CRON_HINT}><input className="mono" value={c.schedule_cron ?? ''} onChange={e => setC({ ...c, schedule_cron: e.target.value })} /></Field>}
          <Field label="Situação"><label className="check" style={{ marginTop: 8 }}><input type="checkbox" checked={c.enabled} onChange={e => setC({ ...c, enabled: e.target.checked })} /> Ativo</label></Field>
        </div>
        {['files', 'events'].includes(kind) && <label className="check"><input type="checkbox" checked={!!cfg.continuous} onChange={e => setCfg({ continuous: e.target.checked })} /> Modo contínuo (processa assim que chega, sem agenda)</label>}
        {c.write_mode === 'merge' && ['http', 'files'].includes(kind) && <Field label="Chaves padrão para atualizar" hint="colunas que identificam o registro, separadas por vírgula (ex.: id). Cada endpoint pode ter as suas.">
          <input className="mono" value={(cfg.merge_keys ?? []).join(', ')} onChange={e => setCfg({ merge_keys: splitKeys(e.target.value) })} /></Field>}
        {['http', 'jdbc'].includes(kind) && <p className="muted small" style={{ margin: 0 }}>Cada endpoint pode sobrescrever o modo na aba “{ORIGIN_LABEL[kind]}”. Os modelos já vêm com o modo recomendado.</p>}
      </div>}

      {tab === 'origem' && (kind === 'http' ? <HttpSourceForm cfg={cfg} setCfg={setCfg} meta={meta} onTest={runTest} connMode={c.write_mode} />
        : kind === 'jdbc' ? <JdbcSourceForm cfg={cfg} setCfg={setCfg} meta={meta} connMode={c.write_mode} />
        : kind === 'files' ? <FileSourceForm cfg={cfg} setCfg={setCfg} />
        : <EventSourceForm cfg={cfg} setCfg={setCfg} />)}
      {tab === 'gravacao' && (['http', 'jdbc'].includes(kind) ? <WriteAndState conn={c} meta={meta} /> : <StreamState conn={c} />)}

      {tab === 'json' && <div className="stack">
        <p className="muted small">Configuração completa do conector. Use para campos avançados (detalhe em duas etapas, headers, corpo de GraphQL, flatten_level, merge_keys).</p>
        <div style={{ height: 420, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor language="json" value={jsonText} onChange={setJsonText} /></div>
        <div><button onClick={commitJson}>Aplicar JSON</button></div>
      </div>}

      {tab === 'teste' && <div className="stack">
        {testing && <div className="muted">Chamando a fonte…</div>}
        {test && (test.ok ? <>
          <div className="alert ok">{test.message ?? <>Conexão OK{test.endpoint ? ` · endpoint ${test.endpoint}` : ''} · {test.count ?? test.sample?.length} registro(s) de amostra</>}</div>
          <SampleTable rows={test.sample ?? []} />
        </> : <div className="alert err" style={{ whiteSpace: 'pre-wrap' }}>{test.error}</div>)}
        {!test && !testing && <div className="empty">Clique em “Testar conexão”. Nada é gravado no teste.</div>}
      </div>}

      {tab === 'execucao' && <ExecutionForm conn={c} meta={meta} onSaved={(x: any) => setC({ ...c, config: x.config, execution: x.execution, version: x.version })} />}
      {tab === 'versoes' && <Versions id={c.id} onReverted={onSaved} />}
    </Modal>
  )
}

function SampleTable({ rows }: { rows: any[] }) {
  if (!rows.length) return <div className="empty">A fonte respondeu sem registros.</div>
  const cols = [...new Set(rows.flatMap(r => Object.keys(r)))].slice(0, 30)
  return <div className="card" style={{ padding: 0, maxHeight: 400, overflow: 'auto' }}>
    <ResultGrid columns={cols.map(n => ({ name: n }))} rows={rows.map(r => cols.map(k => r[k]))} />
  </div>
}

const AUTH_FIELDS: Record<string, [string, string, string?][]> = {
  api_key: [['header_name', 'Nome do header', 'Authorization, X-Api-Key, session…'], ['prefix', 'Prefixo do valor', 'ex.: "Bearer " ou "Token "'], ['location', 'Onde enviar', 'header ou query'], ['param_name', 'Nome do parâmetro (se query)']],
  basic: [],
  bearer: [],
  oauth2_client_credentials: [['token_url', 'URL do token'], ['scope', 'Escopo'], ['audience', 'Audience'], ['client_auth', 'Envio do client', 'body ou basic']],
  azure_ad: [['tenant_id', 'Tenant ID', 'ou dentro da credencial'], ['scope', 'Escopo', 'https://api.securitycenter.microsoft.com/.default']],
  jwt: [['algorithm', 'Algoritmo', 'RS256 ou HS256'], ['iss', 'Issuer (iss)'], ['sub', 'Subject (sub)'], ['aud', 'Audience (aud)'], ['ttl_seconds', 'Validade (s)'], ['token_url', 'URL de troca (opcional)', 'se a API troca o JWT por access token'], ['header_name', 'Header', 'Authorization'], ['prefix', 'Prefixo', 'Bearer ']],
  session_login: [['login_url', 'URL de login'], ['token_path', 'Caminho do token na resposta', 'data.session'], ['header_name', 'Header da sessão', 'session'], ['ttl_seconds', 'Validade (s)']],
  headers: [],
  cortex_xdr_advanced: [],
  duo_hmac: [],
  aws_sigv4: [['region', 'Região', 'ex.: us-east-1'], ['service', 'Serviço', 'ex.: securityhub, guardduty']],
  none: [],
}

function HeadersAuth({ auth, setAuth }: { auth: any; setAuth: (p: any) => void }) {
  const [text, setText] = useState(JSON.stringify(auth.headers ?? {}, null, 2))
  return (
    <Field label="Headers (JSON)" hint='valores com {campo} vêm da credencial, ex.: {"X-ApiKeys": "accessKey={access_key}; secretKey={secret_key}"}'>
      <textarea className="mono" value={text} onChange={e => setText(e.target.value)}
        onBlur={() => { try { setAuth({ headers: JSON.parse(text || '{}') }) } catch { /* corrigir antes */ } }} />
    </Field>
  )
}

function HttpSourceForm({ cfg, setCfg, meta, onTest, connMode }: { cfg: any; setCfg: (p: any) => void; meta: any; onTest: (ep?: string) => void; connMode: string }) {
  const auth = cfg.auth ?? { type: 'none' }
  const eps: any[] = cfg.endpoints ?? []
  const setAuth = (p: any) => setCfg({ auth: { ...auth, ...p } })
  const setEp = (i: number, p: any) => setCfg({ endpoints: eps.map((e, j) => j === i ? { ...e, ...p } : e) })
  return (
    <div className="stack">
      <div className="grid g3">
        <Field label="URL base"><input className="mono" value={cfg.base_url ?? ''} onChange={e => setCfg({ base_url: e.target.value })} /></Field>
        <Field label="Limite (requisições/min)"><input type="number" value={cfg.rate_limit_per_min ?? ''} onChange={e => setCfg({ rate_limit_per_min: Number(e.target.value) || null })} /></Field>
        <Field label="Timeout (s)"><input type="number" value={cfg.timeout ?? 60} onChange={e => setCfg({ timeout: Number(e.target.value) })} /></Field>
      </div>
      <label className="check"><input type="checkbox" checked={cfg.verify_ssl !== false} onChange={e => setCfg({ verify_ssl: e.target.checked })} /> Validar certificado TLS</label>
      <label className="check" title="Por segurança, conectores não chamam a própria máquina (localhost) nem os serviços de metadados da nuvem"><input type="checkbox" checked={!!cfg.allow_loopback} onChange={e => setCfg({ allow_loopback: e.target.checked })} /> Permitir localhost (API rodando na mesma máquina)</label>
      <h3>Autenticação</h3>
      <div className="grid g3">
        <Field label="Tipo"><select value={auth.type} onChange={e => setAuth({ type: e.target.value })}>
          {Object.entries(meta.auth_types).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}</select></Field>
        {(AUTH_FIELDS[auth.type] ?? []).map(([k, l, h]) => (
          <Field key={k} label={l} hint={h}><input value={auth[k] ?? ''} onChange={e => setAuth({ [k]: e.target.value })} /></Field>
        ))}
      </div>
      {auth.type === 'headers' && <HeadersAuth auth={auth} setAuth={setAuth} />}
      {auth.type === 'cortex_xdr_advanced' && <p className="muted small">A credencial precisa dos campos <code>key_id</code> e <code>api_key</code>. A cada chamada o conector gera nonce e timestamp e envia o hash SHA-256.</p>}
      {auth.type === 'duo_hmac' && <p className="muted small">A credencial precisa de <code>integration_key</code> e <code>secret_key</code>. Cada chamada é assinada com HMAC-SHA512.</p>}
      {auth.type === 'aws_sigv4' && <p className="muted small">A credencial precisa de <code>access_key_id</code> e <code>secret_access_key</code> (e <code>session_token</code> se for temporária).</p>}
      <p className="muted small">Os valores secretos (chave, senha, client secret, chave privada) vêm da credencial do cofre escolhida na aba Geral.
        Nos parâmetros e no corpo valem marcadores: <code>{'{watermark}'}</code>, <code>{'{{now-7d/d|yyyy-MM-dd}}'}</code> (date math do Elastic), <code>{'{{watermark|epoch_second}}'}</code> e, em janelas de tempo, <code>{'{window_start}'}</code>/<code>{'{window_end}'}</code>.</p>

      <div className="row"><h3 style={{ margin: 0, flex: 1 }}>Endpoints ({eps.length})</h3>
        <button className="sm" onClick={() => setCfg({ endpoints: [...eps, { name: `endpoint_${eps.length + 1}`, path: '/', method: 'GET', records_path: '', target_table: '', pagination: { type: 'none' } }] })}>+ Endpoint</button></div>
      {eps.map((ep, i) => <EndpointCard key={i} ep={ep} meta={meta} connMode={connMode} onChange={p => setEp(i, p)} onRemove={() => setCfg({ endpoints: eps.filter((_, j) => j !== i) })} onTest={() => onTest(ep.name)} />)}
    </div>
  )
}

function EndpointCard({ ep, meta, onChange, onRemove, onTest, connMode }: { ep: any; meta: any; onChange: (p: any) => void; onRemove: () => void; onTest: () => void; connMode: string }) {
  const effMode = ep.write_mode || connMode
  const pag = ep.pagination ?? { type: 'none' }
  const inc = ep.incremental ?? {}
  const setPag = (p: any) => onChange({ pagination: { ...pag, ...p } })
  const setInc = (p: any) => { const v = { ...inc, ...p }; onChange({ incremental: v.field || v.param ? v : undefined }) }
  const [adv, setAdv] = useState(false)
  const [paramsText, setParamsText] = useState(JSON.stringify(ep.params ?? {}, null, 2))
  return (
    <div className="endpoint-card">
      <div className="grid g4">
        <Field label="Nome"><input value={ep.name} onChange={e => onChange({ name: e.target.value })} /></Field>
        <Field label="Método"><select value={ep.method ?? 'GET'} onChange={e => onChange({ method: e.target.value })}><option>GET</option><option>POST</option></select></Field>
        <Field label="Caminho"><input className="mono" value={ep.path} onChange={e => onChange({ path: e.target.value })} /></Field>
        <Field label="Tabela de destino"><input value={ep.target_table ?? ''} placeholder={ep.name} onChange={e => onChange({ target_table: e.target.value })} /></Field>
      </div>
      <div className="grid g4" style={{ marginTop: 8 }}>
        <Field label="Caminho dos registros" hint="ex.: data, value, resources, items"><input className="mono" value={ep.records_path ?? ''} onChange={e => onChange({ records_path: e.target.value })} /></Field>
        <Field label="Formato"><select value={ep.format ?? 'json'} onChange={e => onChange({ format: e.target.value })}><option>json</option><option>xml</option></select></Field>
        <Field label="Paginação"><select value={pag.type} onChange={e => setPag({ type: e.target.value })}>
          {Object.entries(meta.pagination_types).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="Modo de gravação"><select value={ep.write_mode ?? ''} onChange={e => onChange({ write_mode: e.target.value || undefined })}>
          <option value="">padrão do conector ({meta.write_modes[connMode]})</option>{Object.entries(meta.write_modes).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}</select></Field>
      </div>
      {effMode === 'merge' && <div className="grid g2" style={{ marginTop: 8 }}>
        <Field label="Chaves para atualizar" hint="coluna(s) que identificam o registro na tabela, ex.: device_id · sys_id · id. Use “Testar este endpoint” para ver os nomes.">
          <input className="mono" value={(ep.merge_keys ?? []).join(', ')} onChange={e => onChange({ merge_keys: splitKeys(e.target.value) })} /></Field>
      </div>}
      <div className="grid g4" style={{ marginTop: 8 }}>
        {pag.type === 'offset' && <><Field label="Parâm. offset"><input value={pag.offset_param ?? 'offset'} onChange={e => setPag({ offset_param: e.target.value })} /></Field>
          <Field label="Parâm. limit"><input value={pag.limit_param ?? 'limit'} onChange={e => setPag({ limit_param: e.target.value })} /></Field>
          <Field label="Tamanho"><input type="number" value={pag.limit ?? 100} onChange={e => setPag({ limit: Number(e.target.value) })} /></Field></>}
        {pag.type === 'page' && <><Field label="Parâm. página"><input value={pag.page_param ?? 'page'} onChange={e => setPag({ page_param: e.target.value })} /></Field>
          <Field label="Parâm. tamanho"><input value={pag.size_param ?? 'size'} onChange={e => setPag({ size_param: e.target.value })} /></Field>
          <Field label="Tamanho"><input type="number" value={pag.size ?? 100} onChange={e => setPag({ size: Number(e.target.value) })} /></Field>
          <Field label="Primeira página"><input type="number" value={pag.start ?? 1} onChange={e => setPag({ start: Number(e.target.value) })} /></Field></>}
        {pag.type === 'cursor' && <><Field label="Parâm. cursor"><input value={pag.cursor_param ?? 'cursor'} onChange={e => setPag({ cursor_param: e.target.value })} /></Field>
          <Field label="Caminho do próximo cursor"><input className="mono" value={pag.cursor_path ?? ''} onChange={e => setPag({ cursor_path: e.target.value })} /></Field>
          <Field label="Cursor no corpo (GraphQL)"><label className="check" style={{ marginTop: 8 }}><input type="checkbox" checked={!!pag.in_body} onChange={e => setPag({ in_body: e.target.checked })} /> sim</label></Field></>}
        {pag.type === 'next_url' && <Field label="Caminho da próxima URL" hint="ex.: @odata.nextLink, links.next"><input className="mono" value={pag.next_url_path ?? ''} onChange={e => setPag({ next_url_path: e.target.value })} /></Field>}
      </div>
      <div className="grid g4" style={{ marginTop: 8 }}>
        <Field label="Incremental: campo" hint="maior valor vira a marca d'água"><input className="mono" value={inc.field ?? ''} onChange={e => setInc({ field: e.target.value })} /></Field>
        <Field label="Incremental: parâmetro"><input className="mono" value={inc.param ?? ''} onChange={e => setInc({ param: e.target.value })} /></Field>
        <Field label="Modelo do valor" hint="{watermark} = último valor"><input className="mono" value={inc.template ?? ''} onChange={e => setInc({ template: e.target.value || undefined })} /></Field>
        <Field label="Valor inicial"><input className="mono" value={inc.initial ?? ''} onChange={e => setInc({ initial: e.target.value || undefined })} /></Field>
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="sm" onClick={() => setAdv(!adv)}>{adv ? 'Ocultar' : 'Parâmetros de consulta'}</button>
        <button className="sm" onClick={onTest}>Testar este endpoint</button>
        <div style={{ flex: 1 }} /><button className="sm danger" onClick={onRemove}>Remover endpoint</button>
      </div>
      {adv && <div style={{ marginTop: 8 }}><Field label="Parâmetros (JSON)"><textarea value={paramsText} onChange={e => setParamsText(e.target.value)}
        onBlur={() => { try { onChange({ params: JSON.parse(paramsText || '{}') }) } catch { /* corrigir antes */ } }} /></Field></div>}
    </div>
  )
}

function JdbcSourceForm({ cfg, setCfg, meta, connMode }: { cfg: any; setCfg: (p: any) => void; meta: any; connMode: string }) {
  const tables: any[] = cfg.tables ?? []
  const setT = (i: number, p: any) => setCfg({ tables: tables.map((t, j) => j === i ? { ...t, ...p } : t) })
  return (
    <div className="stack">
      <div className="grid g4">
        <Field label="Banco"><select value={cfg.engine} onChange={e => setCfg({ engine: e.target.value })}>
          <option value="postgresql">PostgreSQL</option><option value="sqlserver">SQL Server</option><option value="mysql">MySQL</option><option value="oracle">Oracle</option></select></Field>
        <Field label="Host"><input value={cfg.host ?? ''} onChange={e => setCfg({ host: e.target.value })} /></Field>
        <Field label="Porta"><input type="number" value={cfg.port ?? ''} onChange={e => setCfg({ port: Number(e.target.value) || null })} /></Field>
        <Field label="Database / serviço"><input value={cfg.database ?? ''} onChange={e => setCfg({ database: e.target.value })} /></Field>
      </div>
      <Field label="JDBC URL (opcional)" hint="sobrepõe host/porta/database"><input className="mono" value={cfg.jdbc_url ?? ''} onChange={e => setCfg({ jdbc_url: e.target.value || undefined })} /></Field>
      <p className="muted small">Usuário e senha vêm da credencial do cofre (tipo password). A leitura roda no cluster Spark, em paralelo quando há coluna de partição.</p>
      <div className="row"><h3 style={{ margin: 0, flex: 1 }}>Tabelas ({tables.length})</h3>
        <button className="sm" onClick={() => setCfg({ tables: [...tables, { name: '', target_table: '' }] })}>+ Tabela</button></div>
      {tables.map((t, i) => (
        <div key={i} className="endpoint-card">
          <div className="grid g3">
            <Field label="Tabela de origem" hint="schema.tabela"><input className="mono" value={t.name ?? ''} onChange={e => setT(i, { name: e.target.value })} /></Field>
            <Field label="Ou consulta SQL"><input className="mono" value={t.query ?? ''} onChange={e => setT(i, { query: e.target.value || undefined })} /></Field>
            <Field label="Tabela de destino"><input value={t.target_table ?? ''} onChange={e => setT(i, { target_table: e.target.value })} /></Field>
          </div>
          <div className="grid g4" style={{ marginTop: 8 }}>
            <Field label="Coluna incremental"><input className="mono" value={t.incremental_column ?? ''} onChange={e => setT(i, { incremental_column: e.target.value || undefined })} /></Field>
            <Field label="Coluna de partição"><input className="mono" value={t.partition_column ?? ''} onChange={e => setT(i, { partition_column: e.target.value || undefined })} /></Field>
            <Field label="Faixa (mín–máx)"><div className="row" style={{ flexWrap: 'nowrap' }}><input value={t.lower_bound ?? ''} onChange={e => setT(i, { lower_bound: e.target.value || undefined })} /><input value={t.upper_bound ?? ''} onChange={e => setT(i, { upper_bound: e.target.value || undefined })} /></div></Field>
            <Field label="Chaves p/ atualizar"><input value={(t.merge_keys ?? []).join(',')} onChange={e => setT(i, { merge_keys: e.target.value ? e.target.value.split(',').map((x: string) => x.trim()) : undefined })} /></Field>
          </div>
          <div className="grid g4" style={{ marginTop: 8 }}>
            <Field label="Modo de gravação"><select value={t.write_mode ?? ''} onChange={e => setT(i, { write_mode: e.target.value || undefined })}>
              <option value="">padrão do conector ({meta.write_modes[connMode]})</option>{Object.entries(meta.write_modes).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}</select></Field>
          </div>
          <div className="row end" style={{ marginTop: 8 }}><button className="sm danger" onClick={() => setCfg({ tables: tables.filter((_, j) => j !== i) })}>Remover</button></div>
        </div>
      ))}
    </div>
  )
}

function Versions({ id, onReverted }: { id: number; onReverted: () => void }) {
  const toast = useToast()
  const { data } = useLoad(() => api.get(`/connectors/${id}/versions`), [id])
  return (
    <table className="tbl"><thead><tr><th>Versão</th><th>Autor</th><th>Quando</th><th /></tr></thead><tbody>
      {(data ?? []).map((v: any, i: number) => (
        <tr key={v.version}><td>v{v.version}{i === 0 && <span className="badge brand" style={{ marginLeft: 6 }}>atual</span>}</td><td>{v.changed_by}</td><td><When v={v.changed_at} /></td>
          <td>{i > 0 && <button className="sm" onClick={() => api.post(`/connectors/${id}/revert/${v.version}`).then(() => { toast(`revertido para v${v.version}`); onReverted() }).catch(e => toast(e.message, true))}>Reverter para esta</button>}</td></tr>
      ))}
    </tbody></table>
  )
}

function RunsModal({ conn, onClose }: { conn: any; onClose: () => void }) {
  const { data, reload } = useLoad(() => api.get(`/connectors/${conn.id}/runs`), [conn.id])
  const [sel, setSel] = useState<any>(null)
  const [streams, setStreams] = useState<any[]>([])
  const open = (r: any) => Promise.all([api.get(`/connectors/runs/${r.id}`), api.get(`/connectors/runs/${r.id}/streams`)])
    .then(([d, s]) => { setSel(d); setStreams(s) })
  useEffect(() => {
    const t = setInterval(() => { reload(); if (sel && ['running', 'queued'].includes(sel.status)) open(sel) }, 3000)
    return () => clearInterval(t)
  }, [reload, sel]) // eslint-disable-line
  const after = () => { reload(); if (sel) open(sel) }
  return (
    <Modal wide title={`Execuções · ${conn.name}`} onClose={onClose}>
      <table className="tbl"><thead><tr><th>#</th><th>Status</th><th>Gatilho</th><th>Início</th><th>Fim</th><th>Registros</th><th>Páginas</th><th /></tr></thead><tbody>
        {(data ?? []).map((r: any) => (
          <tr key={r.id} className={sel?.id === r.id ? 'sel' : ''}><td>{r.id}</td>
            <td><Status s={r.status} />{r.attempt > 0 && <span className="muted small"> · tentativa {r.attempt + 1}</span>}
              {r.status === 'running' && <RunProgress compact run={r} />}</td>
            <td>{TRIGGER[r.trigger] ?? r.trigger}{r.requested_by ? ` · ${r.requested_by}` : ''}{r.stats?.reprocess_of ? ` (da #${r.stats.reprocess_of})` : ''}</td>
            <td><When v={r.started_at} /></td><td><When v={r.finished_at} /></td><td>{fmtNum(r.rows)}</td><td>{fmtNum(r.pages)}</td>
            <td className="row" style={{ justifyContent: 'flex-end', gap: 4 }}><RunActions run={r} onDone={after} />
              <button className="sm" onClick={() => open(r)}>Detalhes</button></td></tr>
        ))}
        {!(data ?? []).length && <tr><td colSpan={8} className="empty">Nenhuma execução.</td></tr>}
      </tbody></table>
      {sel && <div style={{ marginTop: 16 }}>
        <div className="row" style={{ marginBottom: 8 }}><h3 style={{ margin: 0, flex: 1 }}>Execução #{sel.id} <Status s={sel.status} /></h3>
          {sel.worker && <span className="muted small">extrator: <span className="mono">{sel.worker}</span></span>}
          <RunActions run={sel} onDone={after} /></div>
        {sel.error && <div className="alert err" style={{ marginBottom: 8 }}>{sel.error}</div>}
        {sel.status === 'queued' && sel.not_before && <div className="alert info-box" style={{ marginBottom: 8 }}>Nova tentativa automática às {new Date(sel.not_before).toLocaleTimeString('pt-BR')}, a partir da última página salva.</div>}
        {sel.progress?.pages != null && <RunProgress run={sel} />}
        <RunStreams rows={streams} />
        {!streams.length && sel.stats && Object.keys(sel.stats).length > 0 && <table className="tbl" style={{ marginBottom: 8 }}><thead><tr><th>Stream</th><th>Tabela</th><th>Registros</th><th>Marca d'água</th></tr></thead><tbody>
          {Object.entries(sel.stats).filter(([, s]: any) => s && typeof s === 'object').map(([k, s]: any) => <tr key={k}><td>{k}</td><td className="mono">{s.table}</td><td>{fmtNum(s.rows)}</td><td className="mono">{s.watermark ?? '—'}</td></tr>)}</tbody></table>}
        <div className="log">{sel.log || 'sem log'}</div>
      </div>}
    </Modal>
  )
}

const TRIGGER: Record<string, string> = { manual: 'manual', schedule: 'agenda', retry: 'retomada', reprocess: 'reprocesso', continuous: 'contínuo' }

const EXEC_FIELDS: [string, string, string, boolean][] = [
  ['memory_mb', 'Memória do extrator (MB)', 'passou disso, o extrator é parado e retomado do checkpoint', false],
  ['cpus', 'CPU do extrator', 'núcleos; no AKS vira o limite do Job', false],
  ['max_concurrent', 'Execuções simultâneas da ferramenta', 'vale para todos os conectores do mesmo modelo (ex.: Qualys), para não estourar o limite da API', false],
  ['max_attempts', 'Tentativas automáticas', 'novas tentativas em 1, 5 e 15 min, sempre do checkpoint', true],
  ['load_batch_mb', 'Tamanho de cada carga (MB)', 'acrescentar/atualizar: grava na tabela a cada N MB; substituir/foto: uma carga só no fim', true],
  ['retention_days', 'Dias guardando as páginas brutas', 'para reprocessar sem chamar a API; 0 = apaga assim que a execução termina', true],
]

function ExecutionForm({ conn, meta, onSaved }: { conn: any; meta: any; onSaved: (c: any) => void }) {
  const toast = useToast()
  const defs = meta.execution_defaults ?? {}
  const lim = meta.execution_limits ?? {}
  const [v, setV] = useState<Record<string, any>>(() => ({ ...defs, ...(conn.execution ?? {}) }))
  const isHttp = conn.kind === 'http'
  const save = async () => {
    try {
      const body = Object.fromEntries(EXEC_FIELDS.filter(([, , , h]) => isHttp || !h).map(([k]) => [k, v[k]]))
      const r = await api.put(`/connectors/${conn.id}/execution`, body)
      toast('execução salva (vale a partir da próxima execução)'); onSaved(r)
    } catch (e: any) { toast(e.message, true) }
  }
  const mem = Number(v.memory_mb) || 0
  return (
    <div className="stack">
      <div className="card soft">
        <h3 style={{ marginTop: 0 }}>Como este conector roda</h3>
        <p className="small" style={{ margin: 0 }}>{isHttp
          ? <>Cada execução roda isolada num extrator (processo próprio nas VMs ou Job no AKS). Ele salva cada página da API no storage
            (<code>_landing/connector_{conn.id}/…</code>, comprimida) e anota no banco de onde continuar. Se cair, continua da última página,
            sem chamar a API de novo e sem duplicar. O Spark lê as páginas em paralelo e grava na Delta em lotes grandes.</>
          : <>Cada execução roda isolada num extrator do serviço ingestor. A memória e as execuções simultâneas valem aqui; o tamanho do lote e a
            retenção são das conexões de API.</>}</p>
      </div>
      <div className="grid g3">
        {EXEC_FIELDS.filter(([, , , h]) => isHttp || !h).map(([k, label, hint]) => (
          <Field key={k} label={label} hint={`${hint} · padrão ${defs[k]}${lim[k] ? ` · de ${lim[k].min} a ${lim[k].max}` : ''}`}>
            <input type="number" step={k === 'cpus' ? 0.25 : 1} min={lim[k]?.min} max={lim[k]?.max} value={v[k] ?? ''}
              onChange={e => setV({ ...v, [k]: e.target.value })} /></Field>
        ))}
      </div>
      {mem > 0 && <p className="muted small" style={{ margin: 0 }}>Uma página grande da API cabe com folga em {fmtBytes(mem * 1048576)}: o extrator guarda só a página atual na memória, nunca a carga toda.</p>}
      <div className="row"><button className="primary" onClick={save}>Salvar execução</button>
        <button className="ghost" onClick={() => setV({ ...defs })}>Voltar aos padrões</button></div>
    </div>
  )
}

function splitKeys(v: string): string[] | undefined {
  const k = v.split(',').map(x => x.trim()).filter(Boolean)
  return k.length ? k : undefined
}

function WriteAndState({ conn, meta }: { conn: any; meta: any }) {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get(`/connectors/${conn.id}`), [conn.id])
  const [edit, setEdit] = useState<Record<string, string>>({})
  const streams: any[] = (conn.kind === 'http' ? conn.config.endpoints : conn.config.tables) ?? []
  const state: Record<string, any> = Object.fromEntries((data?.state ?? []).map((s: any) => [s.stream, s]))
  const run = (full: boolean) => api.post(`/connectors/${conn.id}/run`, { full_refresh: full })
    .then(() => toast(full ? 'carga completa enviada' : 'execução incremental enviada')).catch(e => toast(e.message, true))
  const saveWm = (stream: string, value: string | null) => api.put(`/connectors/${conn.id}/state`, { stream, watermark: value })
    .then(() => { toast(value ? 'marca d\'água ajustada' : 'marca d\'água zerada: a próxima execução traz tudo'); reload() }).catch(e => toast(e.message, true))
  return (
    <div className="stack">
      <div className="card soft">
        <h3>Como cada modo grava</h3>
        <table className="tbl small"><tbody>
          {Object.entries(meta.write_mode_help ?? {}).map(([k, h]: any) => <tr key={k}><td style={{ width: 190 }}><b>{meta.write_modes[k]}</b></td><td>{h}</td></tr>)}
        </tbody></table>
        <p className="small muted" style={{ marginBottom: 0 }}>Toda tabela é Delta: cada execução vira uma versão, e dá para voltar atrás com <code>RESTORE TABLE … TO VERSION AS OF n</code> (aba Histórico do catálogo).
          Colunas novas que a API passar a enviar entram sozinhas na tabela. Toda linha leva <code>_ingested_at</code>, <code>_batch_id</code> e o JSON original em <code>_raw</code>.</p>
      </div>
      <table className="tbl">
        <thead><tr><th>{conn.kind === 'http' ? 'Endpoint' : 'Tabela'}</th><th>Modo</th><th>Chaves</th><th>Incremental por</th><th>Marca d'água atual</th><th /></tr></thead>
        <tbody>{streams.map((st: any) => {
          const name = conn.kind === 'http' ? st.name : (st.target_table || st.name.split('.').pop())
          const mode = st.write_mode || conn.write_mode
          const keys = st.merge_keys || (conn.kind === 'http' ? conn.config.merge_keys : null)
          const incField = conn.kind === 'http' ? st.incremental?.field : st.incremental_column
          const usesWm = ['append', 'merge'].includes(mode) && incField
          return (
            <tr key={name}>
              <td><b>{name}</b></td>
              <td><span className="badge brand">{meta.write_modes[mode]}</span></td>
              <td className="mono small">{keys?.join(', ') ?? '—'}</td>
              <td className="mono small">{incField ?? <span className="muted">sem incremental (traz tudo)</span>}</td>
              <td>{usesWm ? <div className="row" style={{ flexWrap: 'nowrap' }}>
                <input className="mono" style={{ minWidth: 200 }} placeholder="vazio = traz tudo" value={edit[name] ?? state[name]?.watermark ?? ''} onChange={e => setEdit({ ...edit, [name]: e.target.value })} />
              </div> : <span className="muted small">{mode === 'snapshot' || mode === 'overwrite' ? 'não usa (carga completa)' : '—'}</span>}</td>
              <td className="row" style={{ flexWrap: 'nowrap' }}>{usesWm && <>
                <button className="sm" onClick={() => saveWm(name, edit[name] ?? state[name]?.watermark ?? null)}>Salvar</button>
                <button className="sm" onClick={() => { setEdit({ ...edit, [name]: '' }); saveWm(name, null) }}>Zerar</button></>}</td>
            </tr>
          )
        })}</tbody>
      </table>
      <p className="small muted" style={{ margin: 0 }}>Para reprocessar a partir de uma data, troque a marca d'água (ex.: <code>2026-11-01T00:00:00Z</code>) e execute. As alterações de modo e chaves são salvas pelo botão Salvar do conector.</p>
      <div className="row">
        <button className="primary" onClick={() => run(false)}>Executar incremental</button>
        <button onClick={() => confirm('Carga completa: ignora a marca d\'água desta vez e busca tudo da fonte. Com “atualizar por chave”, nada duplica. Continuar?') && run(true)}>Carga completa</button>
      </div>
    </div>
  )
}


/* ------------------------------------------------------------------------ arquivos e eventos */
const ORIGIN_LABEL: Record<ConnKind, string> = { http: 'API e endpoints', jdbc: 'Banco e tabelas', files: 'Pasta e formato', events: 'Fluxo de eventos' }

function DEFAULT_CONFIG(kind: ConnKind, meta: any): any {
  if (kind === 'http') return { base_url: '', auth: { type: 'none' }, endpoints: [] }
  if (kind === 'jdbc') return { engine: 'postgresql', tables: [] }
  const first = Object.values(meta.templates[kind] ?? {})[0] as any
  return first ? JSON.parse(JSON.stringify(first.config)) : {}
}

const FILE_FORMATS: [string, string][] = [['json', 'JSON (uma linha por registro)'], ['csv', 'CSV'], ['parquet', 'Parquet'], ['xml', 'XML'], ['text', 'Texto'], ['avro', 'Avro'], ['orc', 'ORC']]

function FileSourceForm({ cfg, setCfg }: { cfg: any; setCfg: (p: any) => void }) {
  const vols = useLoad(() => api.get('/volumes'))
  const [optText, setOptText] = useState(JSON.stringify(cfg.options ?? {}, null, 2))
  return (
    <div className="stack">
      <div className="grid g2">
        <Field label="Pasta de origem" hint="um volume (/Volumes/catálogo/schema/volume/pasta) ou um caminho dentro de um local externo">
          <input className="mono" list="vol-paths" value={cfg.source ?? ''} onChange={e => setCfg({ source: e.target.value })} />
          <datalist id="vol-paths">{(vols.data ?? []).map((v: any) => <option key={v.id} value={v.path + '/'} />)}</datalist></Field>
        <Field label="Formato"><select value={cfg.format ?? 'json'} onChange={e => setCfg({ format: e.target.value })}>
          {FILE_FORMATS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
      </div>
      <div className="grid g3">
        <Field label="Padrão de nome" hint="ex.: *.json, export_*.csv"><input className="mono" value={cfg.pattern ?? ''} onChange={e => setCfg({ pattern: e.target.value || undefined })} /></Field>
        <Field label="Tabela de destino" hint="dentro do catálogo e schema da aba Geral"><input className="mono" value={cfg.target_table ?? ''} onChange={e => setCfg({ target_table: e.target.value })} /></Field>
        {cfg.format === 'xml' && <Field label="Elemento de cada registro (rowTag)"><input className="mono" value={cfg.row_tag ?? ''} onChange={e => setCfg({ row_tag: e.target.value })} /></Field>}
      </div>
      <div className="grid g3">
        <Field label="Arquivos por lote"><input type="number" min={1} value={cfg.max_files_per_batch ?? 500} onChange={e => setCfg({ max_files_per_batch: Number(e.target.value) })} /></Field>
        <Field label="Tamanho por lote" hint="unidades: kb, mb, gb"><input className="mono" value={cfg.max_bytes_per_batch ?? '1gb'} onChange={e => setCfg({ max_bytes_per_batch: e.target.value })} /></Field>
        <Field label="Chaves (para atualizar por chave)"><input className="mono" value={(cfg.merge_keys ?? []).join(', ')} onChange={e => setCfg({ merge_keys: splitKeys(e.target.value) })} /></Field>
      </div>
      <div className="row" style={{ gap: 18 }}>
        <label className="check"><input type="checkbox" checked={cfg.recursive ?? true} onChange={e => setCfg({ recursive: e.target.checked })} /> Incluir subpastas</label>
        <label className="check"><input type="checkbox" checked={!!cfg.infer_types} onChange={e => setCfg({ infer_types: e.target.checked })} /> Inferir tipos (padrão: tudo como texto)</label>
        <label className="check"><input type="checkbox" checked={!!cfg.reprocess_modified} onChange={e => setCfg({ reprocess_modified: e.target.checked })} /> Reprocessar arquivos alterados</label>
      </div>
      <Field label="Opções de leitura do Spark (JSON)" hint='ex.: {"sep": ";", "encoding": "ISO-8859-1", "multiLine": true}'>
        <textarea className="mono" rows={4} value={optText} onChange={e => setOptText(e.target.value)}
          onBlur={() => { try { setCfg({ options: JSON.parse(optText || '{}') }) } catch { /* mantém até corrigir */ } }} /></Field>
      <div className="alert info-box small">Cada arquivo entra <b>uma única vez</b> (manifesto no PostgreSQL). Linhas com defeito vão para <code>_rescued_data</code> sem derrubar o lote;
        colunas novas entram sozinhas; toda linha leva <code>_arquivo_origem</code>, <code>_data_arquivo</code>, <code>_batch_id</code> e <code>_ingested_at</code>.
        Se a execução cair no meio, o lote é desfeito e refeito na próxima.</div>
    </div>
  )
}

function EventSourceForm({ cfg, setCfg }: { cfg: any; setCfg: (p: any) => void }) {
  const eh = (cfg.source_type ?? 'kafka') === 'eventhubs'
  return (
    <div className="stack">
      <div className="grid g3">
        <Field label="Origem"><select value={cfg.source_type ?? 'kafka'} onChange={e => setCfg({ source_type: e.target.value })}>
          <option value="eventhubs">Azure Event Hubs</option><option value="kafka">Kafka / Confluent</option></select></Field>
        <Field label={eh ? 'Namespace (endpoint Kafka)' : 'Servidores (bootstrap)'} hint={eh ? '<namespace>.servicebus.windows.net:9093' : 'host:porta, separados por vírgula'}>
          <input className="mono" value={cfg.bootstrap_servers ?? ''} onChange={e => setCfg({ bootstrap_servers: e.target.value })} /></Field>
        <Field label={eh ? 'Event Hub' : 'Tópico'}><input className="mono" value={cfg.topic ?? ''} onChange={e => setCfg({ topic: e.target.value })} /></Field>
      </div>
      <div className="grid g3">
        <Field label="Começar de" hint="só vale na primeira execução; depois segue o checkpoint"><select value={cfg.starting_offsets ?? 'earliest'} onChange={e => setCfg({ starting_offsets: e.target.value })}>
          <option value="earliest">do mais antigo disponível</option><option value="latest">só o que chegar daqui em diante</option></select></Field>
        <Field label="Máximo por execução" hint="eventos (vazio = sem limite)"><input type="number" value={cfg.max_offsets_per_trigger ?? ''} onChange={e => setCfg({ max_offsets_per_trigger: e.target.value ? Number(e.target.value) : undefined })} /></Field>
        <Field label="Tabela de destino"><input className="mono" value={cfg.target_table ?? ''} onChange={e => setCfg({ target_table: e.target.value })} /></Field>
      </div>
      <div className="alert info-box small">{eh
        ? <>A credencial (tipo <b>eventhub</b>) guarda a <i>connection string</i> no cofre. Cada execução lê o que chegou desde o último checkpoint e termina; no modo contínuo isso se repete a cada 30 s.</>
        : <>Com credencial (usuário e senha) usa SASL SCRAM-SHA-512 sobre TLS. Sem credencial conecta sem autenticação: só em rede interna.</>}
        {' '}O evento chega em <code>_raw</code> (texto) com <code>topico</code>, <code>particao</code>, <code>posicao</code> e <code>evento_em</code>: interprete o JSON no pipeline (<code>from_json</code>).</div>
    </div>
  )
}

function StreamState({ conn }: { conn: any }) {
  const toast = useToast()
  const run = (full: boolean) => api.post(`/connectors/${conn.id}/run`, { full_refresh: full })
    .then(() => toast(full ? 'carga completa enviada' : 'execução enviada')).catch(e => toast(e.message, true))
  return (
    <div className="stack">
      {conn.kind === 'files' ? <FilesTable conn={conn} /> : <div className="card soft small">
        O progresso fica no checkpoint do Spark Structured Streaming (<code>_checkpoints/connector_{conn.id}</code> no storage do catálogo):
        cada evento entra uma vez, mesmo se a execução cair. Para recomeçar do zero, apague o checkpoint e a tabela.</div>}
      <div className="row">
        <button className="primary" onClick={() => run(false)}>Executar agora</button>
        {conn.kind === 'files' && <button onClick={() => confirm('Carga completa: zera o manifesto e lê de novo todos os arquivos da pasta. Com “acrescentar”, as linhas duplicam. Continuar?') && run(true)}>Ler tudo de novo</button>}
      </div>
    </div>
  )
}

function FilesTable({ conn }: { conn: any }) {
  const toast = useToast()
  const [status, setStatus] = useState('')
  const { data, reload } = useLoad(() => api.get(`/connectors/${conn.id}/files${status ? `?status=${status}` : ''}`), [conn.id, status])
  const retry = () => api.post(`/connectors/${conn.id}/files/retry`, {}).then((r: any) => { toast(`${r.files} arquivo(s) voltam para a fila`); reload() }).catch(e => toast(e.message, true))
  const failed = (data ?? []).filter((f: any) => f.status === 'failed').length
  return (
    <div className="stack">
      <div className="row">
        <select value={status} onChange={e => setStatus(e.target.value)} style={{ width: 200 }}>
          <option value="">todos</option><option value="done">ingeridos</option><option value="failed">com falha</option><option value="processing">processando</option></select>
        {failed > 0 && <button className="sm" onClick={retry}>Tentar de novo os {failed} com falha</button>}
        <span className="muted small">{(data ?? []).length} arquivo(s)</span>
      </div>
      <div style={{ maxHeight: 360, overflow: 'auto' }}>
        <table className="tbl small"><thead><tr><th>Arquivo</th><th>Tamanho</th><th>Status</th><th>Tentativas</th><th>Ingerido em</th></tr></thead><tbody>
          {(data ?? []).map((f: any) => <tr key={f.path} title={f.error ?? ''}>
            <td className="mono">{f.path.split('/').slice(-2).join('/')}</td><td>{fmtBytes(f.size)}</td><td><Status s={f.status === 'done' ? 'success' : f.status} /></td>
            <td>{f.attempts}</td><td><When v={f.ingested_at} /></td></tr>)}
          {!(data ?? []).length && <tr><td colSpan={5} className="empty">Nenhum arquivo ainda.</td></tr>}
        </tbody></table>
      </div>
    </div>
  )
}

function FilesManifest({ conn, onClose }: { conn: any; onClose: () => void }) {
  return <Modal wide title={`Arquivos · ${conn.name}`} onClose={onClose}><FilesTable conn={conn} /></Modal>
}

export { fmtBytes }
