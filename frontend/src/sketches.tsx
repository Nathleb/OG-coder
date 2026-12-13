// Generative workshop (ENT-4, GNR-1 to GNR-5): the sketches folder, and the settings of the
// open sketch built from its declared parameters, with a new seed button.
import { useState } from 'react'
import type { Couche, EffectCatalogue, ParamValue, SketchFile, SketchInfo, SketchKind } from './api'
import { CompositionEditor } from './composition'
import { NumberField } from './fields'

const MAX_SEED = 9999

/** A path seen from WSL, as Windows shows it: /mnt/c/Users/... becomes C:\Users\... */
function windowsPath(path: string): string {
  const m = /^\/mnt\/([a-z])\/(.*)$/.exec(path)
  return m ? `${m[1].toUpperCase()}:\\${m[2].replaceAll('/', '\\')}` : path
}

/** File name to a readable title: champ_de_flux.py becomes Champ de flux. */
function label(file: string): string {
  const words = file.replace(/\.py$/, '').replaceAll('_', ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** The sketches as cards, on the first screen of the workshop. */
export function SketchCards({ files, onOpen }: { files: SketchFile[]; onOpen: (name: string) => void }) {
  return (
    <div className="recent">
      <h2>Galerie</h2>
      <div className="recent-grid">
        {files.map((f) => (
          <button key={f.name} className="recent-card sketch-card" onClick={() => onOpen(f.name)}>
            <svg viewBox="0 0 64 40" aria-hidden="true">
              <path
                d="M6 30c8-20 14-24 20-14s8 14 14 2 10-14 18-6"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
            <strong>{label(f.name)}</strong>
            <small className="muted">{new Date(f.updated * 1000).toLocaleDateString('fr-FR')}</small>
          </button>
        ))}
      </div>
    </div>
  )
}

export function SketchGallery(props: {
  files: SketchFile[]
  onOpen: (name: string) => void
  onCreate: (name: string, kind: SketchKind) => void
}) {
  const [name, setName] = useState('')
  return (
    <>
      <ul className="project-list">
        {props.files.map((f) => (
          <li key={f.name}>
            <button className="link" onClick={() => props.onOpen(f.name)} title="Ouvrir ce sketch">
              {label(f.name)}
            </button>
          </li>
        ))}
      </ul>
      <div className="row">
        <input value={name} placeholder="Nom du sketch" onChange={(e) => setName(e.target.value)} />
        <button disabled={!name.trim()} onClick={() => props.onCreate(name.trim(), 'blank')} title="Un sketch qui dessine des traits">
          Feuille vide
        </button>
        <button disabled={!name.trim()} onClick={() => props.onCreate(name.trim(), 'shader')} title="Un sketch qui calcule un gris par point, tracé par une technique">
          Shader
        </button>
        <button
          disabled={!name.trim()}
          onClick={() => props.onCreate(name.trim(), 'composition')}
          title="Des couches d'effets empilées, sans code"
        >
          Composition
        </button>
      </div>
      <p className="help">
        GNR-1 : un sketch est un fichier Python avec PARAMS et draw(sheet, p, rng), rangé dans
        Documents\OG-coder\Sketches. Un fichier .py importé y est copié. « Feuille vide » (ENT-4) crée un sketch qui
        trace des traits ; « Shader » un sketch où une fonction donne le gris de chaque point, tracé ensuite par une
        technique (courbes de niveau, hachures, pointillisme…) ; « Composition » une pile de couches d'effets (texte,
        mosaïques, réaction-diffusion, croissance…) sans code. Tout sketch peut aussi recevoir des couches. Le bouton Code
        ou la touche E ouvre l'éditeur.
      </p>
    </>
  )
}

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
}) {
  const { info, values } = props
  const seed = Number(values.seed ?? 1)
  return (
    <>
      {info?.path && (
        <p className="muted small">
          Fichier : <code>{windowsPath(info.path)}</code>. Modifiez-le dans l'éditeur intégré (bouton Code, touche E) ou
          dans le vôtre : le dessin se recalcule dès l'enregistrement (GNR-2).
        </p>
      )}
      {info?.error && !props.editorOpen && <div className="error">{info.error}</div>}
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
      <CompositionEditor
        couches={props.composition}
        onChange={props.onComposition}
        catalogue={props.catalogue}
        selfName={label(props.name)}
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
      <p className="help">
        GNR-4 : le sketch lit l'image avec sheet.gray(x, y), après les réglages d'image. Le sketch « trame_image » de la
        galerie s'en sert, comme les effets qui suivent un gris (« Image jointe »).
      </p>
    </>
  )
}
