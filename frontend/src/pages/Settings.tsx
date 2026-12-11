import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../App'
import CodeEditor from '../components/CodeEditor'
import { Field, Modal, MultiSelect, PageHead, ResultGrid, Tabs, useLoad, useToast, When } from '../components/ui'
import { api, setToken } from '../lib/api'
import { AUTO, THEMES, Theme, themeVars } from '../lib/themes'

export default function SettingsPage() {
  const { can } = useAuth()
  const loc = useLocation()
  const navigate = useNavigate()
  const items: [string, string][] = [['account', 'Minha conta'], ['appearance', 'Aparência']]
  if (can('dashboards_view')) items.push(['bi', 'Power BI'])
  if (can('manage_settings')) items.push(['security', 'Segurança'], ['network', 'Endereço de acesso'], ['oidc', 'Login (SSO Entra ID)'],
    ['notifications', 'Notificações'], ['cluster', 'Cluster'], ['retention', 'Retenção'], ['demo', 'Dados de exemplo'], ['transfer', 'Exportar / importar'])
  const fromUrl = new URLSearchParams(loc.search).get('aba')
  const tab = items.some(i => i[0] === fromUrl) ? fromUrl! : 'account'
  const setTab = (t: string) => navigate(`/configuracoes?aba=${t}`, { replace: true })
  return (
    <>
      <PageHead title="Configurações" sub="Tudo configurável pela tela; cada alteração gera uma versão auditada" />
      <div className="content">
        <div className="settings-tabs"><Tabs value={tab} onChange={setTab} items={items} /></div>
        {tab === 'account' && <Account />}
        {tab === 'appearance' && <Appearance />}
        {tab === 'security' && <SecurityTab goTo={setTab} />}
        {tab === 'network' && <Network />}
        {['oidc', 'notifications', 'cluster', 'retention'].includes(tab) && <Section k={tab} />}
        {tab === 'transfer' && <Transfer />}
        {tab === 'demo' && <DemoData />}
        {tab === 'bi' && <PowerBI />}
      </div>
    </>
  )
}

const SCHEMAS: Record<string, [string, string, 'text' | 'number' | 'bool' | 'cred' | 'json' | 'select' | 'h', string?, string[]?][]> = {
  security: [
    ['h1', 'Sessão', 'h'],
    ['idle_minutes', 'Encerrar a sessão após quantos minutos sem uso (0 = nunca)', 'number'],
    ['max_session_hours', 'Duração máxima de uma sessão, mesmo em uso (horas)', 'number'],
    ['session_minutes', 'Validade de cada token de sessão (min; renovado automaticamente enquanto há uso)', 'number'],
    ['h2', 'Tentativas de login', 'h'],
    ['max_failed_logins', 'Senhas erradas antes de bloquear a conta', 'number'],
    ['lockout_minutes', 'Minutos de bloqueio da conta', 'number'],
    ['login_attempts_per_ip', 'Tentativas erradas por endereço IP em 10 minutos (0 = sem limite)', 'number'],
    ['h3', 'Senhas', 'h'],
    ['password_min_length', 'Tamanho mínimo da senha', 'number'],
    ['password_require_symbol', 'Exigir símbolo (! @ # $ %…) além de maiúscula, minúscula e número', 'bool'],
    ['password_expiry_days', 'Senha vence após quantos dias (0 = não vence)', 'number'],
    ['force_change_on_reset', 'Quem recebe uma senha do administrador troca no primeiro acesso', 'bool'],
    ['h4', 'Autenticação em dois fatores (MFA)', 'h'],
    ['require_mfa_admins', 'Exigir MFA para administradores', 'bool'],
    ['require_mfa_local', 'Exigir MFA para todos os usuários locais', 'bool'],
  ],
  oidc: [['enabled', 'Habilitar SSO', 'bool'], ['label', 'Texto do botão', 'text', 'Entrar com Microsoft'],
    ['issuer', 'Issuer', 'text', 'https://login.microsoftonline.com/<tenant-id>/v2.0'], ['client_id', 'Client ID do app registrado', 'text'],
    ['client_secret_credential_id', 'Client secret (credencial do cofre)', 'cred'], ['scopes', 'Escopos', 'text'],
    ['groups_claim', 'Claim de grupos', 'text', 'groups'], ['default_profile', 'Perfil padrão de novos usuários', 'select', undefined, ['analyst', 'report_viewer', 'data_engineer', 'catalog_owner', 'auditor']],
    ['group_mapping', 'Mapeamento objectId → grupo da plataforma (JSON)', 'json', '{"<object-id>": "analistas"}']],
  notifications: [['smtp_host', 'Servidor SMTP', 'text'], ['smtp_port', 'Porta', 'number'], ['smtp_user', 'Usuário SMTP', 'text'],
    ['smtp_password_credential_id', 'Senha SMTP (credencial do cofre)', 'cred'], ['smtp_from', 'Remetente', 'text'],
    ['teams_webhook_credential_id', 'Webhook do Teams (credencial do cofre)', 'cred']],
  cluster: [['workers', 'Workers Spark', 'number'], ['worker_memory', 'Memória por worker', 'text', '4g'], ['worker_cores', 'Núcleos por worker', 'number'],
    ['max_rows_per_query', 'Máx. linhas por resultado', 'number'], ['idle_shutdown_minutes', 'Desligar sessões ociosas após (min)', 'number']],
  retention: [['audit_days', 'Auditoria (dias)', 'number'], ['bronze_days', 'Bronze (dias, 0 = sem limite)', 'number'], ['query_history_days', 'Histórico de consultas (dias)', 'number']],
}

function Section({ k, embedded }: { k: string; embedded?: boolean }) {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/settings'))
  const creds = useLoad(() => api.get('/credentials'))
  const versions = useLoad(() => api.get(`/config-versions?object_type=setting&object_id=${k}`), [k])
  const [v, setV] = useState<any>(null)
  const [jsonText, setJsonText] = useState<Record<string, string>>({})
  const publicUrl = (data?.network?.public_url || window.location.origin).replace(/\/$/, '')
  useEffect(() => {
    if (!data) return
    const cur = data[k] ?? {}
    setV(cur)
    setJsonText(Object.fromEntries(SCHEMAS[k].filter(f => f[2] === 'json').map(f => [f[0], JSON.stringify(cur[f[0]] ?? {}, null, 2)])))
  }, [data, k])
  if (!v) return null
  const save = async () => {
    const out = { ...v }
    for (const [key, txt] of Object.entries(jsonText)) { try { out[key] = JSON.parse(txt || '{}') } catch { return toast(`${key}: JSON inválido`, true) } }
    try { await api.put(`/settings/${k}`, out); toast('configuração salva'); reload(); versions.reload() } catch (e: any) { toast(e.message, true) }
  }
  return (
    <div className="grid" style={{ gridTemplateColumns: embedded ? '1fr' : '2fr 1fr' }}>
      <div className="card stack">
        {k === 'oidc' && <div className="alert">No Entra ID, registre um app com redirect URI <code>{publicUrl}/api/auth/oidc/callback</code>, gere um client secret e guarde-o como credencial no cofre.</div>}
        {k === 'cluster' && <div className="alert">No AKS, mudanças de workers e memória são aplicadas pelo Spark Operator na próxima sessão.</div>}
        {SCHEMAS[k].map(([key, label, type, ph, opts]) => (
          type === 'h' ? <h3 key={key} style={{ marginTop: 8 }}>{label}</h3> : type === 'bool' ? <label key={key} className="check"><input type="checkbox" checked={!!v[key]} onChange={e => setV({ ...v, [key]: e.target.checked })} /> {label}</label>
            : <Field key={key} label={label}>{
              type === 'cred' ? <select value={v[key] ?? ''} onChange={e => setV({ ...v, [key]: Number(e.target.value) || null })}>
                <option value="">—</option>{(creds.data ?? []).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
                : type === 'select' ? <select value={v[key] ?? ''} onChange={e => setV({ ...v, [key]: e.target.value })}>{opts!.map(o => <option key={o}>{o}</option>)}</select>
                  : type === 'json' ? <textarea placeholder={ph} value={jsonText[key] ?? ''} onChange={e => setJsonText({ ...jsonText, [key]: e.target.value })} />
                    : <input type={type === 'number' ? 'number' : 'text'} placeholder={ph} value={v[key] ?? ''} onChange={e => setV({ ...v, [key]: type === 'number' ? Number(e.target.value) : e.target.value })} />
            }</Field>
        ))}
        <div className="row end"><button className="primary" onClick={save}>Salvar</button></div>
      </div>
      {!embedded && <div className="card">
        <h3>Histórico de alterações</h3>
        {(versions.data ?? []).slice(0, 12).map((x: any, i: number) => (
          <div key={x.id} className="row" style={{ padding: '6px 0', borderBottom: '1px solid var(--line-2)' }}>
            <div style={{ flex: 1 }}><div className="small">{x.changed_by}</div><When v={x.changed_at} /></div>
            {i > 0 && <button className="sm" onClick={() => api.post(`/config-versions/${x.id}/revert`).then(() => { toast('revertido'); reload(); versions.reload() })}>Reverter</button>}
          </div>
        ))}
        {!(versions.data ?? []).length && <div className="muted small">Sem alterações registradas.</div>}
      </div>}
    </div>
  )
}

function Account() {
  const { user } = useAuth()
  const toast = useToast()
  const [pw, setPw] = useState({ current: '', new: '' })
  const [mfa, setMfa] = useState<any>(null)
  const [code, setCode] = useState('')
  const tokens = useLoad(() => api.get('/auth/tokens'))
  const [newTok, setNewTok] = useState<string | null>(null)
  const [pol, setPol] = useState({ min_length: 12, require_symbol: true })
  const { logout } = useAuth()
  useEffect(() => { api.get('/auth/password-policy').then(setPol).catch(() => {}) }, [])
  return (
    <div className="grid g2">
      <div className="card stack">
        <h2>Sessões</h2>
        <p className="muted small" style={{ margin: 0 }}>Esqueceu a plataforma aberta em outro computador? Encerre todas as sessões, inclusive esta.</p>
        <div><button onClick={() => confirm('Encerrar todas as suas sessões abertas, em qualquer navegador?') &&
          api.post('/auth/logout-all').then(() => logout('Todas as suas sessões foram encerradas.'))}>Sair de todos os dispositivos</button></div>
        <hr />
        <h2>Senha</h2>
        {user.auth_source === 'oidc' ? <p className="muted">Você entra por SSO; a senha é gerenciada no Entra ID.</p> : <>
          <Field label="Senha atual"><input type="password" value={pw.current} onChange={e => setPw({ ...pw, current: e.target.value })} /></Field>
          <Field label="Nova senha" hint={`mínimo ${pol.min_length} caracteres, com maiúscula, minúscula, número${pol.require_symbol ? ' e símbolo' : ''}; sem o nome de usuário`}><input type="password" autoComplete="new-password" value={pw.new} onChange={e => setPw({ ...pw, new: e.target.value })} /></Field>
          <div><button className="primary" onClick={() => api.post('/auth/change-password', pw).then(r => {
            setToken(r.access_token)  // a troca encerra as outras sessões; esta continua com um token novo
            toast('senha alterada; sessões em outros navegadores foram encerradas'); setPw({ current: '', new: '' })
          }).catch(e => toast(e.message, true))}>Alterar senha</button></div>
          <hr />
          <h2>Autenticação em dois fatores (MFA)</h2>
          {user.mfa_enabled && !mfa ? <div className="alert ok">MFA ativo. Para trocar de aparelho, peça a um administrador para redefinir o seu MFA.</div> : mfa ? <>
            <p className="small">Cadastre no Microsoft Authenticator ou similar com a chave abaixo (ou o link otpauth) e informe o código gerado.</p>
            <div className="mono" style={{ wordBreak: 'break-all' }}>{mfa.secret}</div>
            <div className="mono small muted" style={{ wordBreak: 'break-all' }}>{mfa.otpauth_uri}</div>
            <div className="row"><input style={{ maxWidth: 160 }} placeholder="código" value={code} onChange={e => setCode(e.target.value)} />
              <button className="primary" onClick={() => api.post('/auth/mfa/enable', { code }).then(() => { toast('MFA ativado'); setMfa(null) }).catch(e => toast(e.message, true))}>Ativar</button></div>
          </> : <div><button onClick={() => api.post('/auth/mfa/setup').then(setMfa)}>Configurar MFA</button></div>}
        </>}
      </div>
      <div className="card stack">
        <h2>Tokens de acesso pessoal</h2>
        <p className="muted small">Para integrações e scripts (Power BI, automações). Use no header <code>Authorization: Bearer &lt;token&gt;</code>. Todo token vence (no máximo em 1 ano); revogue os que não usa mais.</p>
        {newTok && <div className="alert ok"><b>Copie agora:</b> <span className="mono" style={{ wordBreak: 'break-all' }}>{newTok}</span></div>}
        <div><button onClick={() => { const name = prompt('Nome do token'); if (name) api.post('/auth/tokens', { name, days: 90 }).then(r => { setNewTok(r.token); tokens.reload() }) }}>Gerar token (90 dias)</button></div>
        <table className="tbl"><thead><tr><th>Nome</th><th>Prefixo</th><th>Expira</th><th>Último uso</th><th /></tr></thead><tbody>
          {(tokens.data ?? []).map((t: any) => <tr key={t.id}><td>{t.name}</td><td className="mono">{t.prefix}…</td><td><When v={t.expires_at} /></td><td><When v={t.last_used} /></td>
            <td><button className="sm danger" onClick={() => api.del(`/auth/tokens/${t.id}`).then(tokens.reload)}>Revogar</button></td></tr>)}
        </tbody></table>
      </div>
    </div>
  )
}

function Transfer() {
  const toast = useToast()
  const [text, setText] = useState('')
  return (
    <div className="grid g2">
      <div className="card stack">
        <h2>Exportar configuração</h2>
        <p className="muted small">Conectores, credenciais (só referências), cofres, storage e configurações. Nenhuma senha sai da plataforma.</p>
        <div><button className="primary" onClick={async () => {
          const d = await api.get('/config/export')
          const url = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' }))
          const a = document.createElement('a'); a.href = url; a.download = 'lakehouse-config.json'; a.click(); URL.revokeObjectURL(url)
        }}>Baixar JSON</button></div>
      </div>
      <div className="card stack">
        <h2>Importar configuração</h2>
        <p className="muted small">Cole o JSON exportado de outro ambiente. Conectores chegam desativados; credenciais apontam para segredos com o mesmo nome no cofre deste ambiente.</p>
        <textarea style={{ minHeight: 180 }} value={text} onChange={e => setText(e.target.value)} />
        <div><button className="primary" onClick={() => { try { api.post('/config/import', JSON.parse(text)).then(r => toast(`importado: ${r.created.connectors} conector(es), ${r.created.credentials} credencial(is)`)).catch(e => toast(e.message, true)) } catch { toast('JSON inválido', true) } }}>Importar</button></div>
      </div>
    </div>
  )
}

function DemoData() {
  const toast = useToast()
  const [st, setSt] = useState<any>(null)
  const [machines, setMachines] = useState(1000)
  const load = () => api.get('/demo').then(setSt).catch(e => toast(e.message, true))
  useEffect(() => { load() }, []) // eslint-disable-line
  useEffect(() => {
    if (!st || !['running', 'removing'].includes(st.status)) return
    const t = setInterval(load, 1500)
    return () => clearInterval(t)
  }, [st?.status]) // eslint-disable-line
  if (!st) return null
  const busy = ['running', 'removing'].includes(st.status)
  const gen = () => api.post('/demo/generate', { machines }).then(() => { toast('geração iniciada'); setTimeout(load, 500) }).catch(e => toast(e.message, true))
  const rm = () => confirm('Remover todos os dados de exemplo (catálogo exemplo, conectores, painéis, usuários e grupos de exemplo)?') &&
    api.del('/demo').then(r => { toast('dados de exemplo removidos'); setSt(r) }).catch(e => toast(e.message, true))
  return (
    <div className="grid" style={{ gridTemplateColumns: '3fr 2fr' }}>
      <div className="card stack">
        <h2>Ambiente de exemplo</h2>
        <p className="small" style={{ margin: 0 }}>Cria uma empresa fictícia com máquinas em 5 unidades e CVEs fictícios (<code>CVE-2099-xxxx</code>).
          Os dados passam pelos <b>conectores reais</b> (Tanium, Qualys, CrowdStrike, Defender, Trend Micro e ServiceNow CMDB) — só a resposta das APIs é simulada —
          e viram tabelas bronze, silver e gold no catálogo <code>exemplo</code>.</p>
        <p className="small muted" style={{ margin: 0 }}>Inclui ruído proposital para treinar a reconciliação: nomes diferentes por ferramenta, máquinas fora do CMDB,
          duplicidades, série ausente, IP divergente, agentes parados e máquinas sem agente.</p>
        {st.status === 'idle' || st.status === 'failed' ? <>
          <div className="row" style={{ alignItems: 'flex-end' }}>
            <Field label="Quantidade de máquinas" hint="100 a 20.000 (1.000 leva menos de 1 minuto)">
              <input type="number" min={100} max={20000} step={100} value={machines} onChange={e => setMachines(Number(e.target.value))} style={{ width: 180 }} />
            </Field>
            <button className="primary" onClick={gen}>Gerar dados de exemplo</button>
            {st.status === 'failed' && <button className="danger" onClick={rm}>Limpar o que foi criado</button>}
          </div>
          {st.status === 'failed' && <div className="alert err">A geração falhou: {st.error}</div>}
          {st.note && <div className="alert">{st.note}</div>}
        </> : null}
        {busy && <>
          <div className="row"><b>{st.status === 'removing' ? 'Removendo…' : 'Gerando…'}</b><span className="muted small">{st.step}</span></div>
          <div style={{ height: 8, background: 'var(--line-2)', borderRadius: 4, overflow: 'hidden' }}>
            <div style={{ height: '100%', width: `${st.progress ?? 0}%`, background: 'var(--brand)', transition: 'width .4s' }} />
          </div>
        </>}
        {st.status === 'done' && st.summary && <>
          <div className="alert ok">Pronto: {st.summary.assets} ativos reconciliados, {st.summary.open_vulns} vulnerabilidades abertas, {st.summary.connectors} conectores executados.</div>
          <div className="grid g3">
            <Link className="btn" to="/paineis">Abrir painéis</Link>
            <Link className="btn" to="/catalogo">Ver catálogo exemplo</Link>
            <Link className="btn" to="/conectores">Ver conectores</Link>
          </div>
          <div className="card soft">
            <h3>Usuários de exemplo (senha {st.summary.password})</h3>
            <table className="tbl small"><tbody>
              <tr><td className="mono">exemplo.ana</td><td>analista do SOC SP: vê só a unidade SP e o e-mail do responsável mascarado</td></tr>
              <tr><td className="mono">exemplo.gestor</td><td>leitor de relatórios: vê os painéis de todas as unidades, sem editor SQL</td></tr>
              <tr><td className="mono">exemplo.carlos</td><td>engenheiro de dados: todos os privilégios no catálogo exemplo e acesso aos conectores</td></tr>
            </tbody></table>
          </div>
          <div><button className="danger" onClick={rm}>Remover dados de exemplo</button></div>
        </>}
      </div>
      <div className="card">
        <h3>O que é criado</h3>
        <ul className="small" style={{ lineHeight: 1.8, margin: '0 0 12px', paddingLeft: 18 }}>
          <li>6 credenciais no cofre e 6 conectores a partir dos modelos</li>
          <li>Bronze: <code>bronze_cmdb</code>, <code>bronze_tanium</code>, <code>bronze_qualys</code>, <code>bronze_crowdstrike</code>, <code>bronze_defender</code>, <code>bronze_trendmicro</code></li>
          <li>Silver: <code>ativos</code> (reconciliados), <code>vulnerabilidades</code>, <code>cves</code></li>
          <li>Gold: <code>ativo_360</code> (com risco), <code>vulnerabilidades_abertas</code> (P1–P4), <code>cobertura_unidade</code>, <code>qualidade_inventario</code></li>
          <li>3 grupos, 3 usuários, permissões, filtro de linha por unidade e máscara de e-mail</li>
          <li>6 métricas, 2 painéis, 1 alerta (pausado) e 4 consultas salvas</li>
        </ul>
        {(st.log ?? []).length > 0 && <div className="log" style={{ maxHeight: 300 }}>{st.log.join('\n')}</div>}
      </div>
    </div>
  )
}

function copy(text: string, toast: (t: string, e?: boolean) => void) {
  navigator.clipboard?.writeText(text).then(() => toast('copiado'), () => toast(text))
}

function PowerBI() {
  const { user, can } = useAuth()
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/bi/datasets'))
  const groups = useLoad(() => api.get('/admin/groups'))
  const [edit, setEdit] = useState<any>(null)
  const [token, setToken] = useState<string | null>(null)
  const base = `${window.location.origin}/api/bi/odata`
  const genToken = async () => {
    try { const r = await api.post('/auth/tokens', { name: 'Power BI', days: 180 }); setToken(r.token) } catch (e: any) { toast(e.message, true) }
  }
  return (
    <div className="grid" style={{ gridTemplateColumns: '3fr 2fr' }}>
      <div className="stack">
        <div className="card">
          <div className="row" style={{ marginBottom: 10 }}>
            <h2 style={{ margin: 0, flex: 1 }}>Conjuntos de dados publicados</h2>
            {can('dashboards_edit') && <button className="primary" onClick={() => setEdit({ name: '', label: '', description: '', sql: 'SELECT * FROM catalogo.gold.tabela', shared_group_ids: [], max_rows: 2000000 })}>Publicar conjunto</button>}
          </div>
          <p className="small muted" style={{ marginTop: 0 }}>Cada conjunto vira uma tabela no Power BI. Quem conecta vê só o que as permissões dele permitem: GRANTs, filtros de linha e máscaras valem aqui.</p>
          <table className="tbl"><thead><tr><th>Tabela no Power BI</th><th>SQL</th><th>Compartilhado com</th><th /></tr></thead><tbody>
            {(data ?? []).map((d: any) => (
              <tr key={d.id}>
                <td><b className="mono">{d.name}</b><div className="small muted">{d.label}</div></td>
                <td className="mono small" style={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={d.sql}>{d.sql}</td>
                <td className="small">{d.shared_group_ids.map((id: number) => (groups.data ?? []).find((g: any) => g.id === id)?.name).join(', ') || 'só o dono'}</td>
                <td className="row" style={{ justifyContent: 'flex-end' }}>
                  <button className="sm" onClick={() => copy(`${base}/${d.name}`, toast)}>Copiar URL</button>
                  <button className="sm" onClick={() => api.download(`/bi/pbids/${d.name}`, undefined, `lakehouse-${d.name}.pbids`).catch(e => toast(e.message, true))}>.pbids</button>
                  {d.can_edit && <button className="sm" onClick={() => setEdit(d)}>Editar</button>}
                </td>
              </tr>
            ))}
            {!(data ?? []).length && <tr><td colSpan={4} className="empty">Nenhum conjunto publicado. Publique uma tabela gold ou uma consulta.</td></tr>}
          </tbody></table>
        </div>
        <div className="card">
          <h3>Endereços</h3>
          <div className="kv">
            <div>Feed OData (todas)</div><div className="row"><code>{base}</code><button className="sm" onClick={() => copy(base, toast)}>Copiar</button></div>
            <div>Uma tabela</div><div><code>{base}/&lt;nome&gt;</code></div>
            <div>CSV (Excel)</div><div><code>{window.location.origin}/api/bi/csv/&lt;nome&gt;</code></div>
          </div>
        </div>
      </div>

      <div className="stack">
        <div className="card stack">
          <h2>Conectar o Power BI</h2>
          <div className="kv">
            <div>Usuário</div><div className="mono">{user.username}</div>
            <div>Senha</div><div>um <b>token de acesso pessoal</b> (não a sua senha)</div>
          </div>
          {token ? <div className="alert ok"><b>Copie agora, ele não aparece de novo:</b><div className="row" style={{ marginTop: 6 }}>
            <code style={{ wordBreak: 'break-all', flex: 1 }}>{token}</code><button className="sm" onClick={() => copy(token, toast)}>Copiar</button></div></div>
            : <div><button className="primary" onClick={genToken}>Gerar token para o Power BI (180 dias)</button></div>}
          <p className="small muted" style={{ margin: 0 }}>Para cortar o acesso do Power BI, revogue o token em Minha conta. Sua senha e o MFA continuam iguais.</p>
        </div>
        <div className="card">
          <h3>Power BI Desktop</h3>
          <ol className="small" style={{ lineHeight: 1.8, margin: 0, paddingLeft: 18 }}>
            <li><b>Obter dados → Feed OData</b> e cole o endereço do feed (ou dê dois cliques no arquivo <b>.pbids</b>).</li>
            <li>Escolha <b>Básica</b>: usuário <code>{user.username}</code> e o token como senha.</li>
            <li>Marque as tabelas e clique em <b>Carregar</b> (modo Importação).</li>
            <li>Monte os relacionamentos e os visuais normalmente.</li>
          </ol>
          <h3 style={{ marginTop: 14 }}>Power BI Service (atualização agendada)</h3>
          <ol className="small" style={{ lineHeight: 1.8, margin: 0, paddingLeft: 18 }}>
            <li>Publique o relatório. Em <b>Configurações do modelo semântico → Credenciais da fonte de dados</b>, use Básica com o mesmo usuário e token.</li>
            <li>Se a plataforma está na rede interna, instale o <b>gateway de dados local</b> numa máquina que acesse este endereço e associe a fonte a ele.</li>
            <li>Ative a <b>atualização agendada</b>.</li>
          </ol>
          <h3 style={{ marginTop: 14 }}>Excel</h3>
          <p className="small" style={{ margin: 0 }}><b>Dados → Da Web</b> → URL do CSV → Básica (usuário + token).</p>
          <div className="alert" style={{ marginTop: 12 }}>Filtros e agregações devem ficar no SQL do conjunto (ou no Power BI depois de carregar): o feed entrega os dados já com as suas permissões aplicadas, em páginas de 50 mil linhas.</div>
        </div>
      </div>
      {edit && <DatasetEditor d={edit} groups={groups.data ?? []} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload() }} />}
    </div>
  )
}

function DatasetEditor({ d, groups, onClose, onSaved }: { d: any; groups: any[]; onClose: () => void; onSaved: () => void }) {
  const toast = useToast()
  const [v, setV] = useState<any>({ ...d })
  const [prev, setPrev] = useState<any>(null)
  const tables = useLoad(() => api.get('/sql/autocomplete'))
  const save = () => api.post(`/bi/datasets${d.id ? `?did=${d.id}` : ''}`, v).then(() => { toast('conjunto publicado'); onSaved() }).catch(e => toast(e.message, true))
  const run = () => api.post('/bi/datasets/preview', { sql: v.sql }).then(setPrev).catch(e => setPrev({ error: e.message }))
  return (
    <Modal wide title={d.id ? `Conjunto ${d.name}` : 'Publicar conjunto para o Power BI'} onClose={onClose} footer={<>
      {d.id && <button className="danger" style={{ marginRight: 'auto' }} onClick={() => confirm('Remover? Relatórios que usam esta tabela vão falhar na próxima atualização.') && api.del(`/bi/datasets/${d.id}`).then(onSaved)}>Remover</button>}
      <button onClick={run}>Pré-visualizar</button><button onClick={onClose}>Cancelar</button><button className="primary" onClick={save}>Publicar</button></>}>
      <div className="stack">
        <div className="grid g3">
          <Field label="Nome da tabela no Power BI" hint="letras, números e _"><input className="mono" value={v.name} onChange={e => setV({ ...v, name: e.target.value })} /></Field>
          <Field label="Título"><input value={v.label} onChange={e => setV({ ...v, label: e.target.value })} /></Field>
          <Field label="A partir de uma tabela"><select value="" onChange={e => e.target.value && setV({ ...v, sql: `SELECT * FROM ${e.target.value}`, name: v.name || e.target.value.split('.').pop(), label: v.label || e.target.value })}>
            <option value="">— escolher —</option>{(tables.data ?? []).map((t: any) => <option key={t.name} value={t.name}>{t.name}</option>)}</select></Field>
        </div>
        <div style={{ height: 180, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor value={v.sql} onChange={sql => setV({ ...v, sql })} /></div>
        <div className="grid g2">
          <Field label="Compartilhar com grupos" hint="cada pessoa vê as linhas e colunas que as permissões dela permitem"><MultiSelect options={groups} value={v.shared_group_ids} onChange={x => setV({ ...v, shared_group_ids: x })} /></Field>
          <Field label="Máximo de linhas"><input type="number" value={v.max_rows} onChange={e => setV({ ...v, max_rows: Number(e.target.value) })} /></Field>
        </div>
        <Field label="Descrição"><input value={v.description ?? ''} onChange={e => setV({ ...v, description: e.target.value })} /></Field>
        {prev && (prev.error ? <div className="alert err">{prev.error}</div> : <>
          <div className="small muted">Colunas e tipos no Power BI: {prev.columns.map((c: any) => `${c.name} (${c.edm.replace('Edm.', '')})`).join(' · ')}</div>
          <div className="card" style={{ padding: 0, maxHeight: 260, overflow: 'auto' }}><ResultGrid columns={prev.columns} rows={prev.rows} /></div>
        </>)}
      </div>
    </Modal>
  )
}


// ----------------------------------------------------------------------------- aparência
function ThemePreview({ t }: { t: Theme }) {
  const v = themeVars(t)
  return (
    <div className="theme-prev" style={{ background: v['--bg'] }}>
      <div className="ps" style={{ background: v['--side'], borderRight: `1px solid ${v['--side-line']}` }}>
        <i className="a" style={{ background: v['--side-active-ink'] === '#ffffff' ? v['--side-active'] : v['--brand'] }} />
        <i style={{ background: v['--side-ink'] }} /><i style={{ background: v['--side-ink'] }} /><i style={{ background: v['--side-ink'] }} />
      </div>
      <div className="pm">
        <div style={{ height: 6, width: '55%', borderRadius: 3, background: v['--ink'] }} />
        <div className="pc" style={{ background: v['--panel'], border: `1px solid ${v['--line']}` }}>
          {t.palette.slice(0, 5).map((c, i) => <b key={c} style={{ background: c, height: [18, 26, 14, 22, 10][i] }} />)}
          <span style={{ marginLeft: 'auto', background: v['--brand'], color: v['--brand-on'], fontSize: 9, padding: '2px 6px', borderRadius: 3, alignSelf: 'center' }}>Ok</span>
        </div>
      </div>
    </div>
  )
}

function Appearance() {
  const { theme, setTheme, can } = useAuth()
  const toast = useToast()
  const groups = ['Plataforma', 'Programação', 'Acessibilidade'] as const
  const settings = useLoad(() => can('manage_settings') ? api.get('/settings') : Promise.resolve(null))
  const [adm, setAdm] = useState<{ default_theme: string; platform_name: string } | null>(null)
  useEffect(() => { if (settings.data) setAdm({ default_theme: 'azul-claro', platform_name: 'Lakehouse', ...(settings.data.appearance ?? {}) }) }, [settings.data])
  return (
    <div className="stack">
      <div className="card stack">
        <div className="row"><h2 style={{ margin: 0, flex: 1 }}>Tema</h2>
          <span className="muted small">Vale para você, em qualquer computador. O editor SQL e os gráficos acompanham o tema.</span></div>
        <div className="theme-grid">
          <button className={`theme-card ${theme === AUTO ? 'on' : ''}`} onClick={() => setTheme(AUTO)}>
            <div className="theme-prev" style={{ background: 'linear-gradient(135deg, #f4f5f7 50%, #111214 50%)' }} />
            <div className="theme-name">Automático<span className="muted small">segue o sistema</span></div>
          </button>
        </div>
        {groups.map(g => (
          <div key={g} className="stack">
            <h3 style={{ margin: '8px 0 0' }}>{g === 'Programação' ? 'Temas populares entre programadores' : g}</h3>
            <div className="theme-grid">
              {THEMES.filter(t => t.group === g).map(t => (
                <button key={t.id} className={`theme-card ${theme === t.id ? 'on' : ''}`} onClick={() => setTheme(t.id)} aria-pressed={theme === t.id}>
                  <ThemePreview t={t} />
                  <div className="theme-name">{t.label}<span className="muted small">{t.dark ? 'escuro' : 'claro'}</span></div>
                </button>
              ))}
            </div>
          </div>
        ))}
        <p className="muted small" style={{ margin: 0 }}>Dica: <b>Ctrl+B</b> (<b>Cmd+B</b> no Mac) recolhe e expande o menu lateral. Os notebooks (JupyterLab) têm tema próprio em <i>Settings → Theme</i>.</p>
      </div>
      {adm && <div className="card stack">
        <h2 style={{ margin: 0 }}>Padrão da plataforma <span className="badge">administrador</span></h2>
        <div className="grid g2">
          <Field label="Nome exibido no menu e na tela de login"><input value={adm.platform_name} maxLength={40} onChange={e => setAdm({ ...adm, platform_name: e.target.value })} /></Field>
          <Field label="Tema de quem ainda não escolheu um" hint="inclui a tela de login">
            <select value={adm.default_theme} onChange={e => setAdm({ ...adm, default_theme: e.target.value })}>
              <option value={AUTO}>Automático (segue o sistema)</option>
              {THEMES.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select></Field>
        </div>
        <div className="row end"><button className="primary" onClick={() => api.put('/settings/appearance', adm).then(() => toast('padrão salvo')).catch(e => toast(e.message, true))}>Salvar padrão</button></div>
      </div>}
    </div>
  )
}

// ----------------------------------------------------------------------------- endereço de acesso
function Network() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/settings'))
  const detect = useLoad(() => api.get('/network/detect'))
  const versions = useLoad(() => api.get('/config-versions?object_type=setting&object_id=network'))
  const [v, setV] = useState<any>(null)
  useEffect(() => {
    if (data) { const n = data.network ?? {}; setV({ public_url: '', jupyterhub_url: '', enforce_hosts: false, force_https: false, hsts: false, trusted_proxies: 0, ...n, hosts_text: (n.allowed_hosts ?? []).join('\n') }) }
  }, [data])
  if (!v) return null
  const here = window.location.hostname.toLowerCase()
  const listed = [v.public_url, v.jupyterhub_url].map((u: string) => { try { return new URL(u).hostname } catch { return '' } })
    .concat(String(v.hosts_text).split(/[\s,]+/)).map((x: string) => x.trim().toLowerCase())
  const lockout = v.enforce_hosts && !['localhost', '127.0.0.1'].includes(here) && !listed.includes(here)
  const save = async () => {
    if (lockout && !confirm(`Você está acessando por "${here}", que não está na lista. Salvar assim bloqueia este endereço. Continuar?`)) return
    const { hosts_text, ...rest } = v
    try {
      await api.put('/settings/network', { ...rest, allowed_hosts: String(hosts_text).split(/[\s,]+/).filter(Boolean) })
      toast('endereço salvo (vale para todos os processos em até 15 segundos)'); reload(); detect.reload(); versions.reload()
    } catch (e: any) { toast(e.message, true) }
  }
  const d = detect.data
  return (
    <div className="grid" style={{ gridTemplateColumns: '2fr 1fr' }}>
      <div className="stack">
        <div className="card stack">
          <h2 style={{ margin: 0 }}>Endereço da plataforma</h2>
          <p className="muted small" style={{ margin: 0 }}>É o endereço que as pessoas digitam no navegador. Ele é usado nos links do login Microsoft (SSO), do Power BI, dos alertas e do JupyterHub.</p>
          <Field label="Endereço público" hint="ex.: https://lakehouse.empresa.com.br (sem caminho no final)">
            <div className="row" style={{ flexWrap: 'nowrap' }}>
              <input className="mono" placeholder={d?.env_public_url} value={v.public_url} onChange={e => setV({ ...v, public_url: e.target.value })} />
              <button className="sm" onClick={() => setV({ ...v, public_url: window.location.origin })}>Usar o endereço atual</button>
            </div></Field>
          <Field label="Endereço do JupyterHub (notebooks)" hint="vazio = o do arquivo .env; no AKS costuma ser o mesmo endereço público">
            <input className="mono" placeholder={d?.jupyterhub_url_in_use} value={v.jupyterhub_url} onChange={e => setV({ ...v, jupyterhub_url: e.target.value })} /></Field>
          <h3 style={{ marginBottom: 0 }}>Proteções</h3>
          <label className="check"><input type="checkbox" checked={v.enforce_hosts} onChange={e => setV({ ...v, enforce_hosts: e.target.checked })} /> Aceitar só os endereços autorizados (bloqueia outros nomes que apontem para o servidor)</label>
          {v.enforce_hosts && <Field label="Outros nomes autorizados (um por linha)" hint="o endereço público, localhost e os nomes internos dos serviços já valem">
            <textarea className="mono" style={{ minHeight: 70 }} value={v.hosts_text} onChange={e => setV({ ...v, hosts_text: e.target.value })} placeholder={'lakehouse\n10.20.30.40'} /></Field>}
          {lockout && <div className="alert err">Atenção: você está acessando por <b>{here}</b>, que não está autorizado. Ao salvar, este endereço deixa de funcionar.</div>}
          <label className="check"><input type="checkbox" checked={v.force_https} onChange={e => setV({ ...v, force_https: e.target.checked, hsts: e.target.checked && v.hsts })} /> Forçar HTTPS (quem chegar por http:// é redirecionado)</label>
          <label className="check" style={{ opacity: v.force_https ? 1 : .5 }}><input type="checkbox" disabled={!v.force_https} checked={v.hsts} onChange={e => setV({ ...v, hsts: e.target.checked })} /> HSTS: o navegador passa a usar só HTTPS neste endereço por 1 ano</label>
          <Field label="Proxies reversos na frente da plataforma" hint="Ingress do AKS, Application Gateway, nginx… Define de onde vem o IP real gravado na auditoria">
            <select value={v.trusted_proxies} onChange={e => setV({ ...v, trusted_proxies: Number(e.target.value) })}>
              <option value={0}>Nenhum (acesso direto)</option><option value={1}>1 proxy (ex.: Ingress do AKS)</option>
              <option value={2}>2 proxies (ex.: Application Gateway + Ingress)</option><option value={3}>3 proxies</option></select></Field>
          <div className="row end"><button className="primary" onClick={save}>Salvar</button></div>
        </div>
        <div className="card stack">
          <h2 style={{ margin: 0 }}>Como usar um nome em vez de localhost</h2>
          <ol className="small" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
            <li><b>Na rede da empresa:</b> peça um registro DNS (ex.: <code>lakehouse.empresa.com.br</code>) apontando para o servidor e um certificado HTTPS.</li>
            <li><b>Só no seu computador ou para testes:</b> rode <code>./iniciar.sh endereco lakehouse.test</code> (no Windows, <code>iniciar.bat endereco lakehouse.test</code>). O script liga um proxy HTTPS na porta 443, ajusta o <code>.env</code> e mostra a linha para o arquivo <i>hosts</i>.</li>
            <li><b>No AKS:</b> o Ingress publica o nome com certificado (veja <code>deploy/aks</code>); marque “1 proxy”.</li>
            <li>Volte aqui, informe o endereço público, salve e depois ligue as proteções.</li>
          </ol>
        </div>
      </div>
      <div className="stack">
        <div className="card">
          <h3>Como o servidor está vendo você</h3>
          {d ? <div className="kv">
            <div>Endereço em uso</div><div className="mono">{d.public_url_in_use}</div>
            <div>Host recebido</div><div className="mono">{d.host}</div>
            <div>Protocolo</div><div className="mono">{d.x_forwarded_proto || d.scheme}</div>
            <div>IP direto</div><div className="mono">{d.client_direct}</div>
            <div>X-Forwarded-For</div><div className="mono">{d.x_forwarded_for || '—'}</div>
            <div>IP gravado na auditoria</div><div className="mono">{d.client_ip_used}</div>
          </div> : <div className="muted small">carregando…</div>}
          {d?.x_forwarded_for && !v.trusted_proxies && <div className="alert" style={{ marginTop: 10 }}>Há um proxy na frente (chegou X-Forwarded-For), mas nenhum está configurado: a auditoria grava o IP do proxy.</div>}
        </div>
        <div className="card">
          <h3>Histórico de alterações</h3>
          {(versions.data ?? []).slice(0, 8).map((x: any) => <div key={x.id} className="small" style={{ padding: '5px 0', borderBottom: '1px solid var(--line-2)' }}>{x.changed_by} · <When v={x.changed_at} /><div className="mono muted">{x.snapshot?.public_url || '(padrão do .env)'}</div></div>)}
          {!(versions.data ?? []).length && <div className="muted small">Sem alterações registradas.</div>}
        </div>
      </div>
    </div>
  )
}

// ----------------------------------------------------------------------------- segurança
function SecurityTab({ goTo }: { goTo: (t: string) => void }) {
  const toast = useToast()
  const [res, setRes] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState<'todos' | 'pendentes'>('pendentes')
  const run = () => { setBusy(true); api.get('/security/check').then(setRes).catch(e => toast(e.message, true)).finally(() => setBusy(false)) }
  useEffect(run, [])
  const items = (res?.items ?? []).filter((i: any) => filter === 'todos' || i.status === 'falha' || i.status === 'aviso')
  const color = !res ? 'var(--ink-3)' : res.score >= 85 ? 'var(--ok)' : res.score >= 60 ? 'var(--warn-fill)' : 'var(--danger-fill)'
  const label: Record<string, string> = { falha: 'Corrigir', aviso: 'Atenção', ok: 'OK', info: 'Informação' }
  return (
    <div className="grid" style={{ gridTemplateColumns: '3fr 2fr', alignItems: 'start' }}>
      <div className="card">
        <div className="row" style={{ alignItems: 'flex-end' }}>
          <div>
            <h2 style={{ margin: 0 }}>Verificação de segurança</h2>
            <div className="muted small">Confere a instalação contra os requisitos de segurança da plataforma{res && <> · ambiente <b>{res.environment}</b> · <When v={res.checked_at} /></>}</div>
          </div>
          <div style={{ flex: 1 }} />
          {res && <div style={{ textAlign: 'right' }}><div className="score" style={{ color }}>{res.score}</div><div className="muted small">de 100</div></div>}
        </div>
        {res && <div className="row" style={{ margin: '12px 0 4px' }}>
          <span className="badge failed">{res.summary.falha} para corrigir</span>
          <span className="badge running">{res.summary.aviso} de atenção</span>
          <span className="badge ok">{res.summary.ok} ok</span>
          <div style={{ flex: 1 }} />
          <select style={{ width: 'auto' }} value={filter} onChange={e => setFilter(e.target.value as any)}><option value="pendentes">Só pendências</option><option value="todos">Todos os itens</option></select>
          <button className="sm" onClick={run} disabled={busy}>{busy ? 'Verificando…' : 'Verificar de novo'}</button>
        </div>}
        {items.map((i: any) => (
          <div key={i.id} className="check-item">
            <span className={`dot ${i.status}`} title={label[i.status]} />
            <div>
              <div><b>{i.title}</b> <span className="muted small">· {i.area}</span></div>
              <div className="small" style={{ color: 'var(--ink-2)' }}>{i.found}</div>
              {i.fix && i.status !== 'ok' && <div className="small" style={{ marginTop: 2 }}><b>Como corrigir:</b> {i.fix}</div>}
            </div>
            {i.link && i.status !== 'ok' && <button className="sm" onClick={() => goTo(i.link)}>Abrir</button>}
          </div>
        ))}
        {res && !items.length && <div className="empty">Nenhuma pendência. 🎉</div>}
      </div>
      <Section k="security" embedded />
    </div>
  )
}
