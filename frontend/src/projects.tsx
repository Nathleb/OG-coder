// Projects (PRJ-1, PRJ-5) and presets (PRJ-2).
import { useState } from 'react'
import { api, type Preset, type ProjectInfo } from './api'

function when(iso: string): string {
  return new Date(iso).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
}

export function ProjectPanel(props: {
  name: string
  onName: (name: string) => void
  onSave: () => void
  canSave: boolean
  message: string | null
  projects: ProjectInfo[]
  onOpen: (slug: string) => void
}) {
  return (
    <>
      <label className="field">
        <span>Nom</span>
        <input value={props.name} onChange={(e) => props.onName(e.target.value)} placeholder="nom du projet" />
      </label>
      <div className="row">
        <button className="primary" disabled={!props.canSave || !props.name.trim()} onClick={props.onSave}>
          Enregistrer le projet
        </button>
        {props.projects.length > 0 && (
          <select value="" onChange={(e) => e.target.value && props.onOpen(e.target.value)}>
            <option value="">Ouvrir un projet…</option>
            {props.projects.map((p) => (
              <option key={p.slug} value={p.slug}>
                {p.name}
              </option>
            ))}
          </select>
        )}
      </div>
      {props.message && <p className="small ok-text">{props.message}</p>}
      <p className="help">
        Un projet est un dossier lisible dans Documents\OG-coder : les réglages en JSON, une copie du fichier
        importé et un aperçu. Le réenregistrer sous le même nom le met à jour.
      </p>
    </>
  )
}

/** Saved projects, most recent first, as a compact list for the entry step (PRJ-5). */
export function ProjectList({ projects, onOpen }: { projects: ProjectInfo[]; onOpen: (slug: string) => void }) {
  if (!projects.length) return <p className="muted small">Aucun projet enregistré pour l'instant.</p>
  return (
    <ul className="project-list">
      {projects.map((p) => (
        <li key={p.slug}>
          <button className="link" onClick={() => onOpen(p.slug)}>
            {p.name}
          </button>{' '}
          <small className="muted">
            {p.input} · {when(p.updated)}
          </small>
        </li>
      ))}
    </ul>
  )
}

export function RecentProjects({ projects, onOpen }: { projects: ProjectInfo[]; onOpen: (slug: string) => void }) {
  if (!projects.length) return null
  return (
    <div className="recent">
      <h2>Projets récents</h2>
      <div className="recent-grid">
        {projects.slice(0, 12).map((p) => (
          <button key={p.slug} className="recent-card" onClick={() => onOpen(p.slug)}>
            {p.thumbnail ? <img src={api.thumbnailUrl(p)} alt="" /> : <div className="no-thumb" />}
            <strong>{p.name}</strong>
            <small className="muted">
              {p.input} · {when(p.updated)}
            </small>
          </button>
        ))}
      </div>
    </div>
  )
}

export function PresetPanel(props: {
  presets: Preset[]
  onApply: (preset: Preset) => void
  onSave: (name: string) => void
  onDelete: (name: string) => void
}) {
  const [selected, setSelected] = useState('')
  const [name, setName] = useState('')
  const preset = props.presets.find((p) => p.name === selected)
  return (
    <>
      <div className="row">
        <select
          value={selected}
          onChange={(e) => {
            setSelected(e.target.value)
            const chosen = props.presets.find((p) => p.name === e.target.value)
            if (chosen) props.onApply(chosen) // applied at once; Ctrl+Z goes back
          }}
          aria-label="Préréglage"
        >
          <option value="">Choisir un préréglage…</option>
          {props.presets.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name}
              {p.builtin ? '' : ' (perso)'}
            </option>
          ))}
        </select>
        <button disabled={!preset} onClick={() => preset && props.onApply(preset)} title="Appliquer de nouveau">
          ↻
        </button>
        {preset && !preset.builtin && (
          <button className="danger" onClick={() => props.onDelete(preset.name)}>
            Supprimer
          </button>
        )}
      </div>
      <div className="row">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="nom du préréglage" />
        <button
          disabled={!name.trim()}
          onClick={() => {
            props.onSave(name.trim())
            setSelected(name.trim())
            setName('')
          }}
        >
          Enregistrer
        </button>
      </div>
      <p className="help">
        Un préréglage garde les réglages d'image, de vectorisation, de nettoyage et de placement, sans le fichier. Il
        s'applique dès qu'on le choisit, à n'importe quelle image. Annuler (Ctrl+Z) revient aux réglages d'avant.
      </p>
    </>
  )
}
