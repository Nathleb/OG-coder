// STY-2, APE-3: the layers of the drawing, each with its visibility in the preview, its ink
// and the width of its pen tip. Shared by the ⋯ menu of the toolbar and the Sketch panel; a
// change redraws the preview and recomputes nothing.
import type { Pen } from './api'
import { LAYER_COLORS } from './geometry'
import { fr } from './text'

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
  defaultWidth: number // the preview's width, used by a pen without its own
  onPen: (id: number, pen: Pen) => void
  onVisible: (id: number, on: boolean) => void
}) {
  return (
    <div className="layer-pens">
      {props.layers.map((l, i) => {
        const pen = props.pens[l.id] ?? {}
        return (
          <div key={l.id} className="layer-pen-row">
            <label className="check layer-toggle" title={l.servo != null ? `Stylo baissé à S${l.servo}` : undefined}>
              <input
                type="checkbox"
                checked={props.visible[l.id] !== false}
                onChange={(e) => props.onVisible(l.id, e.target.checked)}
              />
              <span>{l.name}</span>
            </label>
            <input
              type="color"
              value={pen.color || l.color || LAYER_COLORS[i % LAYER_COLORS.length]}
              onChange={(e) => props.onPen(l.id, { ...pen, color: e.target.value })}
              aria-label={`Encre du calque ${l.name}`}
              title="Couleur de l'encre dans l'aperçu (STY-2)"
            />
            <span className="pen-width-field">
              <input
                type="number"
                className="pen-width"
                min={0}
                max={5}
                step={0.05}
                value={pen.width ?? ''}
                placeholder={fr(props.defaultWidth)}
                onChange={(e) =>
                  props.onPen(l.id, { ...pen, width: e.target.valueAsNumber > 0 ? e.target.valueAsNumber : null })
                }
                aria-label={`Pointe du calque ${l.name}, mm`}
                title="Largeur de la pointe, mm ; vide : la largeur de l'aperçu"
              />
              <span className="unit">mm</span>
            </span>
          </div>
        )
      })}
    </div>
  )
}
