// The image of a couche (CMP-7): what it is, another file for it, the couches that share it,
// its treatment, and its split into one couche per colour (GEN-12).
import { useRef, useState } from 'react'
import { api, type Couche, type ImageParams, type SheetImage } from './api'
import { drawsImage, uid } from './couches'
import { ImageSettings } from './panels'
import { Icon } from './ui'

const COLOR_COUNTS = Array.from({ length: 11 }, (_, i) => i + 2)

export function ImageBlock(props: {
  couche: Couche
  images: Record<string, SheetImage> // those on the sheet
  sharedBy: number // couches that read the image of this one
  required: boolean // the couche follows the grey of an image: it draws nothing sensible without
  onChange: (c: Couche) => void
  onCopy: (key: string, image: SheetImage) => void // an image of its own, with the same file
  onParams: (key: string, params: (p: ImageParams) => ImageParams) => void
  onFile: (file: File) => void
  cropping: string | null
  onCrop: (key: string | null) => void
  onSeparate: (count: number) => Promise<void>
}) {
  const { couche: c, images } = props
  const input = useRef<HTMLInputElement>(null)
  const [count, setCount] = useState(3)
  const [separating, setSeparating] = useState(false)
  const key = c.image && images[c.image] ? c.image : null
  const image = key ? images[key] : null
  const others = Object.entries(images).filter(([k]) => k !== key)
  return (
    <>
      <h3 className="inspector-sub" data-tip="L’image que suit cette couche, et ses réglages.">Image</h3>
      <div className="attached">
        {image?.asset ? (
          <img className="attached-thumb" src={api.sourceUrl(image.asset, image.params, 200)} alt="" />
        ) : (
          <span className="attached-thumb empty" aria-hidden="true">
            <Icon name="image" size={20} />
          </span>
        )}
        <span className="attached-text">
          <span className="muted small attached-name" title={image?.name}>
            {image ? image.name : props.required ? 'Cette couche suit une image : choisissez-la' : 'Aucune image'}
          </span>
          <span className="attached-actions">
            <button type="button" onClick={() => input.current?.click()}>
              {image ? 'Remplacer' : 'Choisir un fichier'}
            </button>
            {image && !props.required && (
              <button type="button" className="danger" onClick={() => props.onChange({ ...c, image: null })}>
                Retirer
              </button>
            )}
          </span>
          <input
            ref={input}
            type="file"
            accept="image/*"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) props.onFile(file)
              e.target.value = ''
            }}
          />
        </span>
      </div>
      {others.length > 0 && (
        <label className="field">
          <span>Sur la feuille</span>
          <select
            value={key ?? ''}
            onChange={(e) => e.target.value && props.onChange({ ...c, image: e.target.value })}
            title="Prendre une image déjà sur la feuille, avec ses réglages"
          >
            {!key && <option value="">Choisir…</option>}
            {Object.entries(images).map(([k, im]) => (
              <option key={k} value={k}>
                {im.name || 'Image'}
              </option>
            ))}
          </select>
        </label>
      )}
      {image && key && (
        <>
          {props.sharedBy > 1 && (
            <p className="muted small shared-image">
              Réglages communs à {props.sharedBy} couches.{' '}
              <button
                type="button"
                className="link"
                onClick={() => {
                  const own = `image-${uid()}`
                  props.onCopy(own, image)
                  props.onChange({ ...c, image: own })
                }}
                title="Donner à cette couche ses propres réglages d’image, sans toucher aux autres"
              >
                Régler à part
              </button>
            </p>
          )}
          <details className="more">
            <summary>Réglages de l’image</summary>
            <ImageSettings
              image={image.params}
              setImage={(f) => props.onParams(key, f)}
              setImg={(name) => (v) => props.onParams(key, (p) => ({ ...p, [name]: v }))}
              onCrop={() => props.onCrop(props.cropping === key ? null : key)}
              cropping={props.cropping === key}
            />
          </details>
          {drawsImage(c) && (
            <span className="split-button">
              <button
                type="button"
                disabled={separating}
                onClick={() => {
                  setSeparating(true)
                  void props.onSeparate(count).finally(() => setSeparating(false))
                }}
                title="Remplace les couches de cette image par une couche par couleur dominante, le papier mis à part, avec les techniques de celle-ci. Les autres couches restent. Ctrl+Z revient en arrière."
              >
                {separating ? 'Séparation…' : 'Séparer les couleurs'}
              </button>
              <select value={count} onChange={(e) => setCount(Number(e.target.value))} aria-label="Nombre de couleurs" title="Nombre de couleurs">
                {COLOR_COUNTS.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </span>
          )}
        </>
      )}
    </>
  )
}
