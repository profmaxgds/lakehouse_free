import { useEffect } from 'react'
import { fmtBytes, RunActions, RunProgress } from '../components/Ingest'
import { PageHead, Status, useLoad, When } from '../components/ui'
import { api, fmtNum } from '../lib/api'

/** Execuções de ingestão: o que está rodando, pausado e na fila, com consumo e limites por ferramenta. */
export default function IngestionsPage() {
  const { data, reload, error } = useLoad(() => api.get('/ingestions'))
  useEffect(() => { const t = setInterval(reload, 3000); return () => clearInterval(t) }, [reload])
  const u = data?.usage ?? {}
  const cap = data?.capacity ?? {}
  const day = data?.last_24h ?? {}
  const items: any[] = data?.items ?? []
  const memPct = cap.memory_mb && cap.launcher === 'process' ? Math.min(100, Math.round((u.memory_mb / cap.memory_mb) * 100)) : null
  return (
    <>
      <PageHead title="Execuções de ingestão" sub="Extratores em andamento, pausados e na fila · atualiza a cada 3 segundos" />
      <div className="content stack">
        {error && <div className="alert err">{error}</div>}
        {cap.executor === 'dagster' && <div className="alert info-box">A fila está sendo executada pelo Dagster (modo antigo). Para usar os extratores retomáveis com limites por ferramenta, suba o serviço <b>ingestor</b> com <code>LAKE_INGEST_EXECUTOR=pool</code>.</div>}
        <div className="grid g4">
          <div className="card"><div className="stat">{u.running ?? 0}<span className="muted" style={{ fontSize: 15 }}> / {cap.launcher === 'k8s' ? `${cap.slots} Jobs` : `${cap.slots ?? '—'} vagas`}</span></div>
            <div className="stat-label">executando agora · {u.queued ?? 0} na fila · {u.paused ?? 0} pausada(s)</div></div>
          <div className="card"><div className="stat">{fmtNum(u.memory_mb ?? 0)} MB</div>
            <div className="stat-label">memória reservada{memPct != null ? ` (${memPct}% de ${fmtNum(cap.memory_mb)} MB do ingestor)` : ' (Jobs no cluster)'} · {u.cpus ?? 0} CPU</div>
            {memPct != null && <div className="ing-bar" style={{ marginTop: 8 }}><span style={{ width: `${memPct}%` }} /></div>}</div>
          <div className="card"><div className="stat">{fmtBytes(u.bytes_per_s ?? 0)}/s</div>
            <div className="stat-label">{fmtNum(u.records_per_s ?? 0)} registros/s chegando das APIs</div></div>
          <div className="card"><div className="stat">{fmtNum(day.rows ?? 0)}</div>
            <div className="stat-label">registros em 24 h · {day.success ?? 0} ok · <span className={day.failed ? 'err-text' : ''}>{day.failed ?? 0} falha(s)</span> · {fmtBytes(day.raw_bytes)} ({fmtBytes(day.stored_bytes)} no storage)</div></div>
        </div>

        <div className="card" style={{ padding: 0 }}>
          <table className="tbl">
            <thead><tr><th>Conector</th><th>Status</th><th style={{ width: '32%' }}>Progresso</th><th>Recursos</th><th>Início</th><th /></tr></thead>
            <tbody>
              {items.map(r => (
                <tr key={r.id}>
                  <td><b>{r.connector_name}</b><div className="muted small">#{r.id} · {r.tool}{r.attempt > 0 ? ` · tentativa ${r.attempt + 1}` : ''}</div></td>
                  <td><Status s={r.status} />
                    {r.status === 'queued' && <div className="muted small">{r.not_before ? `nova tentativa às ${new Date(r.not_before).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}` : waitReason(r, data?.tools)}</div>}
                    {r.control && <div className="muted small">{r.control === 'pause' ? 'pausando…' : 'cancelando…'}</div>}</td>
                  <td>{['running', 'paused'].includes(r.status) && r.progress?.pages != null ? <RunProgress compact run={r} /> : <span className="muted small">—</span>}
                    {r.status === 'running' && r.progress?.phase && <div className="muted small">{r.progress.phase}{r.progress.stream ? ` · ${r.progress.stream}` : ''} · {fmtNum(r.progress.records_per_s ?? 0)}/s</div>}</td>
                  <td className="small">{fmtNum(r.memory_mb)} MB · {r.cpus} CPU<div className="muted mono small">{r.worker ?? ''}</div></td>
                  <td><When v={r.started_at ?? r.created_at} /></td>
                  <td style={{ textAlign: 'right' }}><RunActions run={r} onDone={reload} /></td>
                </tr>
              ))}
              {!items.length && <tr><td colSpan={6} className="empty">Nenhuma ingestão rodando ou na fila agora.</td></tr>}
            </tbody>
          </table>
        </div>

        {(data?.tools ?? []).length > 0 && <div className="card">
          <h3 style={{ marginTop: 0 }}>Limite por ferramenta</h3>
          <p className="muted small">Quantas execuções da mesma ferramenta (modelo de conector) rodam ao mesmo tempo, para respeitar o limite de chamadas de cada API. Ajuste na aba Execução do conector.</p>
          <table className="tbl small"><thead><tr><th>Ferramenta</th><th>Executando</th><th>Na fila</th><th>Limite</th></tr></thead><tbody>
            {data.tools.map((t: any) => <tr key={t.tool}><td className="mono">{t.tool}</td><td>{t.running}</td><td>{t.queued}</td>
              <td>{t.limit}{t.running >= t.limit && t.queued > 0 && <span className="badge warn" style={{ marginLeft: 6 }}>no limite</span>}</td></tr>)}
          </tbody></table>
        </div>}
      </div>
    </>
  )
}

function waitReason(r: any, tools: any[] | undefined) {
  const t = (tools ?? []).find(x => x.tool === r.tool)
  if (t && t.running >= t.limit) return `aguardando vaga da ferramenta (${t.running}/${t.limit})`
  return 'aguardando vaga do extrator'
}
