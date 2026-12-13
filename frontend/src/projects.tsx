// Presets (PRJ-2): named settings applied to any image.
import { useState } from 'react'
import type { Preset } from './api'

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
