// The Couches step, the same for every document: the head with the presets (and the code of a
// sketch), the seed, the couches, and the pens of the drawing.
import type { ComponentProps, ReactNode } from 'react'
import type { ParamValue, SketchInfo } from './api'
import { CompositionEditor, type SelfSketch } from './composition'
import { drawsImage, isOwn } from './couches'
import { SeedField } from './fields'
import { CouchesHead } from './projects'
import { Icon } from './ui'

const MAX_SEED = 9999

export function CouchesPanel(props: {
  head: Omit<ComponentProps<typeof CouchesHead>, 'title' | 'file' | 'extra'> // the presets
  sketch: {
    info: SketchInfo | null
    file: string
    title: string
    editorOpen: boolean // the editor shows the error on its line
    onEditor: () => void
  } | null // null: a sheet without a sketch of its own
  values: Record<string, ParamValue> // the seed, and the settings of the sketch
  onValues: (values: Record<string, ParamValue>) => void
  editor: Omit<ComponentProps<typeof CompositionEditor>, 'self'>
  penList: ReactNode // STY-2: the layers of the drawing with their ink and pen width
}) {
  const { sketch, values, editor } = props
  const self: SelfSketch | null = sketch && {
    file: sketch.file,
    name: sketch.title,
    params: sketch.info?.params ?? [],
    values,
    onChange: props.onValues,
  }
  // the seed only matters to what is drawn at random
  const seeded = sketch !== null || (editor.couches ?? []).some((c) => !isOwn(c) || (c.image && !drawsImage(c)))
  return (
    <>
      <CouchesHead
        {...props.head}
        title={sketch?.title ?? 'Couches'}
        file={sketch?.file}
        extra={
          sketch && (
            <button
              type="button"
              className={`text-button${sketch.editorOpen ? ' on' : ''}`}
              onClick={sketch.onEditor}
              aria-pressed={sketch.editorOpen}
              title="Éditer le code du sketch à côté du dessin (touche E)"
            >
              <Icon name="code" /> Code
            </button>
          )
        }
      />
      {seeded && (
        <section>
          <SeedField
            label="Graine de la feuille"
            value={Number(values.seed ?? 1)}
            max={MAX_SEED}
            onChange={(v) => props.onValues({ ...values, seed: v })}
            help="Même graine, même dessin. Une autre graine redistribue le hasard de toutes les couches."
          />
        </section>
      )}
      {sketch && (
        <p className="help">
          Modifiez le code avec le bouton Code (touche E) ou dans votre éditeur : le dessin se recalcule à chaque
          enregistrement du fichier.
        </p>
      )}
      {sketch?.info?.error && !sketch.editorOpen && <div className="error">{sketch.info.error}</div>}
      <section>
        <CompositionEditor {...editor} self={self} />
      </section>
      {props.penList && (
        <section>
          <h2 data-tip="Un calque réunit les traits d’un même stylo. La machine les trace ensemble, puis vous changez de stylo.">Calques et stylos</h2>
          {props.penList}
          <p className="help">
            L'encre et la largeur de la pointe de chaque calque, pour juger le rendu dans l'aperçu ; vide : la largeur
            de l'aperçu. Le calque où trace une couche se choisit dans son réglage Stylo.
          </p>
        </section>
      )}
    </>
  )
}
