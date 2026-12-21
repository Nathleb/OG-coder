// Presets (PRJ-2): the user's own named settings, applied to any sheet. The ⋯ menu of the
// Couches step starts from one (a card picker, like the techniques'), saves the current
// settings as a preset or deletes one.
import { useRef, useState, type ReactNode } from 'react'
import type { GeneratorSpec, Preset } from './api'
import { MoreMenu } from './floating'
import { CardPicker, type PickItem } from './picker'
import { techniqueThumb } from './techniqueCards'

/** A card per preset: what its couches draw, the thumbnail of its first technique. */
function presetItems(presets: Preset[], generators: GeneratorSpec[]): PickItem[] {
  const nameOf = (id: string) => generators.find((g) => g.id === id)?.name ?? id
  return presets.map((p) => {
    const traces = p.composition.flatMap((c) => (c.trace ? [c.trace] : []))
    const techniques = [...new Set(traces.flatMap((t) => t.generators.map((g) => nameOf(g.id))))]
    const layers = p.composition.length > 1 ? `${p.composition.length} couches : ` : ''
    const first = traces[0]?.generators[0]?.id
    return {
      id: p.name,
      name: p.name,
      line: layers + techniques.join(', '),
      title:
        'Remplace les réglages d\'image et les couches. Le nettoyage déjà réglé et la mise en page ' +
        'restent ; un nettoyage jamais touché prend celui du préréglage. Ctrl+Z revient en arrière.',
      group: 'Mes préréglages',
      thumb: first ? techniqueThumb(first) : null,
    }
  })
}

/** The head of the Couches step: its title and ⋯ menu, which starts from a preset (a card
 * picker), saves the current settings as one or deletes a personal one. */
export function CouchesHead(props: {
  title: string
  file?: string // of a sketch
  extra?: ReactNode // beside the title
  presets: Preset[]
  generators: GeneratorSpec[]
  chosen: string
  onApply: (preset: Preset) => void
  onSave: (name: string) => void
  onDelete: (name: string) => void
}) {
  const [naming, setNaming] = useState(false)
  const head = useRef<HTMLDivElement>(null)
  const [picking, setPicking] = useState<HTMLElement | null>(null)
  const [name, setName] = useState('')
  const own = props.presets.find((p) => p.name === props.chosen)
  const save = () => {
    if (!name.trim()) return
    props.onSave(name.trim())
    setName('')
    setNaming(false)
  }
  return (
    <>
      <div className="step-head" ref={head}>
        <h1 className="step-title" title={props.file}>
          {props.title}
        </h1>
        {props.extra}
        <MoreMenu
        title="Préréglages"
        actions={[
          ...(props.presets.length > 0
            ? [{ label: 'Partir d\'un de mes préréglages…', onClick: () => setPicking(head.current) }]
            : []),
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
      {picking && (
        <CardPicker
          anchor={picking}
          title="Partir d'un de mes préréglages"
          tabs={[{ id: 'presets', label: 'Préréglages', items: presetItems(props.presets, props.generators) }]}
          value={props.chosen}
          onPick={(name) => {
            const chosen = props.presets.find((p) => p.name === name)
            if (chosen) props.onApply(chosen) // applied at once; Ctrl+Z goes back
            setPicking(null)
          }}
          onClose={() => setPicking(null)}
        />
      )}
    </>
  )
}
