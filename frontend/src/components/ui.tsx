import { ReactNode, createContext, useCallback, useContext, useEffect, useState } from 'react'
import { fmtDate } from '../lib/api'

/* ---------------------------------------------------------------- toasts */
type Toast = { id: number; text: string; err?: boolean }
const ToastCtx = createContext<(text: string, err?: boolean) => void>(() => {})
export const useToast = () => useContext(ToastCtx)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const push = useCallback((text: string, err = false) => {
    const id = Date.now() + Math.random()
    setItems(x => [...x, { id, text, err }])
    setTimeout(() => setItems(x => x.filter(t => t.id !== id)), err ? 7000 : 3500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts">{items.map(t => <div key={t.id} className={`toast ${t.err ? 'err' : ''}`}>{t.text}</div>)}</div>
    </ToastCtx.Provider>
  )
}

/* ---------------------------------------------------------------- hooks */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const reload = useCallback(() => {
    setLoading(true)
    fn().then(d => { setData(d); setError(null) }).catch(e => setError(e.message)).finally(() => setLoading(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(() => { reload() }, [reload])
  return { data, error, loading, reload, setData }
}

/* ---------------------------------------------------------------- componentes */
export function Modal({ title, onClose, children, footer, wide }: {
  title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean
}) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])
  return (
    <div className="overlay" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? 'wide' : ''}`}>
        <div className="modal-head"><h2>{title}</h2><button className="ghost" onClick={onClose} aria-label="Fechar">✕</button></div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <label className="f"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: [T, string][] }) {
  return <div className="tabs">{items.map(([k, l]) => <button key={k} className={value === k ? 'on' : ''} onClick={() => onChange(k)}>{l}</button>)}</div>
}

export function Status({ s }: { s?: string | null }) {
  if (!s) return <span className="badge">—</span>
  const label: Record<string, string> = { success: 'sucesso', failed: 'falhou', running: 'executando', queued: 'na fila',
    paused: 'pausado', cancelled: 'cancelado',
    pending: 'pendente', approved: 'aprovado', denied: 'negado', error: 'erro', ok: 'ok' }
  return <span className={`badge ${s}`}>{label[s] ?? s}</span>
}

export function ResultGrid({ columns, rows, max = 2000 }: { columns: { name: string; type?: string }[]; rows: unknown[][]; max?: number }) {
  if (!columns.length) return <div className="empty">Sem colunas no resultado.</div>
  return (
    <div className="result-grid">
      <table className="tbl">
        <thead><tr><th>#</th>{columns.map(c => <th key={c.name} title={c.type}>{c.name}</th>)}</tr></thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i}><td className="idx">{i + 1}</td>{r.map((v, j) => <td key={j} title={cellText(v)}>{cellText(v)}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function cellText(v: unknown): string {
  if (v === null || v === undefined) return 'NULL'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

export function Confirm({ text, onYes, onClose }: { text: string; onYes: () => void; onClose: () => void }) {
  return (
    <Modal title="Confirmar" onClose={onClose} footer={<><button onClick={onClose}>Cancelar</button><button className="primary" onClick={() => { onYes(); onClose() }}>Confirmar</button></>}>
      <p>{text}</p>
    </Modal>
  )
}

export function MultiSelect({ options, value, onChange }: { options: { id: number; name: string }[]; value: number[]; onChange: (v: number[]) => void }) {
  return (
    <div className="row" style={{ gap: 4 }}>
      {options.map(o => {
        const on = value.includes(o.id)
        return <button type="button" key={o.id} className={`sm ${on ? 'primary' : ''}`} onClick={() => onChange(on ? value.filter(x => x !== o.id) : [...value, o.id])}>{o.name}</button>
      })}
      {!options.length && <span className="muted small">nenhum grupo</span>}
    </div>
  )
}

export function When({ v }: { v?: string | null }) { return <span className="muted small">{fmtDate(v)}</span> }

export function PageHead({ title, sub, actions }: { title: string; sub?: string; actions?: ReactNode }) {
  return (
    <div className="topbar">
      <div><h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>
      <div className="spacer" />
      {actions}
    </div>
  )
}
