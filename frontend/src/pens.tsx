// STY-2, APE-3: the pens of the drawing, one per output layer: what each is drawn with, and
// whether the preview shows it. A click on a pen takes another from the box for every couche
// on it. Shared by the ⋯ menu of the toolbar and the Couches panel; a change redraws the
// preview and recomputes nothing.
import { useState } from 'react'
import type { BoxPen, Pen } from './api'
import { LAYER_COLORS } from './geometry'
import { PenPicker, PenSwatch } from './penPicker'

export interface PenLayer {
  id: number
  name: string
  color?: string | null
  servo?: number | null
}

export function LayerPens(props: {
  layers: PenLayer[]
  pens: Record<number, Pen>
  visible: Record<number, boolean>
  box: BoxPen[]
  onPen: (layer: number, pen: string) => void // a pen of the box for the layer
  onBox: (box: BoxPen[]) => void
  onVisible: (id: number, on: boolean) => void
}) {
  const [picking, setPicking] = useState<{ anchor: HTMLElement; layer: number } | null>(null)
  return (
    <div className="layer-pens">
      {props.layers.map((l, i) => {
        const pen = props.pens[l.id] ?? {}
        const name = pen.name || l.name
        return (
          <div key={l.id} className="layer-pen-row">
            <input
              type="checkbox"
              checked={props.visible[l.id] !== false}
              onChange={(e) => props.onVisible(l.id, e.target.checked)}
              aria-label={`Montrer ${name} dans l’aperçu`}
              title="Montrer ce stylo dans l’aperçu ; l’export le trace toujours"
            />
            <button
              type="button"
              className="pen-button"
              onClick={(e) => setPicking({ anchor: e.currentTarget, layer: l.id })}
              title={l.servo != null ? `Stylo baissé à S${l.servo}. Cliquer pour changer de stylo` : 'Changer de stylo'}
            >
              <PenSwatch color={pen.color || l.color || LAYER_COLORS[i % LAYER_COLORS.length]} width={pen.width} />
              <span className="pen-name">{name}</span>
              {!pen.box && <span className="muted small">choisir un stylo</span>}
            </button>
          </div>
        )
      })}
      {picking && (
        <PenPicker
          anchor={picking.anchor}
          box={props.box}
          current={props.pens[picking.layer]?.box ?? null}
          onPick={(pen) => {
            props.onPen(picking.layer, pen)
            setPicking(null)
          }}
          onBox={props.onBox}
          onClose={() => setPicking(null)}
        />
      )}
    </div>
  )
}
