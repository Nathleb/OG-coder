// Generative workshop (ENT-4, GNR-1 to GNR-5): the settings of the open sketch built from its
// declared parameters, with a new seed button, its couches and its attached image.
import type { ReactNode } from 'react'
import type { Couche, EffectCatalogue, ParamValue, SketchInfo } from './api'
import { CompositionEditor } from './composition'
import { NumberField } from './fields'
import { sketchTitle } from './text'

const MAX_SEED = 9999

export function SketchPanel(props: {
  info: SketchInfo | null
  values: Record<string, ParamValue>
  onChange: (values: Record<string, ParamValue>) => void
  onImage: (file: File | null) => void
  editorOpen: boolean // the editor shows the error on its line
  name: string
  composition: Couche[] | null
  onComposition: (couches: Couche[] | null) => void
  catalogue: EffectCatalogue | null
  imageSettings: ReactNode // the settings of the attached image
}) {
  const { info, values } = props
  const seed = Number(values.seed ?? 1)
  return (
    <>
      <p className="muted small">
        Modifiez le code avec le bouton Code (touche E) ou dans votre éditeur : le dessin se recalcule à chaque
        enregistrement du fichier.
      </p>
      {info?.error && !props.editorOpen && <div className="error">{info.error}</div>}
      <div className="row">
        <NumberField
          label="Graine"
          step={1}
          min={0}
          max={MAX_SEED}
          value={seed}
          onChange={(v) => props.onChange({ ...values, seed: v })}
          help="Même graine, même dessin. Une autre graine redistribue le hasard."
        />
        <button onClick={() => props.onChange({ ...values, seed: Math.floor(Math.random() * (MAX_SEED + 1)) })}>
          Nouvelle graine
        </button>
      </div>
      <CompositionEditor
        couches={props.composition}
        onChange={props.onComposition}
        catalogue={props.catalogue}
        selfName={sketchTitle(props.name)}
        selfParams={info?.params ?? []}
        selfValues={values}
        onSelfChange={props.onChange}
      />
      <div className="row">
        <label className="button">
          {info?.has_image ? "Changer l'image" : 'Joindre une image'}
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
          <button className="danger" onClick={() => props.onImage(null)}>
            Retirer l'image
          </button>
        )}
      </div>
      {info?.has_image && (
        <details className="more">
          <summary>Réglages de l'image jointe</summary>
          {props.imageSettings}
        </details>
      )}
      <p className="help">
        Le sketch et les effets qui suivent un gris lisent l'image jointe, après ses réglages. Le sketch « Trame image » de
        la galerie s'en sert.
      </p>
    </>
  )
}
