import * as echarts from 'echarts'
import { useEffect, useRef, useState } from 'react'
import { fmtNum } from '../lib/api'
import { chartColors } from '../lib/themes'

export type ChartKind = 'kpi' | 'line' | 'bar' | 'hbar' | 'stacked' | 'pie' | 'area' | 'table' | 'gauge' | 'heatmap' | 'text'


/** Converte colunas/linhas em opção ECharts. Convenção: 1ª coluna = categoria (x), demais = séries.
 *  heatmap: x, y, valor. pie: nome, valor. gauge: valor (+ opções min/max). */
export function buildOption(kind: ChartKind, columns: { name: string }[], rows: unknown[][], opts: Record<string, any> = {}): echarts.EChartsOption {
  const names = columns.map(c => c.name)
  const T = chartColors()
  const PALETTE = T.palette
  const tooltip = { backgroundColor: T.panel, borderColor: T.grid, textStyle: { color: T.ink } }
  const base: echarts.EChartsOption = { color: PALETTE, grid: { left: 48, right: 16, top: 28, bottom: 32, containLabel: true },
    tooltip: { trigger: kind === 'pie' ? 'item' : 'axis', ...tooltip }, textStyle: { fontFamily: 'inherit', color: T.text } }
  if (kind === 'pie') {
    return { ...base, legend: { orient: 'vertical', right: 0, top: 'middle', type: 'scroll', textStyle: { width: 140, overflow: 'truncate', color: T.text } },
      series: [{ type: 'pie', radius: ['45%', '78%'], center: ['34%', '50%'], avoidLabelOverlap: true, minShowLabelAngle: 14,
      data: rows.map(r => ({ name: String(r[0]), value: Number(r[1]) })),
      label: { position: 'inside', formatter: '{d}%', color: T.labelOnFill, fontWeight: 600, fontSize: 11 }, itemStyle: { borderColor: T.panel, borderWidth: 1 }, labelLine: { show: false } }] }
  }
  if (kind === 'gauge') {
    const v = Number(rows[0]?.[0] ?? 0)
    return { series: [{ type: 'gauge', min: opts.min ?? 0, max: opts.max ?? 100, startAngle: 200, endAngle: -20, radius: '95%', center: ['50%', '62%'],
      progress: { show: true, width: 12, roundCap: true }, axisLine: { roundCap: true, lineStyle: { width: 12, color: [[1, T.track]] } },
      pointer: { show: false }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { show: false },
      detail: { valueAnimation: true, offsetCenter: [0, '0%'], formatter: opts.suffix ? `{value}${opts.suffix}` : '{value}', fontSize: 24, fontWeight: 700, color: T.ink },
      data: [{ value: Math.round(v * 100) / 100 }], itemStyle: { color: PALETTE[0] } }] }
  }
  if (kind === 'heatmap') {
    const xs = [...new Set(rows.map(r => String(r[0])))]
    const ys = [...new Set(rows.map(r => String(r[1])))]
    const vals = rows.map(r => Number(r[2]))
    return { tooltip: { position: 'top', ...tooltip }, textStyle: { color: T.text }, grid: { left: 90, right: 20, top: 10, bottom: 60 },
      xAxis: { type: 'category', data: xs, axisLabel: { color: T.axis } }, yAxis: { type: 'category', data: ys, axisLabel: { color: T.axis } },
      visualMap: { min: Math.min(...vals, 0), max: Math.max(...vals, 1), calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
        inRange: { color: T.heat }, textStyle: { color: T.text } },
      series: [{ type: 'heatmap', data: rows.map(r => [xs.indexOf(String(r[0])), ys.indexOf(String(r[1])), Number(r[2])]), label: { show: xs.length * ys.length < 80 } }] }
  }
  const cats = rows.map(r => String(r[0]))
  const series = names.slice(1).map((n, i) => ({
    name: n, type: (kind === 'line' || kind === 'area') ? 'line' as const : 'bar' as const,
    data: rows.map(r => Number(r[i + 1])), smooth: kind === 'area', areaStyle: kind === 'area' ? { opacity: .15 } : undefined,
    stack: kind === 'stacked' ? 'total' : undefined, showSymbol: rows.length < 40,
  }))
  const horizontal = kind === 'hbar'
  const catAxis = { type: 'category' as const, data: cats, axisLine: { lineStyle: { color: T.grid } },
    axisLabel: { color: T.axis, ...(cats.length <= 14 ? { interval: 0, hideOverlap: false } : { hideOverlap: true }) } }
  const valAxis = { type: 'value' as const, axisLabel: { color: T.axis }, splitLine: { lineStyle: { color: T.grid } } }
  return { ...base, legend: series.length > 1 ? { top: 0, type: 'scroll', textStyle: { color: T.text } } : undefined,
    xAxis: horizontal ? valAxis : catAxis, yAxis: horizontal ? { ...catAxis, inverse: true } : valAxis, series }
}

export default function Chart({ kind, columns, rows, options, height = '100%' }: {
  kind: ChartKind; columns: { name: string }[]; rows: unknown[][]; options?: Record<string, any>; height?: string | number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [themeTick, setThemeTick] = useState(0)
  useEffect(() => {
    const on = () => setThemeTick(t => t + 1)  // redesenha com as cores do novo tema
    window.addEventListener('lake:theme', on)
    return () => window.removeEventListener('lake:theme', on)
  }, [])
  useEffect(() => {
    if (!ref.current) return
    const chart = echarts.init(ref.current, undefined, { renderer: 'svg' })
    chart.setOption(buildOption(kind, columns, rows, options))
    const ro = new ResizeObserver(() => chart.resize())
    ro.observe(ref.current)
    return () => { ro.disconnect(); chart.dispose() }
  }, [kind, columns, rows, options, themeTick])
  return <div ref={ref} style={{ width: '100%', height }} />
}

export function Kpi({ rows, columns, format }: { rows: unknown[][]; columns: { name: string }[]; format?: string }) {
  const idx = Math.max(0, columns.findIndex(c => c.name.toLowerCase() === 'value'))
  const v = rows[0]?.[idx]
  const cmpIdx = columns.findIndex(c => c.name.toLowerCase() === 'previous')
  const prev = cmpIdx >= 0 ? Number(rows[0]?.[cmpIdx]) : null
  const n = Number(v)
  let text = fmtNum(typeof v === 'number' ? v : isNaN(n) ? v : n)
  if (format === 'percent' && !isNaN(n)) text = (n * (n <= 1 ? 100 : 1)).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '%'
  if (format === 'currency' && !isNaN(n)) text = n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
  const delta = prev !== null && !isNaN(prev) && prev !== 0 ? ((n - prev) / Math.abs(prev)) * 100 : null
  return (
    <div>
      <div className="kpi-value">{text}</div>
      {delta !== null && <div className="small" style={{ color: delta >= 0 ? 'var(--ok)' : 'var(--danger)' }}>{delta >= 0 ? '▲' : '▼'} {Math.abs(delta).toFixed(1)}% vs anterior</div>}
    </div>
  )
}
