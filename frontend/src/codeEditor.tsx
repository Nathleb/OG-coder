// Code editor of the generative workshop: the open sketch's file, edited in the app. A pause
// in typing saves the file and the drawing recomputes (GNR-2), as with an outside editor;
// an error points at its line. The cheat sheet inserts the sketch API at the cursor.
import { autocompletion, snippetCompletion, type CompletionContext } from '@codemirror/autocomplete'
import { indentWithTab } from '@codemirror/commands'
import { python } from '@codemirror/lang-python'
import { HighlightStyle, indentUnit, syntaxHighlighting } from '@codemirror/language'
import { lintGutter, setDiagnostics } from '@codemirror/lint'
import { EditorState } from '@codemirror/state'
import { EditorView, keymap } from '@codemirror/view'
import { tags as t } from '@lezer/highlight'
import { basicSetup } from 'codemirror'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { sketches, type GeneratorSpec, type ParamSpec, type SketchInfo } from './api'

type Status = 'loading' | 'saved' | 'dirty' | 'saving' | 'failed'
const AUTO_KEY = 'og-code-auto'
const AUTO_DELAY = 700 // ms of pause in typing before the file is saved

const theme = EditorView.theme({
  '&': { height: '100%', fontSize: '12.5px', backgroundColor: 'var(--panel)', color: 'var(--text)' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    fontFamily: "'Cascadia Code', 'JetBrains Mono', Consolas, ui-monospace, monospace",
    lineHeight: '1.6',
  },
  '.cm-content': { caretColor: 'var(--accent)', padding: '10px 0' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--accent)', borderLeftWidth: '2px' },
  '.cm-gutters': {
    backgroundColor: 'var(--raised)',
    color: 'var(--faint)',
    border: 'none',
    borderRight: '1px solid var(--border)',
  },
  '.cm-activeLine': { backgroundColor: 'var(--accent-soft)' },
  '.cm-activeLineGutter': { backgroundColor: 'transparent', color: 'var(--text)' },
  '&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection':
    { backgroundColor: 'var(--accent-ring)' },
  '.cm-matchingBracket': { backgroundColor: 'var(--accent-soft)', outline: '1px solid var(--accent-ring)' },
  '.cm-searchMatch': { backgroundColor: 'rgba(217, 119, 6, 0.25)' },
  '.cm-foldPlaceholder': { backgroundColor: 'var(--sunken)', border: 'none', color: 'var(--muted)' },
  '.cm-tooltip': {
    backgroundColor: 'var(--panel)',
    border: '1px solid var(--border)',
    borderRadius: 'var(--radius-sm)',
    boxShadow: 'var(--shadow-lg)',
    overflow: 'hidden',
  },
  '.cm-tooltip-autocomplete > ul > li[aria-selected]': { backgroundColor: 'var(--accent)', color: 'var(--accent-text)' },
  '.cm-completionDetail': { color: 'var(--muted)', fontStyle: 'normal', marginLeft: '8px' },
  '.cm-diagnostic-error': { borderLeftColor: 'var(--alert)' },
  '.cm-lintRange-error': { backgroundImage: 'none', textDecoration: 'underline wavy var(--alert)' },
  '.cm-panels': { backgroundColor: 'var(--raised)', color: 'var(--text)' },
  '.cm-panels.cm-panels-bottom': { borderTop: '1px solid var(--border)' },
  '.cm-textfield': { backgroundColor: 'var(--panel)', border: '1px solid var(--border)', borderRadius: '4px' },
})

const highlight = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.definitionKeyword, t.moduleKeyword], color: 'var(--code-keyword)' },
  { tag: [t.string, t.special(t.string)], color: 'var(--code-string)' },
  { tag: [t.number, t.bool, t.null], color: 'var(--code-number)' },
  { tag: [t.comment, t.lineComment, t.docString], color: 'var(--code-comment)', fontStyle: 'italic' },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: 'var(--code-function)' },
  { tag: t.definition(t.variableName), color: 'var(--code-def)' },
  { tag: [t.operator, t.punctuation, t.bracket], color: 'var(--code-punct)' },
  { tag: t.propertyName, color: 'var(--code-property)' },
  { tag: t.self, color: 'var(--code-keyword)' },
])

function pyValue(p: ParamSpec): string {
  if (p.type === 'bool') return p.default ? 'True' : 'False'
  return String(p.default)
}

/** The call that draws a shader with a technique, its settings at their defaults. */
function renderCall(g: GeneratorSpec): string {
  const settings = g.params.map((p) => `${p.name}=${pyValue(p)}`).join(', ')
  return `sheet.render(shade, "${g.id}", step=0.5${settings ? `, ${settings}` : ''})`
}

interface Snippet {
  label: string
  code: string
  detail: string
}

const API: Snippet[] = [
  { label: 'sheet.line', code: 'sheet.line([(x0, y0), (x1, y1)])', detail: 'un tracé : liste de (x, y) en mm, ou tableau complexe' },
  { label: 'sheet.polygon', code: 'sheet.polygon(points)', detail: 'un tracé fermé' },
  { label: 'sheet.circle', code: 'sheet.circle(cx, cy, r)', detail: 'un cercle, centre et rayon en mm' },
  { label: 'sheet.rect', code: 'sheet.rect(x, y, w, h)', detail: 'un rectangle' },
  { label: 'sheet.layer', code: 'sheet.layer(2)', detail: 'les tracés suivants vont au calque 2 (un stylo)' },
  {
    label: 'sheet.layer servo',
    code: 'sheet.layer(2, name="Appuyé", servo=300, feed=1200)',
    detail: 'calque 2 nommé, stylo baissé par M3 S300 (appui du servo), tracé à 1200 mm/min',
  },
  { label: 'sheet.gray', code: 'sheet.gray(x, y)', detail: "gris de l'image jointe : 0 noir, 1 blanc" },
  {
    label: 'sheet.render',
    code: 'sheet.render(shade, "levels", step=0.5, levels=12)',
    detail: 'shader : shade(x, y) donne un gris, une technique le trace',
  },
  {
    label: 'sheet.text',
    code: 'sheet.text("Bonjour", 20, 30, size=12, font="futural", align="left", angle=0)',
    detail: "texte d'un seul trait (polices Hershey ou EMS, accents compris), y au milieu des lettres",
  },
  {
    label: 'sheet.effect',
    code: 'sheet.effect("packing", rng, r_max=20, fill=2)',
    detail: "un effet des couches : packing, reaction, growth, glyphs, text_path, veins…",
  },
  {
    label: 'sheet.set_region',
    code: 'sheet.set_region(lambda z: abs(z - complex(150, 105)) < 60)',
    detail: 'la surface du dessin, pour les masques des couches au-dessus',
  },
  { label: 'sheet.width', code: 'sheet.width', detail: 'largeur de la feuille, mm' },
  { label: 'sheet.height', code: 'sheet.height', detail: 'hauteur de la feuille, mm' },
  { label: 'noise', code: 'noise(x / 50, y / 50, seed)', detail: 'bruit lisse, environ -1 à 1' },
  { label: 'fbm', code: 'fbm(x / 80, y / 80, octaves=4, seed=seed)', detail: 'bruit fractal : nuages, marbre' },
  { label: 'param', code: 'param("name", "Libellé", 10.0, 0, 100, 0.5, "mm", "Aide")', detail: 'un réglage dans PARAMS' },
  { label: 'rng.uniform', code: 'rng.uniform(0, 1)', detail: 'hasard, suit la graine' },
  {
    label: 'def shade',
    code: 'def shade(x, y):\n    return 0.5 + 0.5 * np.sin(np.hypot(x - 150, y - 105) / 5)\n',
    detail: 'un shader : gris de chaque point',
  },
]

/** Completion of the sketch API and of the techniques sheet.render accepts. */
function completions(generators: GeneratorSpec[]) {
  const options = [
    ...API.map((s) => snippetCompletion(s.code.replace(/\b(x0|y0|x1|y1|cx|cy|r|x|y|w|h|points)\b/g, '#{$1}'), {
      label: s.label,
      detail: s.detail,
      type: 'function',
    })),
    ...generators.map((g) =>
      snippetCompletion(renderCall(g), { label: `render ${g.id}`, detail: g.name, type: 'class' }),
    ),
  ]
  return (ctx: CompletionContext) => {
    const word = ctx.matchBefore(/[\w.]+/)
    if (!word || (word.from === word.to && !ctx.explicit)) return null
    return { from: word.from, options, validFor: /^[\w.]*$/ }
  }
}

/** "ligne 12 : NameError: ..." in a sketch error: the line and the message. */
function errorLine(error: string | null): { line: number; message: string } | null {
  const m = error ? /ligne (\d+) : ([\s\S]+)/.exec(error) : null
  return m ? { line: Number(m[1]), message: m[2] } : null
}

export function CodeEditor(props: {
  docId: string
  fileName: string
  version: string | undefined // of the file, from the sketch info
  error: string | null // the sketch's load or run error
  busy: boolean // the drawing is computing
  generators: GeneratorSpec[]
  onSaved: (info: SketchInfo) => void
  onClose: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const view = useRef<EditorView | null>(null)
  const saved = useRef<string | null>(null) // version of the file the editor holds
  const dirty = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  const [status, setStatus] = useState<Status>('loading')
  const [auto, setAuto] = useState(() => localStorage.getItem(AUTO_KEY) !== '0')
  const [sheetOpen, setSheetOpen] = useState(false)
  const { docId, onSaved } = props

  const save = useCallback(async () => {
    const v = view.current
    if (!v) return
    window.clearTimeout(timer.current)
    const code = v.state.doc.toString()
    setStatus('saving')
    try {
      const info = await sketches.saveCode(docId, code)
      saved.current = info.version
      dirty.current = v.state.doc.toString() !== code
      setStatus(dirty.current ? 'dirty' : 'saved')
      onSaved(info)
    } catch {
      setStatus('failed')
    }
  }, [docId, onSaved])

  // the listeners of the editor, made once, call the latest save and auto setting
  const latest = useRef({ save, auto })
  useEffect(() => {
    latest.current = { save, auto }
  })

  const complete = useMemo(() => completions(props.generators), [props.generators])

  useEffect(() => {
    let alive = true // the parent keys the editor by document: a new sketch starts afresh
    void sketches.code(docId).then(({ code, version }) => {
      if (!alive || !host.current) return
      saved.current = version
      dirty.current = false
      view.current = new EditorView({
        parent: host.current,
        state: EditorState.create({
          doc: code,
          extensions: [
            basicSetup,
            python(),
            indentUnit.of('    '),
            keymap.of([
              { key: 'Mod-s', run: () => (void latest.current.save(), true), preventDefault: true },
              { key: 'Mod-Enter', run: () => (void latest.current.save(), true), preventDefault: true },
              indentWithTab,
            ]),
            autocompletion({ override: [complete] }),
            lintGutter(),
            theme,
            syntaxHighlighting(highlight),
            EditorView.updateListener.of((u) => {
              if (!u.docChanged) return
              dirty.current = true
              setStatus('dirty')
              window.clearTimeout(timer.current)
              if (latest.current.auto) timer.current = window.setTimeout(() => void latest.current.save(), AUTO_DELAY)
            }),
          ],
        }),
      })
      setStatus('saved')
    })
    return () => {
      alive = false
      window.clearTimeout(timer.current)
      view.current?.destroy()
      view.current = null
    }
  }, [docId, complete])

  // GNR-2: the file saved by an outside editor replaces the text, unless edits are pending
  useEffect(() => {
    const v = view.current
    if (!v || !props.version || props.version === saved.current || dirty.current) return
    void sketches.code(docId).then(({ code, version }) => {
      if (dirty.current || !view.current) return
      saved.current = version
      const cur = view.current
      cur.dispatch({
        changes: { from: 0, to: cur.state.doc.length, insert: code },
        selection: { anchor: Math.min(cur.state.selection.main.head, code.length) },
      })
      dirty.current = false
      setStatus('saved')
    })
  }, [props.version, docId])

  // the error, underlined on its line; again once the editor is open (status)
  const where = errorLine(props.error)
  useEffect(() => {
    const v = view.current
    if (!v) return
    const at = errorLine(props.error)
    const line = at && at.line >= 1 && at.line <= v.state.doc.lines ? v.state.doc.line(at.line) : null
    v.dispatch(
      setDiagnostics(v.state, line && at ? [{ from: line.from, to: line.to, severity: 'error', message: at.message }] : []),
    )
  }, [props.error, status])

  const insert = (code: string) => {
    const v = view.current
    if (!v) return
    v.dispatch(v.state.replaceSelection(code))
    v.focus()
  }

  const toggleAuto = () => {
    localStorage.setItem(AUTO_KEY, auto ? '0' : '1')
    setAuto(!auto)
  }

  const label =
    props.error && status !== 'dirty'
      ? where
        ? `Erreur ligne ${where.line}`
        : 'Erreur'
      : status === 'loading'
        ? 'Ouverture…'
        : status === 'saving'
          ? 'Enregistrement…'
          : status === 'dirty'
            ? auto
              ? 'Modifié…'
              : 'Modifié, non exécuté'
            : status === 'failed'
              ? 'Enregistrement impossible'
              : props.busy
                ? 'Calcul…'
                : 'À jour'
  const tone = props.error && status !== 'dirty' ? 'alert' : status === 'failed' ? 'alert' : status === 'saved' && !props.busy ? 'ok' : 'muted'

  return (
    <div className="code-panel">
      <div className="code-head">
        <span className="code-file" title={props.fileName}>
          <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
            <path d="M6 4 2 8l4 4M10 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          {props.fileName}
        </span>
        <span className={`code-status ${tone}`} role="status">
          <span className="code-dot" />
          {label}
        </span>
        <span className="spacer" />
        <label className="code-auto" title="Exécute à chaque pause dans la frappe">
          <input type="checkbox" role="switch" checked={auto} onChange={toggleAuto} />
          Auto
        </label>
        <button className="primary small" onClick={() => void save()} title="Enregistre et exécute (Ctrl+Entrée ou Ctrl+S)">
          Exécuter
        </button>
        <button
          className={`icon${sheetOpen ? ' on' : ''}`}
          onClick={() => setSheetOpen((o) => !o)}
          title="Aide-mémoire : l'API des sketches et les techniques"
          aria-pressed={sheetOpen}
        >
          ?
        </button>
        <button className="icon" onClick={props.onClose} title="Fermer l'éditeur (E)">
          ✕
        </button>
      </div>
      {props.error && status !== 'dirty' && (
        <div className="code-error" role="alert">
          {where && (
            <button
              className="link"
              onClick={() => {
                const v = view.current
                if (!v || where.line > v.state.doc.lines) return
                const line = v.state.doc.line(where.line)
                v.dispatch({ selection: { anchor: line.from }, scrollIntoView: true })
                v.focus()
              }}
            >
              ligne {where.line}
            </button>
          )}
          <span>{where ? where.message : props.error}</span>
        </div>
      )}
      <div className="code-body">
        <div className="code-host" ref={host} />
        {sheetOpen && (
          <aside className="code-sheet">
            <h3>Dessiner</h3>
            {API.map((s) => (
              <button key={s.label} className="snippet" onClick={() => insert(s.code)} title={`Insérer : ${s.code}`}>
                <code>{s.label}</code>
                <span>{s.detail}</span>
              </button>
            ))}
            <h3>Techniques pour sheet.render</h3>
            <p className="muted small">Réglages en pixels de la grille : un pixel vaut step mm.</p>
            {props.generators.map((g) => (
              <button key={g.id} className="snippet" onClick={() => insert(renderCall(g))} title={`Insérer : ${renderCall(g)}`}>
                <code>"{g.id}"</code>
                <span>{g.name}</span>
              </button>
            ))}
            <p className="muted small">
              <kbd>Ctrl</kbd> <kbd>Entrée</kbd> exécute · <kbd>Ctrl</kbd> <kbd>Espace</kbd> complète · <kbd>Ctrl</kbd>{' '}
              <kbd>F</kbd> cherche
            </p>
          </aside>
        )}
      </div>
    </div>
  )
}
