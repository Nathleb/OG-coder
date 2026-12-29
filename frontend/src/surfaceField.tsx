// The surface of the 3-D surface effect, chosen on pictures.
import { useState, type ReactNode } from 'react'
import type { ParamSpec } from './api'
import { CardPicker, Thumb } from './picker'
import { thumbSrcSet, thumbUrl } from './thumbs'

const picture = (value: number) => ({
  src: thumbUrl('surfaces', String(value)),
  srcSet: thumbSrcSet('surfaces', String(value)),
})

export function SurfaceField(props: {
  spec: ParamSpec
  value: number
  onChange: (value: number) => void
  tools?: ReactNode
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  const names = props.spec.choices ?? []
  const min = props.spec.min ?? 1
  return (
    <div className="setting">
      <div className="field">
        <span>{props.spec.label}</span>
        {props.tools}
      </div>
      <button
        type="button"
        className="technique-change effect-change"
        onClick={(e) => setAnchor(e.currentTarget)}
        title="Choisir la surface sur des images"
      >
        <Thumb thumb={picture(props.value)} className="mini" />
        <span className="technique-name">{names[props.value - min]}</span>
        <span className="chevron" aria-hidden="true" />
      </button>
      {anchor && (
        <CardPicker
          anchor={anchor}
          title="Choisir la surface"
          tabs={[
            {
              id: 'surfaces',
              label: 'Surfaces',
              items: names.map((name, i) => ({
                id: String(i + min),
                name,
                line: '',
                title: name,
                group: '',
                thumb: picture(i + min),
              })),
            },
          ]}
          value={String(props.value)}
          onPick={(id) => props.onChange(Number(id))}
          onClose={() => setAnchor(null)}
        />
      )}
    </div>
  )
}
