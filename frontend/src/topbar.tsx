// The top bar, one row: logo (back to the home screen), document name with its save state,
// steps of the workflow, undo and redo, machine, help and theme.
import { useState } from 'react'
import type { StepDef, StepId } from './steps'
import type { ThemeChoice } from './useTheme'
import { Icon } from './ui'

export type SaveState = { kind: 'idle' } | { kind: 'saving' } | { kind: 'saved' } | { kind: 'error'; message: string }

const THEMES: { id: ThemeChoice; label: string; icon: 'auto' | 'sun' | 'moon' }[] = [
  { id: 'auto', label: 'Thème : automatique, comme le système', icon: 'auto' },
  { id: 'light', label: 'Thème : clair', icon: 'sun' },
  { id: 'dark', label: 'Thème : sombre', icon: 'moon' },
]

/** The project name, renamed in place: a click edits it, Entrée or leaving the field keeps it. */
function DocName(props: { name: string; canRename: boolean; onRename: (name: string) => void; save: SaveState }) {
  const [draft, setDraft] = useState<string | null>(null)
  const commit = () => {
    const name = draft?.trim()
    setDraft(null)
    if (name && name !== props.name) props.onRename(name)
  }
  const { save } = props
  return (
    <div className="doc-name">
      {draft !== null ? (
        <input
          className="doc-input"
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commit()
            if (e.key === 'Escape') setDraft(null)
          }}
          aria-label="Nom du projet"
        />
      ) : (
        <button
          className="doc-title"
          disabled={!props.canRename}
          onClick={() => setDraft(props.name)}
          title="Renommer le projet"
        >
          {props.name}
        </button>
      )}
      <span
        className={`save-state ${save.kind}`}
        title={
          save.kind === 'error'
            ? save.message
            : 'Le projet s’enregistre tout seul après chaque réglage (Ctrl+S pour forcer)'
        }
      >
        {save.kind === 'saving' && 'Enregistrement…'}
        {save.kind === 'saved' && 'Enregistré'}
        {save.kind === 'error' && 'Non enregistré'}
      </span>
    </div>
  )
}

export function TopBar(props: {
  busy: boolean
  onHome: () => void
  doc: { name: string; canRename: boolean; onRename: (name: string) => void; save: SaveState } | null
  steps: StepDef[]
  current: StepId | null
  onStep: (id: StepId) => void
  canUndo: boolean
  canRedo: boolean
  onUndo: () => void
  onRedo: () => void
  machineName: string
  onMachine: () => void
  onHelp: () => void
  theme: ThemeChoice
  onTheme: (t: ThemeChoice) => void
}) {
  const theme = THEMES.find((t) => t.id === props.theme) ?? THEMES[0]
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length]
  return (
    <header className="topbar">
      <button className="brand" onClick={props.onHome} title="Accueil">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M4 19c3-9 6-13 9-10s2 7 7-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="20" cy="5" r="2.2" fill="currentColor" />
        </svg>
        <span>OG-coder</span>
      </button>
      {props.doc && <DocName {...props.doc} />}
      <nav className="stepper" aria-label="Étapes">
        {props.steps.map((s, i) => (
          <span key={s.id} className="step">
            {i > 0 && <span className="link-line" aria-hidden="true" />}
            <button
              className={s.id === props.current ? 'current' : ''}
              onClick={() => props.onStep(s.id)}
              title={`${s.label} (touche ${i + 1})`}
              aria-current={s.id === props.current ? 'step' : undefined}
            >
              <span className="step-number">{i + 1}</span>
              <span className="step-label">{s.label}</span>
              <span className="step-short">{s.short}</span>
            </button>
          </span>
        ))}
      </nav>
      <span className="topbar-end">
        {props.doc && (
          <span className="undo">
            <button
              className="icon"
              disabled={!props.canUndo}
              onClick={props.onUndo}
              title="Annuler le dernier réglage (Ctrl+Z)"
              aria-label="Annuler"
            >
              <Icon name="undo" />
            </button>
            <button
              className="icon"
              disabled={!props.canRedo}
              onClick={props.onRedo}
              title="Rétablir (Ctrl+Y)"
              aria-label="Rétablir"
            >
              <Icon name="redo" />
            </button>
          </span>
        )}
        <button className="machine" onClick={props.onMachine} title={`Machine : ${props.machineName}`}>
          Machine <Icon name="chevronDown" size={12} />
        </button>
        <button className="icon" onClick={props.onHelp} title="Raccourcis et aide (touche ?)" aria-label="Aide">
          ?
        </button>
        <button
          className="icon"
          onClick={() => props.onTheme(next.id)}
          title={`${theme.label}. Cliquer : ${next.label.replace('Thème : ', '')}`}
          aria-label={theme.label}
        >
          <Icon name={theme.icon} />
        </button>
      </span>
      <div className={`busy-bar${props.busy ? ' on' : ''}`} aria-hidden="true" />
    </header>
  )
}
