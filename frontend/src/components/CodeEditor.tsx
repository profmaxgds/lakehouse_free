import Editor, { loader, OnMount } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import 'monaco-editor/esm/vs/editor/editor.all'
import 'monaco-editor/esm/vs/basic-languages/sql/sql.contribution'
import 'monaco-editor/esm/vs/language/json/monaco.contribution'
import editorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import jsonWorker from 'monaco-editor/esm/vs/language/json/json.worker?worker'
import { useEffect, useRef, useState } from 'react'
import { currentTheme, monacoThemeName } from '../lib/themes'

// Monaco empacotado localmente (sem CDN): funciona em rede corporativa fechada
;(self as any).MonacoEnvironment = {
  getWorker(_: unknown, label: string) {
    return label === 'json' ? new jsonWorker() : new editorWorker()
  },
}
loader.config({ monaco })

export type Completion = { name: string; kind: string; columns: string[] }
let completionsRef: Completion[] = []
let registered = false

function registerSqlCompletion() {
  if (registered) return
  registered = true
  const KW = ['SELECT', 'FROM', 'WHERE', 'GROUP BY', 'ORDER BY', 'LIMIT', 'JOIN', 'LEFT JOIN', 'INNER JOIN', 'ON', 'AS',
    'WITH', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'DISTINCT', 'HAVING', 'UNION ALL',
    'INSERT INTO', 'MERGE INTO', 'CREATE TABLE', 'CREATE VIEW', 'CREATE CATALOG', 'CREATE SCHEMA', 'GRANT', 'REVOKE',
    'SHOW CATALOGS', 'SHOW SCHEMAS IN', 'SHOW TABLES IN', 'SHOW GRANTS ON TABLE', 'DESCRIBE', 'DESCRIBE HISTORY', 'OPTIMIZE',
    'USE', 'current_date()', 'date_sub', 'datediff', 'to_date', 'coalesce']
  monaco.languages.registerCompletionItemProvider('sql', {
    triggerCharacters: ['.', ' '],
    provideCompletionItems(model, position) {
      const word = model.getWordUntilPosition(position)
      const range = { startLineNumber: position.lineNumber, endLineNumber: position.lineNumber, startColumn: word.startColumn, endColumn: word.endColumn }
      const line = model.getLineContent(position.lineNumber).slice(0, position.column - 1)
      const dotted = /([a-z0-9_]+(?:\.[a-z0-9_]+)*)\.$/i.exec(line.slice(0, line.length - word.word.length))
      const S = monaco.languages.CompletionItemKind
      const out: monaco.languages.CompletionItem[] = []
      if (dotted) {
        const prefix = dotted[1].toLowerCase()
        const seen = new Set<string>()
        for (const t of completionsRef) {
          if (t.name.startsWith(prefix + '.')) {
            const next = t.name.slice(prefix.length + 1).split('.')[0]
            if (!seen.has(next)) { seen.add(next); out.push({ label: next, kind: S.Module, insertText: next, range }) }
          }
          if (t.name === prefix || t.name.endsWith('.' + prefix)) {
            t.columns.forEach(c => out.push({ label: c, kind: S.Field, insertText: c, range, detail: t.name }))
          }
        }
        return { suggestions: out }
      }
      KW.forEach(k => out.push({ label: k, kind: S.Keyword, insertText: k, range }))
      completionsRef.forEach(t => out.push({ label: t.name, kind: t.kind === 'view' ? S.Interface : S.Class, insertText: t.name, range, detail: t.kind }))
      const cols = new Set<string>()
      completionsRef.forEach(t => t.columns.forEach(c => cols.add(c)))
      cols.forEach(c => out.push({ label: c, kind: S.Field, insertText: c, range }))
      return { suggestions: out }
    },
  })
}

export function setSqlCompletions(items: Completion[]) { completionsRef = items }

export default function CodeEditor({ value, onChange, language = 'sql', height = '100%', onRun, readOnly, autoFocus }: {
  value: string; onChange?: (v: string) => void; language?: string; height?: string | number; onRun?: (selection: string) => void; readOnly?: boolean; autoFocus?: boolean
}) {
  const runRef = useRef(onRun)
  useEffect(() => { runRef.current = onRun }, [onRun])
  const [theme, setTheme] = useState(() => monacoThemeName(monaco, currentTheme()))
  useEffect(() => {
    const on = () => { const n = monacoThemeName(monaco, currentTheme()); monaco.editor.setTheme(n); setTheme(n) }
    window.addEventListener('lake:theme', on)
    return () => window.removeEventListener('lake:theme', on)
  }, [])
  const mount: OnMount = (ed) => {
    if (language === 'sql') registerSqlCompletion()
    if (autoFocus) ed.focus()
    ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => {
      const sel = ed.getModel()?.getValueInRange(ed.getSelection()!) ?? ''
      runRef.current?.(sel.trim() ? sel : ed.getValue())
    })
  }
  return (
    <Editor height={height} language={language} value={value} theme={theme} onChange={v => onChange?.(v ?? '')} onMount={mount}
      options={{ minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, wordWrap: 'on', readOnly,
        automaticLayout: true, tabSize: 2, renderLineHighlight: 'none' }} />
  )
}
