import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useAuth } from '../App'
import { Field, Modal, PageHead, useLoad, useToast, When } from '../components/ui'
import { api } from '../lib/api'
import { fmtBytes } from './Connectors'

/* Volumes: arquivos governados pelo catálogo (/Volumes/catálogo/schema/volume/…) e locais externos. */
export default function VolumesPage() {
  const { user } = useAuth()
  const toast = useToast()
  const vols = useLoad(() => api.get('/volumes'))
  const locs = useLoad(() => api.get('/volumes/locations'))
  const [params] = useSearchParams()
  const [path, setPath] = useState<string | null>(params.get('path'))
  useEffect(() => { const p = params.get('path'); if (p) setPath(p) }, [params])
  const [creating, setCreating] = useState<any>(null)
  const [newLoc, setNewLoc] = useState<any>(null)

  const create = async () => {
    try { const r = await api.post('/volumes', creating); toast(`volume criado: ${r.path}`); setCreating(null); vols.reload(); setPath(r.path) }
    catch (e: any) { toast(e.message, true) }
  }
  const createLoc = async () => {
    try { await api.post('/volumes/locations', newLoc); toast('local externo cadastrado'); setNewLoc(null); locs.reload() }
    catch (e: any) { toast(e.message, true) }
  }
  return (
    <>
      <PageHead title="Volumes e arquivos" sub="Pastas governadas pelo catálogo: permissões READ_VOLUME e WRITE_VOLUME, auditoria de envio e download, e origem para a ingestão de arquivos"
        actions={<button className="primary" onClick={() => setCreating({ catalog: '', schema_name: '', name: '', comment: '' })}>Novo volume</button>} />
      <div className="content vol-layout">
        <div className="card" style={{ padding: 0, alignSelf: 'start' }}>
          <div className="vol-side-h">Volumes</div>
          {(vols.data ?? []).map((v: any) => (
            <button key={v.id} className={'vol-item' + (path?.startsWith(v.path) ? ' sel' : '')} onClick={() => setPath(v.path)}>
              <b>{v.full_name}</b>{v.comment && <span className="muted small">{v.comment}</span>}
            </button>))}
          {!(vols.data ?? []).length && <div className="empty small">Nenhum volume. Crie um aqui ou com <code>CREATE VOLUME cat.schema.nome</code>.</div>}
          <div className="vol-side-h" style={{ marginTop: 8 }}>Locais externos {user?.profile === 'admin' && <button className="sm ghost" onClick={() => setNewLoc({ name: '', url: 'abfss://', comment: '' })}>+</button>}</div>
          {(locs.data ?? []).map((l: any) => (
            <button key={l.id} className={'vol-item' + (path?.startsWith(l.url) ? ' sel' : '')} onClick={() => setPath(l.url)}>
              <b>{l.name}</b><span className="mono small muted">{l.url}</span>
            </button>))}
          {!(locs.data ?? []).length && <div className="empty small">Pastas do storage que já existem (leitura).</div>}
        </div>
        {path ? <Browser path={path} setPath={setPath} /> : <div className="card empty">Escolha um volume ou local externo para ver os arquivos.
          <p className="small muted">Nos notebooks e no SQL o caminho é o mesmo: <code>/Volumes/catálogo/schema/volume/pasta</code>. Na ingestão de arquivos, use-o como pasta de origem.</p></div>}
      </div>
      {creating && <Modal title="Novo volume" onClose={() => setCreating(null)} footer={<><button onClick={() => setCreating(null)}>Cancelar</button><button className="primary" onClick={create}>Criar</button></>}>
        <div className="grid g3">
          <Field label="Catálogo"><input value={creating.catalog} onChange={e => setCreating({ ...creating, catalog: e.target.value })} /></Field>
          <Field label="Schema"><input value={creating.schema_name} onChange={e => setCreating({ ...creating, schema_name: e.target.value })} /></Field>
          <Field label="Nome"><input value={creating.name} onChange={e => setCreating({ ...creating, name: e.target.value })} /></Field>
        </div>
        <Field label="Descrição"><input value={creating.comment} onChange={e => setCreating({ ...creating, comment: e.target.value })} /></Field>
        <p className="small muted">A pasta fica no storage do catálogo, em <code>_volumes/catálogo/schema/nome</code>. Precisa de CREATE_VOLUME (ou CREATE_TABLE) no schema.</p>
      </Modal>}
      {newLoc && <Modal title="Novo local externo" onClose={() => setNewLoc(null)} footer={<><button onClick={() => setNewLoc(null)}>Cancelar</button><button className="primary" onClick={createLoc}>Cadastrar</button></>}>
        <Field label="Nome"><input value={newLoc.name} onChange={e => setNewLoc({ ...newLoc, name: e.target.value })} /></Field>
        <Field label="URL" hint="abfss://contêiner@conta.dfs.core.windows.net/pasta (ou caminho local no desenvolvimento)">
          <input className="mono" value={newLoc.url} onChange={e => setNewLoc({ ...newLoc, url: e.target.value })} /></Field>
        <Field label="Descrição"><input value={newLoc.comment} onChange={e => setNewLoc({ ...newLoc, comment: e.target.value })} /></Field>
        <p className="small muted">Depois conceda <code>GRANT READ_FILES ON EXTERNAL LOCATION nome TO grupo</code>. A plataforma lê com a identidade do servidor; ninguém recebe a chave.</p>
      </Modal>}
    </>
  )
}

function Browser({ path, setPath }: { path: string; setPath: (p: string) => void }) {
  const toast = useToast()
  const { data, error, reload } = useLoad(() => api.get(`/volumes/browse?path=${encodeURIComponent(path)}`), [path])
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const isVolume = path.startsWith('/Volumes/')
  const root = isVolume ? path.split('/').slice(0, 5).join('/') : path
  const crumbs = isVolume ? path.split('/').slice(5) : []

  const send = async (files: FileList | File[]) => {
    setBusy(true)
    let ok = 0
    for (const f of Array.from(files)) {
      const form = new FormData()
      form.append('path', path); form.append('file', f); form.append('overwrite', 'false')
      try { await api.upload('/volumes/upload', form); ok++ }
      catch (e: any) {
        if (e.message.includes('já existe') && confirm(`${f.name} já existe. Substituir?`)) {
          form.set('overwrite', 'true'); await api.upload('/volumes/upload', form).then(() => ok++).catch(x => toast(x.message, true))
        } else toast(`${f.name}: ${e.message}`, true)
      }
    }
    setBusy(false)
    if (ok) toast(`${ok} arquivo(s) enviado(s)`)
    reload()
  }
  const remove = async (p: string) => {
    if (!confirm(`Apagar ${p}? Não há lixeira.`)) return
    try { await api.del(`/volumes/file?path=${encodeURIComponent(p)}`); reload() } catch (e: any) { toast(e.message, true) }
  }
  const newFolder = () => {
    const n = prompt('Nome da subpasta')
    if (n && /^[\w.-]+$/.test(n)) setPath(`${path.replace(/\/$/, '')}/${n}`)
  }
  return (
    <div className={'card' + (drag ? ' drop' : '')} onDragOver={e => { if (data?.writable) { e.preventDefault(); setDrag(true) } }}
      onDragLeave={() => setDrag(false)} onDrop={e => { e.preventDefault(); setDrag(false); if (data?.writable) send(e.dataTransfer.files) }}>
      <div className="row" style={{ marginBottom: 10 }}>
        <div className="crumbs mono small">
          <a onClick={() => setPath(root)}>{root}</a>
          {crumbs.map((c, i) => <span key={i}> / <a onClick={() => setPath([root, ...crumbs.slice(0, i + 1)].join('/'))}>{c}</a></span>)}
        </div>
        <span style={{ flex: 1 }} />
        <button className="sm" onClick={() => navigator.clipboard?.writeText(path).then(() => toast('caminho copiado'))}>Copiar caminho</button>
        {data?.writable && <><button className="sm" onClick={newFolder}>Nova pasta</button>
          <button className="sm primary" disabled={busy} onClick={() => input.current?.click()}>{busy ? 'Enviando…' : 'Enviar arquivos'}</button>
          <input ref={input} type="file" multiple hidden onChange={e => e.target.files && send(e.target.files)} /></>}
      </div>
      {error && <div className="alert err">{String(error)}</div>}
      <table className="tbl">
        <thead><tr><th>Nome</th><th>Tamanho</th><th>Alterado</th><th /></tr></thead>
        <tbody>
          {(data?.entries ?? []).map((e: any) => (
            <tr key={e.name}>
              <td>{e.is_dir ? <a onClick={() => setPath(e.path)}>📁 {e.name}</a> : <span className="mono">{e.name}</span>}</td>
              <td>{e.is_dir ? '' : fmtBytes(e.size)}</td>
              <td><When v={e.modified_at} /></td>
              <td className="row" style={{ justifyContent: 'flex-end' }}>
                {!e.is_dir && <button className="sm" onClick={() => api.download(`/volumes/download?path=${encodeURIComponent(e.path)}`, undefined, e.name).catch(x => toast(x.message, true))}>Baixar</button>}
                {data?.writable && <button className="sm ghost" onClick={() => remove(e.path)}>Apagar</button>}
              </td>
            </tr>))}
          {data && !data.entries.length && <tr><td colSpan={4} className="empty">Pasta vazia{data.writable ? ' — arraste arquivos para cá' : ''}.</td></tr>}
        </tbody>
      </table>
      <p className="small muted" style={{ marginBottom: 0 }}>Envio de até 512 MB por arquivo pela tela; maiores, envie direto ao storage e cadastre um local externo. Todo envio, download e exclusão fica na auditoria.</p>
    </div>
  )
}
