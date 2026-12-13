// Presets: named settings applied to any image. The Tracés step starts from one with a
// select; its ⋯ menu saves the current settings as a preset or deletes a personal one.
import { useState } from 'react'
import type { Preset } from './api'
import { MoreMenu } from './floating'

function PresetSelect(props: { presets: Preset[]; chosen: string; onApply: (preset: Preset) => void }) {
  return (
    <select
      className="preset-select"
      value={props.presets.some((p) => p.name === props.chosen) ? props.chosen : ''}
      onChange={(e) => {
        const chosen = props.presets.find((p) => p.name === e.target.value)
        if (chosen) props.onApply(chosen) // applied at once; Ctrl+Z goes back
      }}
      aria-label="Partir d'un préréglage"
      title="Un préréglage remplace les réglages d'image et de calques. Le nettoyage déjà réglé et la mise en page restent ; un nettoyage jamais touché prend celui du préréglage. Ctrl+Z revient en arrière."
    >
      <option value="">Partir d'un préréglage…</option>
      {props.presets.map((p) => (
        <option key={p.name} value={p.name}>
          {p.name}
          {p.builtin ? '' : ' (perso)'}
        </option>
      ))}
    </select>
  )
}

/** The head of the Tracés step: its title and ⋯ menu, the form that names a new preset,
 * and the select of the presets. */
export function TracesHead(props: {
  title: string
  presets: Preset[]
  chosen: string
  onApply: (preset: Preset) => void
  onSave: (name: string) => void
  onDelete: (name: string) => void
}) {
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState('')
  const own = props.presets.find((p) => p.name === props.chosen && !p.builtin)
  const save = () => {
    if (!name.trim()) return
    props.onSave(name.trim())
    setName('')
    setNaming(false)
  }
  return (
    <>
      <div className="step-head">
        <h1 className="step-title">{props.title}</h1>
        <MoreMenu
        title="Préréglages"
        actions={[
          { label: 'Enregistrer comme préréglage…', onClick: () => setNaming(true) },
          ...(own ? [{ label: `Supprimer le préréglage « ${own.name} »`, danger: true, onClick: () => props.onDelete(own.name) }] : []),
        ]}
        />
      </div>
      {naming && (
        <form
          className="preset-form"
          onSubmit={(e) => {
            e.preventDefault()
            save()
          }}
        >
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === 'Escape' && setNaming(false)}
            placeholder="Nom du préréglage"
            aria-label="Nom du préréglage"
          />
          <button type="submit" className="primary" disabled={!name.trim()}>
            Enregistrer
          </button>
          <button type="button" onClick={() => setNaming(false)}>
            Annuler
          </button>
        </form>
      )}
      <PresetSelect presets={props.presets} chosen={props.chosen} onApply={props.onApply} />
    </>
  )
}
