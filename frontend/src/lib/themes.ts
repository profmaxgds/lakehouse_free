/** Temas da interface. Cada tema define as cores básicas; as demais (fundos suaves, alertas, menu)
 *  são derivadas aqui para manter tudo coerente. O editor de código (Monaco) e os gráficos (ECharts)
 *  também seguem o tema escolhido. */

export type Theme = {
  id: string
  label: string
  group: 'Plataforma' | 'Programação' | 'Acessibilidade'
  dark: boolean
  c: {
    bg: string; panel: string; ink: string; ink2: string; ink3: string; line: string
    brand: string; brandInk: string; brandOn?: string
    danger: string; warn: string; ok: string
    side?: string; sideInk?: string; sideActive?: string; sideActiveInk?: string
    lineSoft?: string; panel2?: string
  }
  palette: string[]
  code: { keyword: string; string: string; number: string; comment: string; type: string; fn?: string }
}

export const THEMES: Theme[] = [
  {
    id: 'azul-claro', label: 'Azul claro', group: 'Plataforma', dark: false,
    c: { bg: '#f4f5f7', panel: '#ffffff', panel2: '#f8f9fb', ink: '#191919', ink2: '#5f6670', ink3: '#8a9099', line: '#e3e6eb',
      lineSoft: '#eceef1', brand: '#1b64be', brandInk: '#1757ac', danger: '#dc3c3d', warn: '#c98a00', ok: '#0a9a20' },
    palette: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
    code: { keyword: '#1b64be', string: '#a31515', number: '#098658', comment: '#6a737d', type: '#6a4ce2' },
  },
  {
    id: 'azul-menu-escuro', label: 'Azul com menu escuro', group: 'Plataforma', dark: false,
    c: { bg: '#f4f5f7', panel: '#ffffff', panel2: '#f8f9fb', ink: '#191919', ink2: '#5f6670', ink3: '#8a9099', line: '#e3e6eb',
      lineSoft: '#eceef1', brand: '#1b64be', brandInk: '#1757ac', danger: '#dc3c3d', warn: '#c98a00', ok: '#0a9a20',
      side: '#0f2340', sideInk: '#c3d2e8', sideActive: '#1b64be', sideActiveInk: '#ffffff' },
    palette: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
    code: { keyword: '#1b64be', string: '#a31515', number: '#098658', comment: '#6a737d', type: '#6a4ce2' },
  },
  {
    id: 'azul-escuro', label: 'Azul escuro', group: 'Plataforma', dark: true,
    c: { bg: '#111214', panel: '#191919', panel2: '#202124', ink: '#efefef', ink2: '#a9adb3', ink3: '#80858c', line: '#2c2e33',
      lineSoft: '#26282c', brand: '#338ced', brandInk: '#84b9f3', danger: '#eb6263', warn: '#e0a526', ok: '#3ccf55', side: '#151617' },
    palette: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'],
    code: { keyword: '#569cd6', string: '#ce9178', number: '#b5cea8', comment: '#6a9955', type: '#4ec9b0' },
  },
  {
    id: 'verde', label: 'Verde (versão anterior)', group: 'Plataforma', dark: false,
    c: { bg: '#f4f6f8', panel: '#ffffff', ink: '#17212b', ink2: '#4a5866', ink3: '#7a8794', line: '#e1e6eb', lineSoft: '#eef1f4',
      brand: '#0e7c66', brandInk: '#0a5f4e', danger: '#c0392b', warn: '#b7791f', ok: '#1e8e3e',
      side: '#10201c', sideInk: '#c9d8d3', sideActive: '#0e7c66', sideActiveInk: '#ffffff' },
    palette: ['#0e7c66', '#3b6fd8', '#d9822b', '#8e5cc4', '#c0392b', '#2a9db0', '#7a8794', '#b7a12c'],
    code: { keyword: '#0e7c66', string: '#a31515', number: '#098658', comment: '#6a737d', type: '#3b6fd8' },
  },
  {
    id: 'dracula', label: 'Dracula', group: 'Programação', dark: true,
    c: { bg: '#21222c', panel: '#282a36', ink: '#f8f8f2', ink2: '#c9cbd9', ink3: '#8f95b2', line: '#44475a', lineSoft: '#343746',
      brand: '#bd93f9', brandInk: '#d6bcfa', brandOn: '#21222c', danger: '#ff5555', warn: '#f1fa8c', ok: '#50fa7b', side: '#1e1f29' },
    palette: ['#bd93f9', '#50fa7b', '#ffb86c', '#8be9fd', '#ff79c6', '#f1fa8c', '#ff5555', '#6272a4'],
    code: { keyword: '#ff79c6', string: '#f1fa8c', number: '#bd93f9', comment: '#6272a4', type: '#8be9fd', fn: '#50fa7b' },
  },
  {
    id: 'monokai', label: 'Monokai', group: 'Programação', dark: true,
    c: { bg: '#1e1f1c', panel: '#272822', ink: '#f8f8f2', ink2: '#cfcfc2', ink3: '#90908a', line: '#49483e', lineSoft: '#3a3b33',
      brand: '#a6e22e', brandInk: '#c6f070', brandOn: '#1e1f1c', danger: '#f92672', warn: '#e6db74', ok: '#a6e22e', side: '#1a1b18' },
    palette: ['#a6e22e', '#66d9ef', '#fd971f', '#ae81ff', '#f92672', '#e6db74', '#a1efe4', '#75715e'],
    code: { keyword: '#f92672', string: '#e6db74', number: '#ae81ff', comment: '#75715e', type: '#66d9ef', fn: '#a6e22e' },
  },
  {
    id: 'one-dark', label: 'One Dark', group: 'Programação', dark: true,
    c: { bg: '#21252b', panel: '#282c34', ink: '#dcdfe4', ink2: '#abb2bf', ink3: '#7f848e', line: '#3e4451', lineSoft: '#333842',
      brand: '#61afef', brandInk: '#8cc4f4', brandOn: '#1b1f24', danger: '#e06c75', warn: '#e5c07b', ok: '#98c379', side: '#1e2227' },
    palette: ['#61afef', '#98c379', '#e5c07b', '#c678dd', '#e06c75', '#56b6c2', '#d19a66', '#abb2bf'],
    code: { keyword: '#c678dd', string: '#98c379', number: '#d19a66', comment: '#7f848e', type: '#e5c07b', fn: '#61afef' },
  },
  {
    id: 'nord', label: 'Nord', group: 'Programação', dark: true,
    c: { bg: '#2e3440', panel: '#3b4252', ink: '#eceff4', ink2: '#d8dee9', ink3: '#a3abb9', line: '#4c566a', lineSoft: '#434c5e',
      brand: '#88c0d0', brandInk: '#a3d3e0', brandOn: '#2e3440', danger: '#bf616a', warn: '#ebcb8b', ok: '#a3be8c', side: '#2a2f3a' },
    palette: ['#88c0d0', '#a3be8c', '#ebcb8b', '#b48ead', '#bf616a', '#81a1c1', '#d08770', '#8fbcbb'],
    code: { keyword: '#81a1c1', string: '#a3be8c', number: '#b48ead', comment: '#7b88a1', type: '#8fbcbb', fn: '#88c0d0' },
  },
  {
    id: 'solarized-escuro', label: 'Solarized escuro', group: 'Programação', dark: true,
    c: { bg: '#002b36', panel: '#073642', ink: '#eee8d5', ink2: '#93a1a1', ink3: '#6f8a91', line: '#1e4f5c', lineSoft: '#0f4350',
      brand: '#268bd2', brandInk: '#6cb6eb', brandOn: '#fdf6e3', danger: '#dc322f', warn: '#b58900', ok: '#859900', side: '#00252e' },
    palette: ['#268bd2', '#859900', '#b58900', '#6c71c4', '#dc322f', '#2aa198', '#cb4b16', '#d33682'],
    code: { keyword: '#859900', string: '#2aa198', number: '#d33682', comment: '#586e75', type: '#b58900', fn: '#268bd2' },
  },
  {
    id: 'solarized-claro', label: 'Solarized claro', group: 'Programação', dark: false,
    c: { bg: '#eee8d5', panel: '#fdf6e3', ink: '#073642', ink2: '#586e75', ink3: '#7f8e8f', line: '#ddd6c1', lineSoft: '#e9e2cd',
      brand: '#268bd2', brandInk: '#1a6fa8', danger: '#dc322f', warn: '#b58900', ok: '#859900', side: '#f5efdc' },
    palette: ['#268bd2', '#859900', '#b58900', '#6c71c4', '#dc322f', '#2aa198', '#cb4b16', '#d33682'],
    code: { keyword: '#859900', string: '#2aa198', number: '#d33682', comment: '#93a1a1', type: '#b58900', fn: '#268bd2' },
  },
  {
    id: 'github-escuro', label: 'GitHub escuro', group: 'Programação', dark: true,
    c: { bg: '#0d1117', panel: '#161b22', ink: '#e6edf3', ink2: '#9da7b3', ink3: '#7d8590', line: '#30363d', lineSoft: '#21262d',
      brand: '#2f81f7', brandInk: '#79b8ff', danger: '#f85149', warn: '#d29922', ok: '#3fb950', side: '#010409' },
    palette: ['#2f81f7', '#3fb950', '#d29922', '#a371f7', '#f85149', '#39c5cf', '#db6d28', '#8b949e'],
    code: { keyword: '#ff7b72', string: '#a5d6ff', number: '#79c0ff', comment: '#8b949e', type: '#ffa657', fn: '#d2a8ff' },
  },
  {
    id: 'alto-contraste', label: 'Alto contraste', group: 'Acessibilidade', dark: true,
    c: { bg: '#000000', panel: '#0a0a0a', panel2: '#141414', ink: '#ffffff', ink2: '#f0f0f0', ink3: '#c8c8c8', line: '#8a8a8a',
      lineSoft: '#4d4d4d', brand: '#3ea6ff', brandInk: '#8fcbff', brandOn: '#000000', danger: '#ff6b6b', warn: '#ffd633', ok: '#5ef08a',
      side: '#000000', sideActive: '#3ea6ff', sideActiveInk: '#000000' },
    palette: ['#3ea6ff', '#5ef08a', '#ffd633', '#ff8af0', '#ff6b6b', '#5ff5f5', '#ffa64d', '#ffffff'],
    code: { keyword: '#3ea6ff', string: '#ffd633', number: '#5ef08a', comment: '#c8c8c8', type: '#ff8af0' },
  },
]

export const AUTO = 'automatico'
const FALLBACK = 'azul-claro'

// ----------------------------------------------------------------------------- cores
function hex(c: string): [number, number, number] {
  const h = c.replace('#', '')
  const f = h.length === 3 ? h.split('').map(x => x + x).join('') : h
  return [parseInt(f.slice(0, 2), 16), parseInt(f.slice(2, 4), 16), parseInt(f.slice(4, 6), 16)]
}
/** mistura `a` com `b` (p = fração de b) */
export function mix(a: string, b: string, p: number): string {
  const x = hex(a), y = hex(b)
  return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * p).toString(16).padStart(2, '0')).join('')
}
function luminance(c: string): number {
  const [r, g, b] = hex(c).map(v => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
/** texto legível (branco ou quase preto) sobre a cor `c` */
function readableOn(c: string): string { return luminance(c) > 0.45 ? '#111111' : '#ffffff' }

export function resolveTheme(id: string | null | undefined): Theme {
  let tid = id || FALLBACK
  if (tid === AUTO) {
    const dark = typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches
    tid = dark ? 'azul-escuro' : 'azul-claro'
  }
  return THEMES.find(t => t.id === tid) ?? THEMES[0]
}

export function themeVars(t: Theme): Record<string, string> {
  const c = t.c
  const d = t.dark
  const side = c.side ?? (d ? mix(c.bg, '#000000', 0.15) : c.panel)
  const sideDark = luminance(side) < 0.2
  const sideInk = c.sideInk ?? (sideDark ? mix(c.ink, side, 0.25) : c.ink2)
  const statusInk = (x: string) => d ? x : mix(x, '#000000', 0.35)
  const tint = (x: string) => mix(c.panel, x, d ? 0.18 : 0.11)
  return {
    '--bg': c.bg, '--panel': c.panel, '--panel-2': c.panel2 ?? mix(c.panel, c.ink, d ? 0.04 : 0.025),
    '--ink': c.ink, '--ink-2': c.ink2, '--ink-3': c.ink3,
    '--line': c.line, '--line-2': c.lineSoft ?? mix(c.panel, c.line, 0.6), '--line-strong': mix(c.line, c.ink, 0.18),
    '--hover': mix(c.panel, c.ink, d ? 0.06 : 0.035),
    '--brand': c.brand, '--brand-2': c.brandInk, '--brand-on': c.brandOn ?? readableOn(c.brand),
    '--brand-hover': d ? mix(c.brand, '#ffffff', 0.12) : mix(c.brand, '#000000', 0.12), '--brand-tint': tint(c.brand),
    '--danger': statusInk(c.danger), '--danger-fill': c.danger, '--danger-tint': tint(c.danger),
    '--warn': statusInk(c.warn), '--warn-fill': c.warn, '--warn-tint': tint(c.warn),
    '--ok': statusInk(c.ok), '--ok-fill': c.ok, '--ok-tint': tint(c.ok),
    '--input-bg': d ? mix(c.panel, c.bg, 0.5) : c.panel,
    '--side': side, '--side-2': mix(side, sideDark ? '#ffffff' : c.ink, sideDark ? 0.07 : 0.045),
    '--side-ink': sideInk, '--side-head': sideDark ? mix(sideInk, side, 0.35) : c.ink3,
    '--side-strong': sideDark ? '#ffffff' : c.ink, '--side-line': sideDark ? mix(side, '#ffffff', 0.08) : c.line,
    '--side-active': c.sideActive ?? (sideDark && !d ? c.brand : tint(c.brand)),
    '--side-active-ink': c.sideActiveInk ?? (sideDark && !d ? '#ffffff' : c.brandInk),
    '--tag-bg': tint(c.brand), '--tag-ink': c.brandInk,
    '--code-bg': d ? mix(c.bg, '#000000', 0.25) : '#0f1720', '--code-ink': d ? c.ink2 : '#d8e6e1',
    '--code-inline': mix(c.panel, c.ink, d ? 0.1 : 0.06),
    '--mark': d ? mix(c.warn, '#000000', 0.45) : '#fde68a',
    '--overlay': d ? 'rgba(0,0,0,.6)' : 'rgba(15,23,42,.45)',
    '--shadow': d ? 'none' : '0 1px 2px rgba(16,24,40,.05), 0 1px 3px rgba(16,24,40,.05)',
    '--shadow-lg': d ? '0 20px 50px rgba(0,0,0,.6)' : '0 20px 50px rgba(0,0,0,.22)',
    '--login-a': d ? c.bg : mix(c.brand, '#000000', 0.62), '--login-b': d ? mix(c.bg, c.brand, 0.35) : c.brand,
  }
}

let current: Theme = THEMES[0]
export const currentTheme = () => current

/** Ícone da aba do navegador na cor da marca do tema (o mesmo símbolo da tela de login). */
function setFavicon(bg: string, fg: string) {
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='${bg}'/><path d='M5 23l7-12 5 7 4-5 6 10z' fill='${fg}'/></svg>`
  let link = document.querySelector<HTMLLinkElement>('link#lake-favicon')
  if (!link) { link = document.createElement('link'); link.id = 'lake-favicon'; link.rel = 'icon'; document.head.appendChild(link) }
  link.href = 'data:image/svg+xml,' + encodeURIComponent(svg)
  document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')?.setAttribute('content', bg)
}

export function applyTheme(id: string | null | undefined): Theme {
  const t = resolveTheme(id)
  current = t
  const root = document.documentElement
  for (const [k, v] of Object.entries(themeVars(t))) root.style.setProperty(k, v)
  root.dataset.theme = t.id
  root.style.colorScheme = t.dark ? 'dark' : 'light'
  setFavicon(t.c.brand, t.c.brandOn ?? readableOn(t.c.brand))
  window.dispatchEvent(new CustomEvent('lake:theme', { detail: t.id }))
  return t
}

/** Escolha local (vale antes do login e enquanto a preferência do servidor não chega) */
const KEY = 'lake.theme'
export function savedTheme(): string | null { try { return localStorage.getItem(KEY) } catch { return null } }
export function saveThemeLocal(id: string) { try { localStorage.setItem(KEY, id) } catch { /* sem storage */ } }

// ----------------------------------------------------------------------------- Monaco
const defined = new Set<string>()
export function monacoThemeName(monaco: any, t: Theme = current): string {
  const name = 'lake-' + t.id
  if (!defined.has(name)) {
    const strip = (x: string) => x.replace('#', '')
    const v = themeVars(t)
    monaco.editor.defineTheme(name, {
      base: t.dark ? 'vs-dark' : 'vs', inherit: true,
      rules: [
        { token: 'keyword', foreground: strip(t.code.keyword), fontStyle: 'bold' },
        { token: 'string', foreground: strip(t.code.string) },
        { token: 'string.sql', foreground: strip(t.code.string) },
        { token: 'keyword.sql', foreground: strip(t.code.keyword), fontStyle: 'bold' },
        { token: 'number.sql', foreground: strip(t.code.number) },
        { token: 'comment.sql', foreground: strip(t.code.comment), fontStyle: 'italic' },
        { token: 'predefined.sql', foreground: strip(t.code.fn ?? t.code.type) },
        { token: 'operator.sql', foreground: strip(t.c.ink2) },
        { token: 'identifier.quote.sql', foreground: strip(t.code.type) },
        { token: 'number', foreground: strip(t.code.number) },
        { token: 'comment', foreground: strip(t.code.comment), fontStyle: 'italic' },
        { token: 'type', foreground: strip(t.code.type) },
        { token: 'predefined', foreground: strip(t.code.fn ?? t.code.type) },
        { token: 'operator', foreground: strip(t.c.ink2) },
        { token: 'key', foreground: strip(t.code.type) },
        { token: 'string.key.json', foreground: strip(t.code.type) },
        { token: 'string.value.json', foreground: strip(t.code.string) },
      ],
      colors: {
        'editor.background': t.c.panel, 'editor.foreground': t.c.ink,
        'editorLineNumber.foreground': t.c.ink3, 'editorLineNumber.activeForeground': t.c.ink2,
        'editor.selectionBackground': mix(t.c.panel, t.c.brand, t.dark ? 0.35 : 0.22),
        'editor.lineHighlightBackground': v['--panel-2'], 'editorCursor.foreground': t.c.brand,
        'editorWidget.background': v['--panel-2'], 'editorSuggestWidget.background': t.c.panel,
        'editorSuggestWidget.selectedBackground': v['--brand-tint'], 'editorGutter.background': t.c.panel,
        // texto das sugestões: sem isto a linha selecionada herdava o branco do Monaco sobre o fundo claro do tema
        'editorSuggestWidget.foreground': t.c.ink, 'editorSuggestWidget.selectedForeground': t.c.ink,
        'editorSuggestWidget.highlightForeground': t.c.brand, 'editorSuggestWidget.focusHighlightForeground': t.c.brand,
        'editorSuggestWidget.selectedIconForeground': t.c.ink, 'editorSuggestWidget.border': v['--line'],
        'list.activeSelectionForeground': t.c.ink, 'list.focusForeground': t.c.ink, 'list.hoverForeground': t.c.ink,
      },
    })
    defined.add(name)
  }
  return name
}

// ----------------------------------------------------------------------------- ECharts
export function chartColors(t: Theme = current) {
  const v = themeVars(t)
  return { palette: t.palette, text: t.c.ink2, axis: t.c.ink3, grid: v['--line-2'], panel: t.c.panel, ink: t.c.ink,
    track: v['--line-2'], heat: [v['--brand-tint'], t.c.brand],
    // rótulos dentro das fatias: escuros quando a paleta é clara (temas escuros), brancos nas demais
    labelOnFill: t.palette.slice(0, 4).reduce((a, c) => a + luminance(c), 0) / 4 > 0.38 ? '#1a1a1a' : '#ffffff' }
}
