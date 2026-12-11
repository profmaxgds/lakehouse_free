import { useEffect, useRef, useState } from 'react'
import { Field, Modal, PageHead, Tabs, useLoad, useToast, When } from '../components/ui'
import { api } from '../lib/api'

/** Troca "localhost" pelo nome que o navegador está usando: quem abre a plataforma pelo IP da máquina
 *  (ou de outro computador) também alcança o JupyterHub. */
function effectiveHubUrl(r: { url: string; hub_url: string; path: string; configured: boolean }): string {
  try {
    const hub = new URL(r.hub_url)
    const here = window.location.hostname
    // hub na mesma máquina (padrão do docker compose): usa exatamente o nome da barra do navegador,
    // senão o navegador trata o hub como outro site e bloqueia o cookie de login dele dentro do iframe
    const local = ['localhost', '127.0.0.1', '::1'].includes(hub.hostname)
    if (!r.configured && local && hub.hostname !== here) {
      hub.hostname = here
      return hub.origin + r.path
    }
  } catch { /* usa a URL como veio */ }
  return r.url
}

/** O navegador alcança o hub? (a conexão recusada não aparece para a página dentro do iframe, então
 *  testamos antes: uma requisição sem CORS só falha se não houver nada escutando naquele endereço). */
async function browserReaches(origin: string): Promise<boolean> {
  const ctl = new AbortController()
  const t = setTimeout(() => ctl.abort(), 4000)
  try { await fetch(`${origin}/hub/health`, { mode: 'no-cors', cache: 'no-store', signal: ctl.signal }); return true }
  catch { return false } finally { clearTimeout(t) }
}

const SERVER_LABEL: Record<string, string> = {
  pronto: 'servidor pronto', subindo: 'servidor subindo…', spawn: 'servidor subindo…', stop: 'servidor parando…',
  parado: 'servidor parado (sobe ao abrir)', nunca_aberto: 'primeiro acesso: o servidor será criado',
}

export default function NotebooksPage() {
  const toast = useToast()
  const [tab, setTab] = useState<'editor' | 'jobs'>('editor')
  const [url, setUrl] = useState<string | null>(null)
  const [err, setErr] = useState('')
  const [status, setStatus] = useState<any>(null)
  const [help, setHelp] = useState(false)
  const [nonce, setNonce] = useState(0)
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState<{ origin: string; tries: number } | null>(null)
  const [unreachable, setUnreachable] = useState<string | null>(null)
  const loadedAt = useRef<number | null>(null)
  const run = useRef(0)

  const open = async () => {
    const me = ++run.current
    setErr(''); setUnreachable(null); setUrl(null); loadedAt.current = null
    api.get('/notebooks/status').then(setStatus).catch(() => {})
    let r: any
    try { r = await api.get('/notebooks/session') } catch (e: any) { setErr(e.message); return }
    const target = effectiveHubUrl(r)
    const origin = new URL(target).origin
    // espera o hub responder ao navegador (ele sobe alguns segundos depois da plataforma)
    let waited = false
    for (let i = 1; i <= 30; i++) {
      if (run.current !== me) return
      if (await browserReaches(origin)) break
      waited = true
      setWaiting({ origin, tries: i })
      if (i === 30) { setWaiting(null); setUnreachable(origin); api.get('/notebooks/status').then(setStatus).catch(() => {}); return }
      await new Promise(res => setTimeout(res, 2000))
    }
    if (run.current !== me) return
    setWaiting(null)
    // o token de login vale 2 minutos: depois de esperar o hub, pede um novo
    if (waited) {
      try { r = await api.get('/notebooks/session') } catch { /* usa o anterior */ }
    }
    setUrl(effectiveHubUrl(r)); setNonce(n => n + 1)
  }
  useEffect(() => { open(); return () => { run.current++ } }, [])
  useEffect(() => {
    // sem resposta do iframe em 30 s: mostra a ajuda (bloqueio de enquadramento, hub fora do ar…)
    const t = setTimeout(() => { if (loadedAt.current === null) setHelp(true) }, 30000)
    return () => clearTimeout(t)
  }, [nonce])
  const restart = async () => {
    if (!confirm('Reiniciar o seu servidor de notebook? Os arquivos continuam; variáveis em memória dos notebooks abertos são perdidas.')) return
    setBusy(true)
    try { await api.post('/notebooks/restart'); toast('servidor reiniciado; abrindo de novo…'); setTimeout(open, 2500) }
    catch (e: any) { toast(e.message, true) } finally { setBusy(false) }
  }
  const newTab = () => api.get('/notebooks/session').then(r => window.open(effectiveHubUrl(r), '_blank', 'noopener')).catch(e => toast(e.message, true))

  return (
    <>
      <PageHead title="Notebooks" sub="JupyterLab embutido · PySpark via Spark Connect · as permissões do catálogo valem aqui"
        actions={<Tabs value={tab} onChange={setTab} items={[['editor', 'Editor'], ['jobs', 'Agendamentos']]} />} />
      {tab === 'editor' ? (
        <div className="content full" style={{ flexDirection: 'column' }}>
          <div className="nb-bar">
            {waiting ? <span className="badge">JupyterHub subindo…</span> : status && <span className={`badge ${status.hub === 'ok' ? 'ok' : 'failed'}`}>{status.hub === 'ok' ? 'JupyterHub no ar' : 'JupyterHub fora do ar'}</span>}
            {status?.server && <span className="muted small">{SERVER_LABEL[status.server] ?? status.server}</span>}
            <div style={{ flex: 1 }} />
            <button className="sm ghost" onClick={() => setHelp(h => !h)}>Não carregou?</button>
            <button className="sm" onClick={open}>Recarregar</button>
            <button className="sm" onClick={newTab}>Abrir em nova aba</button>
            {status?.can_restart && <button className="sm" disabled={busy} onClick={restart}>Reiniciar meu servidor</button>}
          </div>
          {(help || status?.hub === 'fora_do_ar') && !waiting && !unreachable && <div className="alert" style={{ margin: '10px 16px 0' }}>
            <b>Se o notebook não aparecer:</b>
            <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
              {status?.hub === 'fora_do_ar' && <li>O JupyterHub não respondeu ao servidor. {status.detail} Rode <code>./iniciar.sh status</code> e veja <code>./iniciar.sh logs jupyterhub</code>.</li>}
              <li><b>Tela branca ou “recusou a conexão”:</b> o JupyterHub só aceita ser embutido nos endereços autorizados. Use <b>Abrir em nova aba</b> ou acesse a plataforma por <code>http://localhost:8080</code>. Para outro endereço, informe-o em Configurações → Endereço de acesso e rode <code>./iniciar.sh atualizar</code>.</li>
              <li><b>Parado em “Spawning server…”:</b> clique em <b>Reiniciar meu servidor</b>; o próximo acesso cria um servidor novo (os arquivos continuam).</li>
              <li><b>“token inválido ou expirado”:</b> o link vale 2 minutos; clique em <b>Recarregar</b>.</li>
            </ul>
          </div>}
          {err && <div className="alert err" style={{ margin: 16 }}>{err}</div>}
          {waiting && <div className="nb-wait"><div className="spin" /> Aguardando os notebooks responderem em <code>{waiting.origin}</code>…
            <span className="muted small">tentativa {waiting.tries} de 30 · o JupyterHub leva alguns segundos para subir depois da plataforma</span></div>}
          {unreachable && <div className="alert err" style={{ margin: 16 }}>
            <b>O seu navegador não consegue se conectar a <code>{unreachable}</code>.</b>
            {status?.hub === 'ok'
              ? <> O servidor da plataforma alcança o JupyterHub pela rede interna, então o serviço está de pé: o que falta é o acesso do navegador a esse endereço.</>
              : <> O JupyterHub também não responde para o servidor da plataforma: o serviço provavelmente parou.</>}
            <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
              <li>No terminal do servidor: <code>docker compose ps jupyterhub</code> deve mostrar <code>Up</code> e <code>0.0.0.0:8000-&gt;8000/tcp</code>. Se estiver reiniciando, veja <code>./iniciar.sh logs jupyterhub</code>.</li>
              <li><code>curl -I {unreachable}/hub/health</code> no mesmo computador do navegador deve responder <code>200</code>. Se recusar, a porta não está publicada ou outro programa/firewall ocupa a porta (<code>lsof -i :{new URL(unreachable).port || 80}</code>).</li>
              <li>Abrindo a plataforma de outro computador, a porta <code>{new URL(unreachable).port || 80}</code> do servidor também precisa estar liberada (ou configure um endereço HTTPS com <code>./iniciar.sh endereco</code>).</li>
              <li>Depois de corrigir, clique em <b>Recarregar</b>.</li>
            </ul>
          </div>}
          {url && <iframe key={nonce} className="nb" src={url} title="JupyterLab" allow="clipboard-read; clipboard-write"
            onLoad={() => { loadedAt.current = Date.now(); setHelp(false); api.get('/notebooks/status').then(setStatus).catch(() => {}) }} />}
        </div>
      ) : <Jobs />}
    </>
  )
}

function Jobs() {
  const toast = useToast()
  const { data, reload } = useLoad(() => api.get('/notebooks/jobs'))
  const [edit, setEdit] = useState<any>(null)
  const save = async () => {
    try {
      let parameters = {}
      try { parameters = JSON.parse(edit.parametersText || '{}') } catch { return toast('parâmetros: JSON inválido', true) }
      await api.post(`/notebooks/jobs${edit.id ? `?jid=${edit.id}` : ''}`, { name: edit.name, path: edit.path, parameters,
        schedule_cron: edit.schedule_cron || null, enabled: edit.enabled })
      toast('agendamento salvo'); setEdit(null); reload()
    } catch (e: any) { toast(e.message, true) }
  }
  return (
    <div className="content">
      <div className="row" style={{ marginBottom: 12 }}><p className="muted small" style={{ flex: 1, margin: 0 }}>
        O orquestrador executa o notebook com papermill no horário definido, com os parâmetros informados.</p>
        <button className="primary" onClick={() => setEdit({ name: '', path: '', parametersText: '{}', schedule_cron: '0 6 * * *', enabled: true })}>Novo agendamento</button></div>
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl"><thead><tr><th>Nome</th><th>Notebook</th><th>Agenda</th><th>Última execução</th><th>Status</th><th /></tr></thead><tbody>
          {(data ?? []).map((j: any) => (
            <tr key={j.id}><td>{j.name}</td><td className="mono">{j.path}</td><td className="mono">{j.schedule_cron || 'manual'}</td>
              <td><When v={j.last_run_at} /></td><td>{j.last_status ?? '—'}</td>
              <td className="row"><button className="sm" onClick={() => setEdit({ ...j, parametersText: JSON.stringify(j.parameters, null, 2) })}>Editar</button>
                <button className="sm danger" onClick={() => api.del(`/notebooks/jobs/${j.id}`).then(reload)}>Remover</button></td></tr>
          ))}
          {!(data ?? []).length && <tr><td colSpan={6} className="empty">Nenhum notebook agendado.</td></tr>}
        </tbody></table>
      </div>
      {edit && <Modal title="Agendamento de notebook" onClose={() => setEdit(null)} footer={<><button onClick={() => setEdit(null)}>Cancelar</button><button className="primary" onClick={save}>Salvar</button></>}>
        <div className="stack">
          <Field label="Nome"><input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></Field>
          <Field label="Caminho do notebook" hint="relativo à sua pasta, ex.: analises/cobertura.ipynb"><input value={edit.path} onChange={e => setEdit({ ...edit, path: e.target.value })} /></Field>
          <Field label="Agenda (cron)" hint="ex.: 0 6 * * 1-5 = dias úteis às 6h"><input className="mono" value={edit.schedule_cron ?? ''} onChange={e => setEdit({ ...edit, schedule_cron: e.target.value })} /></Field>
          <Field label="Parâmetros (JSON)"><textarea value={edit.parametersText} onChange={e => setEdit({ ...edit, parametersText: e.target.value })} /></Field>
          <label className="check"><input type="checkbox" checked={edit.enabled} onChange={e => setEdit({ ...edit, enabled: e.target.checked })} /> Ativo</label>
        </div>
      </Modal>}
    </div>
  )
}
