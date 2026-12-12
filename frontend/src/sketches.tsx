// Generative workshop (ENT-4, GNR-1 to GNR-5): the sketches folder, and the settings of the
// open sketch built from its declared parameters, with a new seed button.
import { useState } from 'react'
import type { ParamValue, SketchFile, SketchInfo } from './api'
import { NumberField } from './fields'
import { GeneratorFields } from './layers'

const MAX_SEED = 9999

/** A path seen from WSL, as Windows shows it: /mnt/c/Users/... becomes C:\Users\... */
function windowsPath(path: string): string {
  const m = /^\/mnt\/([a-z])\/(.*)$/.exec(path)
  return m ? `${m[1].toUpperCase()}:\\${m[2].replaceAll('/', '\\')}` : path
}

export function SketchGallery(props: {
  files: SketchFile[]
  onOpen: (name: string) => void
  onCreate: (name: string) => void
}) {
  const [name, setName] = useState('')
  return (
    <>
      <div className="sketch-list">
        {props.files.map((f) => (
          <button key={f.name} className="link" onClick={() => props.onOpen(f.name)} title="Ouvrir ce sketch">
            {f.name.replace(/\.py$/, '')}
          </button>
        ))}
      </div>
      <div className="row">
        <input value={name} placeholder="Nom du sketch" onChange={(e) => setName(e.target.value)} />
        <button disabled={!name.trim()} onClick={() => props.onCreate(name.trim())}>
          Feuille vide
        </button>
      </div>
      <p className="help">
        GNR-1 : un sketch est un fichier Python avec PARAMS et draw(sheet, p, rng), rangé dans
        Documents\OG-coder\Sketches. Un fichier .py importé y est copié. « Feuille vide » (ENT-4) crée un sketch de
        départ à modifier.
      </p>
    </>
  )
}

export function SketchPanel(props: {
  info: SketchInfo | null
  values: Record<string, ParamValue>
  onChange: (values: Record<string, ParamValue>) => void
  onImage: (file: File | null) => void
}) {
  const { info, values } = props
  const seed = Number(values.seed ?? 1)
  const spec = info && { id: 'sketch', name: '', description: '', params: info.params }
  return (
    <>
      {info?.path && (
        <p className="muted small">
          Fichier : <code>{windowsPath(info.path)}</code>. Enregistrez-le dans votre éditeur : le dessin se recalcule
          aussitôt (GNR-2).
        </p>
      )}
      {info?.error && <div className="error">{info.error}</div>}
      <div className="row">
        <NumberField
          label="Graine"
          step={1}
          min={0}
          max={MAX_SEED}
          value={seed}
          onChange={(v) => props.onChange({ ...values, seed: v })}
          help="GEN-2 : même graine, même dessin."
        />
        <button onClick={() => props.onChange({ ...values, seed: Math.floor(Math.random() * (MAX_SEED + 1)) })}>
          Nouvelle graine
        </button>
      </div>
      {spec && (
        <GeneratorFields
          spec={spec}
          values={values}
          mmPerPx={null}
          onChange={(name, v) => props.onChange({ ...values, [name]: v })}
        />
      )}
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
      <p className="help">
        GNR-4 : le sketch lit l'image avec sheet.gray(x, y), après les réglages d'image. Le sketch « trame_image » de la
        galerie s'en sert.
      </p>
    </>
  )
}
