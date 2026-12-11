import { marked } from 'marked'
import { useEffect, useMemo, useRef, useState } from 'react'
import { PageHead } from '../components/ui'

const files = import.meta.glob('../manual/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>

type Section = { id: string; title: string; md: string; subs: { id: string; title: string }[]; text: string }

const slug = (s: string) => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '')

function buildSections(): Section[] {
  const all = Object.keys(files).sort().map(k => files[k]).join('\n\n')
  const out: Section[] = []
  let cur: Section | null = null
  let inCode = false
  for (const line of all.split('\n')) {
    if (line.startsWith('```')) inCode = !inCode
    if (!inCode && /^# /.test(line)) {
      const title = line.slice(2).trim()
      cur = { id: slug(title), title, md: '', subs: [], text: '' }
      out.push(cur)
      continue
    }
    if (!cur) continue
    if (!inCode && /^## /.test(line)) {
      const t = line.slice(3).trim()
      cur.subs.push({ id: `${cur.id}--${slug(t)}`, title: t })
    }
    cur.md += line + '\n'
  }
  out.forEach(s => { s.text = s.md.replace(/[#|`*>_-]/g, ' ').toLowerCase() })
  return out
}

function render(sec: Section, term: string): string {
  const renderer = new marked.Renderer()
  renderer.heading = ({ text, depth }) => {
    const id = depth === 2 ? `${sec.id}--${slug(text)}` : slug(text)
    return `<h${depth + 1} id="${id}">${marked.parseInline(text)}</h${depth + 1}>`
  }
  let html = `<h2>${marked.parseInline(sec.title)}</h2>` + (marked.parse(sec.md, { renderer, gfm: true }) as string)
  if (term.length >= 3) {
    const rx = new RegExp(`(?![^<]*>)(${term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi')
    html = html.replace(rx, '<mark>$1</mark>')
  }
  return html
}

export default function ManualPage() {
  const sections = useMemo(buildSections, [])
  const [current, setCurrent] = useState(() => {
    const h = decodeURIComponent((window.location.hash.split('?s=')[1] ?? ''))
    return sections.some(s => s.id === h) ? h : sections[0].id
  })
  const [q, setQ] = useState('')
  const body = useRef<HTMLDivElement>(null)
  const term = q.trim().toLowerCase()
  const hits = term.length >= 3 ? sections.filter(s => s.text.includes(term) || s.title.toLowerCase().includes(term)) : null
  const idx = sections.findIndex(s => s.id === current)
  const sec = sections[idx] ?? sections[0]

  useEffect(() => { body.current?.scrollTo({ top: 0 }) }, [current])
  useEffect(() => {
    if (term.length >= 3) body.current?.querySelector('mark')?.scrollIntoView({ block: 'center' })
  }, [current, term])

  const go = (id: string, sub?: string) => {
    setCurrent(id)
    if (sub) setTimeout(() => document.getElementById(sub)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
  }
  const snippet = (s: Section) => {
    const i = s.text.indexOf(term)
    return i < 0 ? '' : '…' + s.text.slice(Math.max(0, i - 50), i + 80).replace(/\s+/g, ' ') + '…'
  }

  return (
    <>
      <PageHead title="Manual" sub="Como usar cada tela, como os dados são gravados, permissões, indicadores e solução de problemas"
        actions={<button onClick={() => window.print()}>Imprimir / PDF</button>} />
      <div className="content full">
        <div className="manual-layout">
          <aside className="manual-toc">
            <input placeholder="Buscar no manual…" value={q} onChange={e => setQ(e.target.value)} />
            {hits ? <>
              <div className="muted small" style={{ margin: '8px 4px' }}>{hits.length} seção(ões) com “{q}”</div>
              {hits.map(s => (
                <div key={s.id} className={`toc-item ${s.id === current ? 'sel' : ''}`} onClick={() => go(s.id)}>
                  <b>{s.title}</b><div className="small muted">{snippet(s)}</div>
                </div>
              ))}
            </> : sections.map((s, i) => (
              <div key={s.id}>
                <div className={`toc-item ${s.id === current ? 'sel' : ''}`} onClick={() => go(s.id)}>{i + 1}. {s.title}</div>
                {s.id === current && s.subs.map(x => <div key={x.id} className="toc-sub" onClick={() => go(s.id, x.id)}>{x.title}</div>)}
              </div>
            ))}
          </aside>
          <div className="manual-body" ref={body}>
            <article className="md" dangerouslySetInnerHTML={{ __html: render(sec, term) }} />
            <div className="row" style={{ marginTop: 32, borderTop: '1px solid var(--line)', paddingTop: 16 }}>
              {idx > 0 && <button onClick={() => go(sections[idx - 1].id)}>← {sections[idx - 1].title}</button>}
              <div style={{ flex: 1 }} />
              {idx < sections.length - 1 && <button className="primary" onClick={() => go(sections[idx + 1].id)}>{sections[idx + 1].title} →</button>}
            </div>
          </div>
        </div>
      </div>
    </>
  )
}
