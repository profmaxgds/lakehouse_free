import { Link } from 'react-router-dom'
import { useAuth } from '../App'
import Chart from '../components/Chart'
import { PageHead, Status, useLoad, When } from '../components/ui'
import { api, fmtNum } from '../lib/api'

export default function OverviewPage() {
  const { user, can } = useAuth()
  const { data } = useLoad(() => api.get('/overview'))
  return (
    <>
      <PageHead title={`Olá, ${user.full_name || user.username}`} sub="Visão geral da plataforma" />
      <div className="content">
        {data && <>
          <div className="grid g4">
            <div className="card"><div className="stat">{fmtNum(data.tables)}</div><div className="stat-label">tabelas e views no catálogo</div></div>
            <div className="card"><div className="stat">{data.connectors_enabled}/{data.connectors}</div><div className="stat-label">conectores ativos</div></div>
            <div className="card"><div className="stat">{fmtNum(data.rows_24h)}</div><div className="stat-label">registros ingeridos em 24h</div></div>
            <div className="card"><div className="stat" style={{ color: data.failed_24h ? 'var(--danger)' : undefined }}>{data.failed_24h}</div><div className="stat-label">execuções com falha em 24h (de {data.runs_24h})</div></div>
          </div>
          <div className="grid g2" style={{ marginTop: 16 }}>
            <div className="card">
              <h2>Consultas por dia (14 dias)</h2>
              {data.queries_by_day.length ? <Chart kind="bar" height={220} columns={[{ name: 'dia' }, { name: 'consultas' }]}
                rows={data.queries_by_day.map((d: any) => [d.day.slice(5), d.count])} /> : <div className="empty">Ainda sem consultas.</div>}
            </div>
            <div className="card">
              <h2>Últimas execuções de conectores</h2>
              <table className="tbl"><tbody>
                {data.recent_runs.map((r: any) => (
                  <tr key={r.id}><td>{r.connector}</td><td><Status s={r.status} /></td><td>{fmtNum(r.rows)} reg.</td><td><When v={r.created_at} /></td></tr>
                ))}
                {!data.recent_runs.length && <tr><td className="empty">Nenhuma execução ainda.{can('manage_connectors') && <> <Link to="/conectores">Cadastre um conector</Link>.</>}</td></tr>}
              </tbody></table>
            </div>
          </div>
        </>}
        <div className="card" style={{ marginTop: 16 }}>
          <h2>Primeiros passos</h2>
          <ol className="small" style={{ lineHeight: 1.9, margin: 0, paddingLeft: 18 }}>
            <li>Em <b>Storage</b>, aponte a plataforma para o ADLS Gen2 (conta, contêiner e identidade).</li>
            <li>Em <b>Cofres e credenciais</b>, conecte o Azure Key Vault e cadastre as credenciais de cada ferramenta.</li>
            <li>Em <b>Conectores de API</b>, escolha um modelo (Tanium, Qualys, CrowdStrike, Defender…), teste e ative.</li>
            <li>Em <b>Acessos</b>, crie grupos e conceda permissões por catálogo, schema ou tabela.</li>
            <li>Analise no <b>Editor SQL</b> ou nos <b>Notebooks</b> e publique indicadores em <b>Painéis</b>.</li>
          </ol>
        </div>
      </div>
    </>
  )
}
