import { useState } from 'react'
import { api, fmtNum } from '../lib/api'
import { useToast } from './ui'

export function fmtBytes(b?: number | null) {
  if (b == null) return '—'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0, v = b
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toLocaleString('pt-BR', { maximumFractionDigits: v < 10 && i ? 1 : 0 })} ${u[i]}`
}

export function fmtDur(s?: number | null) {
  if (s == null || !isFinite(s)) return '—'
  if (s < 60) return `${Math.round(s)} s`
  if (s < 3600) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`
}

const PHASE: Record<string, string> = { extraindo: 'Extraindo da API', carregando: 'Carregando na tabela', 'concluído': 'Concluído',
  pausado: 'Pausado — continua da última página salva', cancelando: 'Cancelando', falhou: 'Parou com erro — continua da última página salva' }

/** Barra e números da execução: páginas, bytes, registros, velocidade e previsão de término. */
export function RunProgress({ run, compact }: { run: any; compact?: boolean }) {
  const p = run?.progress ?? {}
  if (!p || p.pages == null) return compact ? null : <div className="muted small">Sem progresso ainda.</div>
  const exp = p.expected_records
  const pct = exp ? Math.min(100, Math.round((p.records / exp) * 100)) : null
  const loadedPct = p.records ? Math.min(100, Math.round(((p.loaded_records ?? 0) / p.records) * 100)) : 0
  if (compact) {
    return <div className="ing-mini" title={`${fmtNum(p.records)} registros · ${fmtBytes(p.raw_bytes)}`}>
      <div className="ing-bar"><span style={{ width: `${pct ?? (run.status === 'running' ? 100 : 0)}%`, opacity: run.status === 'running' ? 1 : 0.45 }}
        className={pct == null && run.status === 'running' ? 'indet' : ''} /></div>
      <span className="muted small">{fmtNum(p.pages)} pág · {fmtBytes(p.raw_bytes)}{p.eta_s ? ` · faltam ${fmtDur(p.eta_s)}` : ''}</span>
    </div>
  }
  return (
    <div className="ing-progress">
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <b>{PHASE[p.phase] ?? p.phase ?? '—'}{p.stream ? ` · ${p.stream}` : ''}</b>
        <span className="muted small">endpoints {p.streams_done ?? 0}/{p.streams_total ?? '—'}{(p.attempt ?? 0) > 0 ? ` · tentativa ${p.attempt + 1}` : ''}</span>
      </div>
      <div className="ing-bar big" title={pct != null ? `${pct}% do total da última execução` : 'total desconhecido'}>
        <span style={{ width: `${pct ?? (run.status === 'running' ? 100 : 0)}%` }} className={pct == null && run.status === 'running' ? 'indet' : ''} />
      </div>
      <div className="ing-bar thin" title="já gravado na tabela"><span className="loaded" style={{ width: `${loadedPct}%` }} /></div>
      <div className="ing-grid">
        <div><div className="stat-sm">{fmtNum(p.pages)}</div><div className="stat-label">páginas salvas</div></div>
        <div><div className="stat-sm">{fmtNum(p.records)}</div><div className="stat-label">registros extraídos{exp ? ` de ~${fmtNum(exp)}` : ''}</div></div>
        <div><div className="stat-sm">{fmtNum(p.loaded_records ?? 0)}</div><div className="stat-label">gravados na tabela</div></div>
        <div><div className="stat-sm">{fmtBytes(p.raw_bytes)}</div><div className="stat-label">dados ({fmtBytes(p.stored_bytes)} comprimido)</div></div>
        <div><div className="stat-sm">{fmtNum(p.records_per_s ?? 0)}/s</div><div className="stat-label">{fmtBytes(p.bytes_per_s ?? 0)}/s</div></div>
        <div><div className="stat-sm">{run.status === 'running' ? fmtDur(p.eta_s) : '—'}</div><div className="stat-label">previsão de término</div></div>
      </div>
    </div>
  )
}

const LABEL: Record<string, [string, string, string?]> = {
  pause: ['Pausar', 'Para depois da página atual; o checkpoint fica salvo'],
  continue: ['Continuar', 'Volta para a fila e segue da última página salva', 'primary'],
  resume: ['Retomar do checkpoint', 'Continua da última página salva, sem chamar de novo o que já veio', 'primary'],
  reprocess: ['Reprocessar', 'Grava de novo na tabela a partir das páginas brutas guardadas, sem chamar a API'],
  cancel: ['Cancelar', 'Para a execução; o que ela carregou em modo acrescentar é desfeito', 'danger'],
}

const CONFIRM: Record<string, (run: any) => string | null> = {
  cancel: () => 'Cancelar esta execução? Em modo acrescentar, as linhas que ela já gravou nos endpoints não concluídos são removidas.',
  reprocess: (run) => Object.values(run.stats ?? {}).some((s: any) => s?.mode === 'append')
    ? 'Esta execução grava em modo acrescentar: reprocessar soma as mesmas linhas de novo. Use para recuperar uma tabela apagada ou depois de mudar o achatamento. Continuar?'
    : 'Gravar de novo a partir das páginas brutas guardadas (sem chamar a API)?',
}

/** Botões que a API diz que valem para a execução (pausar, continuar, cancelar, retomar, reprocessar). */
export function RunActions({ run, onDone, size = 'sm' }: { run: any; onDone?: () => void; size?: string }) {
  const toast = useToast()
  const [busy, setBusy] = useState('')
  const acts: string[] = run?.actions ?? []
  if (!acts.length) {
    if (run?.control) return <span className="muted small">{run.control === 'pause' ? 'pausando…' : 'cancelando…'}</span>
    return null
  }
  const go = async (a: string) => {
    const q = CONFIRM[a]?.(run)
    if (q && !confirm(q)) return
    setBusy(a)
    try {
      const r = await api.post(`/connectors/runs/${run.id}/${a}`, {})
      toast(a === 'reprocess' ? `reprocessamento enviado (execução ${r.id})` : `${LABEL[a][0].toLowerCase()}: pedido enviado`)
      onDone?.()
    } catch (e: any) { toast(e.message, true) } finally { setBusy('') }
  }
  return <span className="row" style={{ gap: 4 }}>{acts.map(a => (
    <button key={a} className={`${size} ${LABEL[a]?.[2] ?? ''}`} title={LABEL[a]?.[1]} disabled={!!busy} onClick={() => go(a)}>
      {busy === a ? '…' : LABEL[a]?.[0] ?? a}</button>
  ))}</span>
}

/** Checkpoint por endpoint de uma execução. */
export function RunStreams({ rows }: { rows: any[] }) {
  if (!rows?.length) return null
  const ST: Record<string, string> = { extracting: 'extraindo', extracted: 'extraído', loading: 'carregando', loaded: 'carregado',
    failed: 'falhou', rolled_back: 'desfeito' }
  return <table className="tbl small" style={{ marginBottom: 8 }}>
    <thead><tr><th>Endpoint</th><th>Situação</th><th>Páginas</th><th>Registros</th><th>Gravados</th><th>Dados</th><th>Marca d'água</th></tr></thead>
    <tbody>{rows.map(s => (
      <tr key={s.stream}><td><b>{s.stream}</b><div className="muted mono small">{s.table}</div></td>
        <td><span className={`badge ${s.status === 'loaded' ? 'success' : s.status === 'rolled_back' ? '' : 'running'}`}>{ST[s.status] ?? s.status}</span></td>
        <td>{fmtNum(s.pages)}</td><td>{fmtNum(s.records)}</td><td>{fmtNum(s.loaded_records)}</td>
        <td>{fmtBytes(s.raw_bytes)} <span className="muted">({fmtBytes(s.stored_bytes)})</span></td>
        <td className="mono">{s.watermark ?? '—'}</td></tr>
    ))}</tbody>
  </table>
}
