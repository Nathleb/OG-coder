// The top bar, one row: logo (back to the home screen), document name with its save state,
// steps of the workflow, undo and redo, machine, help and theme.
import { useState } from 'react'
import type { StepDef, StepId } from './steps'
import { PAPERS, type Paper } from './useTheme'
import { Icon, Popover } from './ui'

export type SaveState = { kind: 'idle' } | { kind: 'saving' } | { kind: 'saved' } | { kind: 'error'; message: string }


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
  paper: Paper
  onPaper: (p: Paper) => void
}) {
  const paper = PAPERS.find((p) => p.id === props.paper) ?? PAPERS[0]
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
        <Popover
          title={`Papier de l'interface : ${paper.label}`}
          buttonClassName="icon paper-button"
          align="right"
          className="paper-pop"
          button={<span className="paper-swatch" style={{ background: paper.swatch }} aria-hidden="true" />}
        >
          {(close) => (
            <>
              <h3>Papier</h3>
              <div className="paper-choices" role="radiogroup" aria-label="Papier de l'interface">
                {PAPERS.map((p) => (
                  <button
                    key={p.id}
                    role="radio"
                    aria-checked={p.id === paper.id}
                    className={`paper-choice${p.id === paper.id ? ' on' : ''}`}
                    onClick={() => {
                      props.onPaper(p.id)
                      close()
                    }}
                  >
                    <span className="paper-swatch" style={{ background: p.swatch }} aria-hidden="true" />
                    {p.label}
                  </button>
                ))}
              </div>
            </>
          )}
        </Popover>
      </span>
      <div className={`busy-bar${props.busy ? ' on' : ''}`} aria-hidden="true" />
    </header>
  )
}
