import { useState } from 'react'
import { useAuth } from '../App'
import CodeEditor from '../components/CodeEditor'
import { Field, PageHead, useLoad, useToast } from '../components/ui'
import { api } from '../lib/api'

/* Acelerador nativo (Comet/Gluten), comparativo de consultas e manutenção (OPTIMIZE/ZORDER/VACUUM). */
export default function PerformancePage() {
  const { can } = useAuth()
  const toast = useToast()
  const acc = useLoad(() => api.get('/performance/accelerator'))
  const maint = useLoad(() => api.get('/performance/maintenance'))
  const [sql, setSql] = useState('SELECT unidade, criticidade, count(*) AS hosts, avg(risco) AS risco_medio\nFROM exemplo.gold.ativo_360\nGROUP BY unidade, criticidade\nORDER BY risco_medio DESC')
  const [repeats, setRepeats] = useState(3)
  const [res, setRes] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [cfg, setCfg] = useState<any>(null)
  const a = acc.data

  const bench = async () => {
    setBusy(true); setRes(null)
    try { setRes(await api.post('/performance/benchmark', { sql, repeats })) } catch (e: any) { toast(e.message, true) } finally { setBusy(false) }
  }
  const saveMaint = async () => {
    try { await api.put('/performance/maintenance', cfg); toast('manutenção salva'); setCfg(null); maint.reload() } catch (e: any) { toast(e.message, true) }
  }
  const runs = res?.runs ?? {}
  const maxMs = Math.max(1, ...Object.values(runs).map((r: any) => r.median_ms))
  return (
    <>
      <PageHead title="Desempenho" sub="Acelerador nativo (experimental), comparativo de consultas e manutenção das tabelas" />
      <div className="content stack">
        <div className="grid g3">
          <div className="card">
            <div className="muted small">Acelerador do cluster</div>
            <h2 style={{ margin: '4px 0' }}>{a ? ({ comet: 'DataFusion Comet', gluten: 'Gluten + Velox', none: 'nenhum' } as any)[a.kind] ?? a.kind : '…'}</h2>
            {a && <span className={'badge ' + (a.enabled ? 'ok' : '')}>{a.kind === 'none' ? 'Spark padrão (JVM)' : a.enabled ? 'ativo' : 'instalado, desligado'}</span>}
            {a?.offheap && <div className="small muted" style={{ marginTop: 6 }}>memória fora do heap: {a.offheap}</div>}
          </div>
          <div className="card" style={{ gridColumn: 'span 2' }}>
            <div className="small">O acelerador troca operadores do Spark (leitura de Parquet, filtros, projeções, agregações, joins, shuffle) por versões nativas
              vetorizadas em Rust (Comet) ou C++ (Velox). O que não for suportado volta sozinho para o Spark normal, então o resultado é o mesmo.
              Ganho típico em consultas analíticas: <b>1,5× a 3×</b>; em consultas pequenas pode não haver ganho.</div>
            <div className="small muted" style={{ marginTop: 6 }}>Para instalar: no <code>.env</code> defina <code>LAKE_ACCELERATOR_BUILD=comet</code> e rode <code>./iniciar.sh atualizar</code>.
              Para desligar sem reconstruir: <code>LAKE_ACCELERATOR=off</code>. É experimental: valide os resultados aqui antes de ligar em produção.</div>
          </div>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Comparar uma consulta</h3>
          <div style={{ height: 150, border: '1px solid var(--line)', borderRadius: 6 }}><CodeEditor language="sql" value={sql} onChange={setSql} /></div>
          <div className="row" style={{ marginTop: 8 }}>
            <Field label="Repetições"><select value={repeats} onChange={e => setRepeats(Number(e.target.value))} style={{ width: 90 }}>{[1, 3, 5].map(n => <option key={n}>{n}</option>)}</select></Field>
            <button className="primary" disabled={busy} onClick={bench} style={{ alignSelf: 'end' }}>{busy ? 'Medindo…' : a?.kind && a.kind !== 'none' ? 'Comparar Spark × acelerado' : 'Medir no Spark'}</button>
            <span className="small muted" style={{ alignSelf: 'end' }}>Só leitura, com as suas permissões. O resultado é descartado (não trafega); mede a mediana após um aquecimento.</span>
          </div>
          {res && <div className="stack" style={{ marginTop: 12 }}>
            {res.note && <div className="alert info-box small">{res.note}</div>}
            {res.speedup != null && <div className={'alert ' + (res.speedup >= 1.1 ? 'ok' : '')}><b>{String(res.speedup).replace('.', ',')}×</b> {res.speedup >= 1.1 ? 'mais rápido com o acelerador' : res.speedup <= 0.9 ? 'mais lento com o acelerador (deixe esta consulta no Spark padrão)' : 'praticamente igual'}</div>}
            {Object.entries(runs).map(([label, r]: any) => (
              <div key={label} className="bench-row">
                <div className="bench-label">{label === 'spark' ? 'Spark padrão' : 'Acelerado'}</div>
                <div className="bench-bar"><span className={label} style={{ width: `${(r.median_ms / maxMs) * 100}%` }} /></div>
                <div className="bench-ms mono">{r.median_ms.toLocaleString('pt-BR')} ms</div>
                <div className="small muted">{r.operators.native}/{r.operators.total} operadores nativos</div>
              </div>))}
            {runs.acelerado?.operators?.fallback_ops?.length > 0 && <div className="small">Ficaram no Spark: <span className="mono">{runs.acelerado.operators.fallback_ops.join(', ')}</span></div>}
            <details><summary className="small">Planos de execução</summary>
              {Object.entries(runs).map(([label, r]: any) => <div key={label}><b className="small">{label}</b><pre className="log" style={{ maxHeight: 260 }}>{r.plan}</pre></div>)}</details>
          </div>}
        </div>

        <div className="card">
          <div className="row"><h3 style={{ margin: 0 }}>Manutenção diária (2h)</h3><span style={{ flex: 1 }} />
            {can('manage_settings') && !cfg && maint.data && <button className="sm" onClick={() => setCfg({ ...maint.data.config })}>Editar</button>}</div>
          <p className="small muted">OPTIMIZE compacta arquivos pequenos e, com colunas de clusterização (definidas no catálogo ou com <code>CLUSTER BY</code> no pipeline), ordena por elas
            (<code>ZORDER BY</code>) para que filtros leiam menos arquivos. VACUUM apaga arquivos antigos depois do período de retenção (a viagem no tempo vai até esse limite).</p>
          {cfg ? <div className="stack">
            <div className="grid g3">
              <Field label="Tabelas" hint="sintaxe multi-alvo: vírgulas, curinga * e exclusão com - (ex.: *,-system.*,-seguranca.bronze*)">
                <input className="mono" value={cfg.targets} onChange={e => setCfg({ ...cfg, targets: e.target.value })} /></Field>
              <Field label="Retenção do VACUUM (horas)" hint="mínimo 168 (7 dias)"><input type="number" min={168} value={cfg.vacuum_hours} onChange={e => setCfg({ ...cfg, vacuum_hours: Number(e.target.value) })} /></Field>
              <Field label="ZORDER"><label className="check" style={{ marginTop: 8 }}><input type="checkbox" checked={cfg.zorder} onChange={e => setCfg({ ...cfg, zorder: e.target.checked })} /> ordenar pelas colunas de clusterização</label></Field>
            </div>
            <div className="row"><button onClick={() => setCfg(null)}>Cancelar</button><button className="primary" onClick={saveMaint}>Salvar</button></div>
          </div> : maint.data && <div className="small">Tabelas: <code>{maint.data.config.targets}</code> · VACUUM {maint.data.config.vacuum_hours} h · ZORDER {maint.data.config.zorder ? 'ligado' : 'desligado'}</div>}
          {maint.data?.config?.error && <div className="alert err small">{maint.data.config.error}</div>}
          {maint.data && <table className="tbl small" style={{ marginTop: 10 }}><thead><tr><th>Tabela</th><th>Clusterização (ZORDER BY)</th></tr></thead><tbody>
            {maint.data.plan.slice(0, 200).map((p: any) => <tr key={p.table}><td className="mono">{p.table}</td><td className="mono">{p.clustering.join(', ') || <span className="muted">—</span>}</td></tr>)}
            {!maint.data.plan.length && <tr><td colSpan={2} className="empty">Nenhuma tabela no alvo.</td></tr>}
          </tbody></table>}
        </div>
      </div>
    </>
  )
}
