// The picker of the technique of a layer: the technique cards, and a button that shows
// every technique on the current image in the variants grid.
import type { GeneratorSpec } from './api'
import { CardPicker } from './picker'
import { techniqueItems } from './techniqueCards'

export function TechniquePicker(props: {
  anchor: HTMLElement
  generators: GeneratorSpec[]
  value?: string
  title: string
  onPick: (id: string) => void
  onClose: () => void
  onCompare?: () => void // the variants grid: every technique on the current image
}) {
  return (
    <CardPicker
      anchor={props.anchor}
      title={props.title}
      tabs={[{ id: 'techniques', label: 'Techniques', items: techniqueItems(props.generators) }]}
      value={props.value}
      onPick={(id) => props.onPick(id)}
      onClose={props.onClose}
      footer={
        props.onCompare && (
          <>
            <span className="muted small">Les images montrent chaque technique sur un portrait.</span>
            <button
              type="button"
              onClick={() => {
                props.onClose()
                props.onCompare?.()
              }}
              title="Une grille d'aperçus : chaque technique sur votre image, avec vos réglages"
            >
              Voir sur mon image
            </button>
          </>
        )
      }
    />
  )
}
