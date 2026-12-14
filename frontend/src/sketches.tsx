// The Sketch step: the open sketch (name, code, seed), its couches, and the image attached
// to it. The settings of the sketch are built from its declared parameters.
import type { ReactNode } from 'react'
import type { Couche, EffectCatalogue, GeneratorSpec, ParamValue, Pen, SketchFile, SketchInfo } from './api'
import { CompositionEditor } from './composition'
import { SeedField } from './fields'
import { Icon } from './ui'

const MAX_SEED = 9999

export function SketchPanel(props: {
  info: SketchInfo | null
  values: Record<string, ParamValue>
  onChange: (values: Record<string, ParamValue>) => void
  onImage: (file: File | null) => void
  editorOpen: boolean // the editor shows the error on its line
  onEditor: () => void
  file: string
  title: string
  composition: Couche[] | null
  onComposition: (couches: Couche[] | null) => void
  catalogue: EffectCatalogue | null
  sketchFiles: SketchFile[]
  selected: string | null
  onSelect: (uid: string) => void
  imageUrl: string | null // the attached image, as the preview has it
  imageSettings: ReactNode // the settings of the attached image
  generators: GeneratorSpec[] // the techniques of a Gris tracé couche
  pens: Record<string, Pen>
  onPen: (id: number, pen: Pen) => void
  penList: ReactNode // STY-2: the layers of the drawing with their ink and pen width
}) {
  const { info, values } = props
  const seed = Number(values.seed ?? 1)
  return (
    <>
      <div className="step-head">
        <h1 className="step-title" title={props.file}>
          {props.title}
        </h1>
        <button
          type="button"
          className={`text-button${props.editorOpen ? ' on' : ''}`}
          onClick={props.onEditor}
          aria-pressed={props.editorOpen}
          title="Éditer le code du sketch à côté du dessin (touche E)"
        >
          <Icon name="code" /> Code
        </button>
      </div>
      <p className="help">
        Modifiez le code avec le bouton Code (touche E) ou dans votre éditeur : le dessin se recalcule à chaque
        enregistrement du fichier.
      </p>
      {info?.error && !props.editorOpen && <div className="error">{info.error}</div>}
      <SeedField
        label="Graine"
        value={seed}
        max={MAX_SEED}
        onChange={(v) => props.onChange({ ...values, seed: v })}
        help="Même graine, même dessin. Une autre graine redistribue le hasard."
      />
      <section>
        <CompositionEditor
          couches={props.composition}
          onChange={props.onComposition}
          catalogue={props.catalogue}
          self={{ file: props.file, name: props.title, params: info?.params ?? [], values, onChange: props.onChange }}
          sketchFiles={props.sketchFiles}
          selected={props.selected}
          onSelect={props.onSelect}
          generators={props.generators}
          mmPerPx={null}
          hasImage={Boolean(info?.has_image)}
          pens={props.pens}
          onPen={props.onPen}
        />
      </section>
      {props.penList && (
        <section>
          <h2>Calques et stylos</h2>
          {props.penList}
          <p className="help">
            L'encre et la largeur de la pointe de chaque calque, pour juger le rendu dans l'aperçu ; vide : la largeur
            de l'aperçu. Le calque où trace une couche se choisit dans son réglage Stylo.
          </p>
        </section>
      )}
      <section>
        <h2>Image jointe</h2>
        <div className="attached">
          {info?.has_image && props.imageUrl ? (
            <img className="attached-thumb" src={props.imageUrl} alt="" />
          ) : (
            <span className="attached-thumb empty" aria-hidden="true">
              <Icon name="image" size={20} />
            </span>
          )}
          <span className="attached-text">
            {info?.has_image ? (
              <span className="muted small">
                {info.image_size ? `${info.image_size[0]} × ${info.image_size[1]} px` : 'Image jointe'}
              </span>
            ) : (
              <span className="muted small">Aucune image</span>
            )}
            <span className="attached-actions">
              <label className="button">
                {info?.has_image ? 'Remplacer' : 'Joindre une image'}
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) props.onImage(file)
                    e.target.value = ''
                  }}
                />
              </label>
              {info?.has_image && (
                <button type="button" className="danger" onClick={() => props.onImage(null)}>
                  Retirer
                </button>
              )}
            </span>
          </span>
        </div>
        <p className="help">
          Le sketch et les effets qui suivent un gris lisent l'image jointe, après ses réglages. Le sketch « Trame
          image » de la galerie s'en sert.
        </p>
        {info?.has_image && (
          <details className="more">
            <summary>Réglages de l'image jointe</summary>
            {props.imageSettings}
          </details>
        )}
      </section>
    </>
  )
}
