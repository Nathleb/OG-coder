// CMP-3: the pens a couche's lines are shared out between, in order, taken from the box. The
// setting keeps their output layers (« 1,4,2 »), as a couche keeps its pen (STY-2).
import { useState, type ReactNode } from 'react'
import type { BoxPen, Pen } from './api'
import { LAYER_COLORS } from './geometry'
import { somePens } from './penBox'
import { PenPicker, PenSwatch } from './penPicker'
import { Icon } from './ui'

const MAX_PENS = 8

export function PensField(props: {
  label: string
  help?: string
  value: string
  pens: Record<string, Pen>
  box: BoxPen[]
  onBox: (box: BoxPen[]) => void
  onInks: (pens: string[]) => number[] // the output layers of pens of the box
  onChange: (value: string) => void
  tools?: ReactNode
}) {
  const layers = layersOf(props.value)
  const [picking, setPicking] = useState<{ anchor: HTMLElement; at: number } | null>(null)
  const set = (next: number[]) => props.onChange([...new Set(next)].join(','))
  return (
    <div className="pens-field">
      <div className="pens-head">
        <span data-tip={props.help}>{props.label}</span>
        {props.tools}
      </div>
      {layers.map((layer, i) => {
        const pen = props.pens[layer]
        const name = pen?.name || `Calque ${layer}`
        return (
          <div key={layer} className="layer-pen-row">
            <button
              type="button"
              className="pen-button"
              onClick={(e) => setPicking({ anchor: e.currentTarget, at: i })}
              title="Changer de stylo"
            >
              <PenSwatch color={pen?.color || LAYER_COLORS[(layer - 1) % LAYER_COLORS.length]} width={pen?.width} />
              <span className="pen-name">{name}</span>
            </button>
            <button
              type="button"
              className="icon"
              disabled={i === 0}
              onClick={() => set([...layers.slice(0, i - 1), layer, layers[i - 1], ...layers.slice(i + 1)])}
              title="Passer avant"
              aria-label={`Passer ${name} avant`}
            >
              ↑
            </button>
            <button
              type="button"
              className="icon"
              disabled={layers.length < 2}
              onClick={() => set(layers.filter((l) => l !== layer))}
              title="Retirer ce stylo du dégradé"
              aria-label={`Retirer ${name}`}
            >
              <Icon name="close" size={13} />
            </button>
          </div>
        )
      })}
      <div className="row">
        {layers.length < Math.min(MAX_PENS, props.box.length) && (
          <button type="button" className="ghost" onClick={(e) => setPicking({ anchor: e.currentTarget, at: layers.length })}>
            <Icon name="plus" size={13} /> Stylo
          </button>
        )}
        <button
          type="button"
          className="ghost"
          onClick={() => set(props.onInks(somePens(props.box, Math.max(layers.length, 2))))}
          title="D’autres stylos de votre boîte, au hasard"
        >
          Au hasard
        </button>
      </div>
      {picking && (
        <PenPicker
          anchor={picking.anchor}
          box={props.box}
          current={props.pens[layers[picking.at]]?.box ?? null}
          onPick={(id) => {
            const [layer] = props.onInks([id])
            if (layer) set([...layers.slice(0, picking.at), layer, ...layers.slice(picking.at + 1).filter((l) => l !== layer)])
            setPicking(null)
          }}
          onBox={props.onBox}
          onClose={() => setPicking(null)}
        />
      )}
    </div>
  )
}

function layersOf(value: string): number[] {
  return [...new Set(value.split(',').map(Number))].filter((n) => Number.isInteger(n) && n >= 1)
}
