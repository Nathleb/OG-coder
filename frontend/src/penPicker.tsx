// STY-1, STY-2: choose the pen of a couche, or of an output layer, among the pens of the
// box, and edit the box in place: its pens are the user's real ones, shared by every project.
import { useState } from 'react'
import type { BoxPen } from './api'
import { Floating } from './floating'
import { penId } from './penBox'
import { fr, parseNumber } from './text'
import { Icon } from './ui'

/** A dot in the ink of a pen, thicker for a wider tip. */
export function PenSwatch(props: { color?: string | null; width?: number | null; own?: boolean }) {
  if (props.own) return <span className="pen-swatch own" aria-hidden="true" />
  const stroke = Math.min(Math.max((props.width ?? 0.5) * 6, 2), 9)
  return (
    <span className="pen-swatch" aria-hidden="true">
      <span style={{ background: props.color ?? 'currentColor', height: stroke }} />
    </span>
  )
}

export function PenPicker(props: {
  anchor: HTMLElement
  box: BoxPen[]
  current: string | null // the pen of the box in use, 'effect' for the effect's own pens
  effect?: boolean // the effect may give its own layers: offer to keep them
  onPick: (pen: string) => void // the id of a pen of the box, or 'effect'
  onBox: (box: BoxPen[]) => void
  onClose: () => void
}) {
  const [editing, setEditing] = useState(false)
  const { box } = props
  const set = (i: number, patch: Partial<BoxPen>) => props.onBox(box.map((p, k) => (k === i ? { ...p, ...patch } : p)))
  const add = () => {
    const name = `Stylo ${box.length + 1}`
    props.onBox([...box, { id: penId(name, box), name, color: '#1d1d1f', width: 0.5 }])
  }
  return (
    <Floating anchor={props.anchor} onClose={props.onClose} label="Stylos" width={290} className="pen-picker">
      {!editing ? (
        <>
          <div className="pen-picker-list" role="listbox" aria-label="Stylos de la boîte">
            {box.map((p) => (
              <button
                key={p.id}
                type="button"
                role="option"
                aria-selected={props.current === p.id}
                className={`menu-item pen-choice${props.current === p.id ? ' on' : ''}`}
                onClick={() => props.onPick(p.id)}
              >
                <PenSwatch color={p.color} width={p.width} />
                <span className="pen-name">{p.name}</span>
                <span className="muted small">{fr(p.width, 2)} mm</span>
              </button>
            ))}
            {props.effect && (
              <button
                type="button"
                role="option"
                aria-selected={props.current === 'effect'}
                className={`menu-item pen-choice${props.current === 'effect' ? ' on' : ''}`}
                onClick={() => props.onPick('effect')}
                title="Les calques que l’effet donne lui-même, chacun avec son stylo"
              >
                <PenSwatch own />
                <span className="pen-name">Stylos de l’effet</span>
              </button>
            )}
          </div>
          <button type="button" className="menu-item pen-manage" onClick={() => setEditing(true)}>
            <Icon name="pencil" /> Gérer ma boîte de stylos…
          </button>
        </>
      ) : (
        <div className="pen-box-edit" aria-label="Ma boîte de stylos">
          <p className="muted small">Vos vrais stylos, pour tous les projets : leur encre et la largeur de leur pointe.</p>
          {box.map((p, i) => (
            <div key={p.id} className="pen-edit-row">
              <input
                type="color"
                value={p.color}
                onChange={(e) => set(i, { color: e.target.value })}
                aria-label={`Encre de ${p.name}`}
              />
              <input
                className="pen-edit-name"
                value={p.name}
                maxLength={40}
                onChange={(e) => set(i, { name: e.target.value })}
                onBlur={(e) => !e.target.value.trim() && set(i, { name: `Stylo ${i + 1}` })}
                aria-label="Nom du stylo"
              />
              <input
                className="pen-edit-width"
                inputMode="decimal"
                defaultValue={fr(p.width, 2)}
                onBlur={(e) => {
                  const v = parseNumber(e.target.value)
                  if (v !== null && v > 0 && v <= 20) set(i, { width: v })
                  else e.target.value = fr(p.width, 2)
                }}
                aria-label={`Pointe de ${p.name}, mm`}
                title="Largeur de la pointe, mm"
              />
              <span className="unit">mm</span>
              <button
                type="button"
                className="icon"
                disabled={box.length <= 1}
                onClick={() => props.onBox(box.filter((_, k) => k !== i))}
                title="Retirer ce stylo de la boîte ; les projets qui l’utilisent le gardent"
                aria-label={`Retirer ${p.name}`}
              >
                <Icon name="close" />
              </button>
            </div>
          ))}
          <div className="pen-edit-actions">
            <button type="button" className="ghost" onClick={add}>
              <Icon name="plus" /> Ajouter un stylo
            </button>
            <button type="button" className="primary" onClick={() => setEditing(false)}>
              Terminé
            </button>
          </div>
        </div>
      )}
    </Floating>
  )
}
