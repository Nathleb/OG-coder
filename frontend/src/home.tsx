// The home screen, shown when no document is open: start from a file, an empty sheet or a new sketch, reopen
// a recent project, or open a sketch of the workshop gallery or a composition example.
import { useState } from 'react'
import { api, sketches, type CompositionExample, type ProjectInfo, type SketchFile, type SketchKind } from './api'
import { Thumb } from './picker'
import { thumbId, thumbSrcSet, thumbUrl, useThumbIndex } from './thumbs'
import { Icon, Popover } from './ui'

export const CALIBRATION_SKETCH = 'mire_de_calibration.py'

function when(iso: string): string {
  return new Date(iso).toLocaleString('fr-FR', { dateStyle: 'medium', timeStyle: 'short' })
}

/** Stand-in picture of a project saved before it had a thumbnail. */
function Placeholder({ seed }: { seed: string }) {
  let h = 0
  for (const c of seed) h = (h * 31 + c.charCodeAt(0)) >>> 0
  const a = 8 + (h % 14)
  const b = 22 + ((h >> 4) % 16)
  const c = 6 + ((h >> 8) % 20)
  return (
    <svg viewBox="0 0 96 64" className="card-thumb placeholder" aria-hidden="true">
      <path
        d={`M8 ${40 - c / 2}c12-${a} 18-${b} 28-12s14 ${c} 24-6 16-${a} 28 4`}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d={`M8 ${48 - a / 3}c14-${c / 2} 22-${a} 32-6s16 ${b / 2} 24 0 10-${c / 3} 24 2`}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeLinecap="round"
        opacity="0.5"
      />
    </svg>
  )
}

/** The thumbnail of the random composition card: a die. */
function DiceThumb() {
  const dots = [
    [38, 22],
    [58, 42],
    [48, 32],
    [58, 22],
    [38, 42],
  ]
  return (
    <svg viewBox="0 0 96 64" className="card-thumb placeholder" aria-hidden="true">
      <rect x="30" y="14" width="36" height="36" rx="7" fill="none" stroke="currentColor" strokeWidth="1.6" />
      {dots.map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="2.6" fill="currentColor" />
      ))}
    </svg>
  )
}

export function Home(props: {
  accept: string
  projects: ProjectInfo[]
  sketchFiles: SketchFile[]
  examples: CompositionExample[]
  onFile: (file: File) => void
  onOpenProject: (slug: string) => void
  onDeleteProject: (project: ProjectInfo) => void
  onOpenSketch: (name: string) => void
  onNewSheet: () => void
  onNewSketch: (kind: SketchKind) => void
  onExample: (example: CompositionExample) => void
  onRandom: () => void
}) {
  const [showAll, setShowAll] = useState(false)
  const index = useThumbIndex()
  const recent = showAll ? props.projects : props.projects.slice(0, 8)
  const gallery = props.sketchFiles.filter((f) => f.name !== CALIBRATION_SKETCH)
  return (
    <div className="home">
      <div className="home-inner">
        <section className="home-start">
          <label className="dropzone">
            <Icon name="upload" size={34} />
            <strong>Déposez une image, un SVG ou un G-code</strong>
            <span>ou cliquez pour choisir un fichier · PNG, JPG, WebP, BMP, TIFF, SVG, G-code</span>
            <input
              type="file"
              accept={props.accept}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) props.onFile(file)
                e.target.value = ''
              }}
            />
          </label>
          <div className="home-actions">
            <h2>Nouvelle feuille</h2>
            <button onClick={props.onNewSheet} title="Une feuille où empiler des images, des effets et vos propres traits, sans code">
              <Icon name="plus" /> Feuille vide
            </button>
            <h2>Nouveau sketch</h2>
            <button onClick={() => props.onNewSketch('blank')} title="Un sketch Python qui dessine des traits">
              <Icon name="plus" /> Vide
            </button>
            <button
              onClick={() => props.onNewSketch('shader')}
              title="Un sketch qui donne un gris en chaque point, tracé ensuite par une technique"
            >
              <Icon name="plus" /> Shader
            </button>
            <h2>Machine</h2>
            <button
              onClick={() => props.onOpenSketch(CALIBRATION_SKETCH)}
              title="Une feuille d'essai pour régler le stylo et vérifier les dimensions"
            >
              <Icon name="target" /> Mire de calibration
            </button>
          </div>
        </section>

        {props.projects.length > 0 && (
          <section>
            <div className="home-head">
              <h2>Récents</h2>
              {props.projects.length > 8 && (
                <button className="link" onClick={() => setShowAll((s) => !s)}>
                  {showAll ? 'Moins' : `Tous (${props.projects.length})`}
                </button>
              )}
            </div>
            <div className="card-grid">
              {recent.map((p) => (
                <div key={p.slug} className="card">
                  <button className="card-open" onClick={() => props.onOpenProject(p.slug)} title={`Ouvrir ${p.name}`}>
                    {p.thumbnail ? (
                      <img className="card-thumb" src={api.thumbnailUrl(p)} alt="" />
                    ) : (
                      <Placeholder seed={p.slug} />
                    )}
                    <strong>{p.name}</strong>
                    <small className="muted">{when(p.updated)}</small>
                  </button>
                  <Popover
                    button={<Icon name="more" />}
                    title="Plus d'actions"
                    buttonClassName="icon card-menu"
                    align="right"
                    className="menu"
                  >
                    {(close) => (
                      <button
                        className="menu-item danger"
                        onClick={() => {
                          close()
                          props.onDeleteProject(p)
                        }}
                      >
                        Supprimer le projet
                      </button>
                    )}
                  </Popover>
                </div>
              ))}
            </div>
          </section>
        )}

        {gallery.length > 0 && (
          <section>
            <div className="home-head">
              <h2>Galerie de l'atelier</h2>
            </div>
            <div className="card-grid">
              {gallery.map((f) => (
                <div key={f.name} className="card">
                  <button className="card-open" onClick={() => props.onOpenSketch(f.name)} title="Ouvrir ce sketch">
                    <Thumb thumb={{ src: sketches.thumbnailUrl(f.name, f.updated) }} className="card-thumb" />
                    <strong>{f.title}</strong>
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        <section>
            <div className="home-head">
              <h2>Exemples de composition</h2>
            </div>
            <div className="card-grid">
              <div className="card">
                <button
                  className="card-open"
                  onClick={props.onRandom}
                  title="Une composition tirée au hasard parmi les effets et les modificateurs : chaque clic en tire une autre"
                >
                  <DiceThumb />
                  <strong>Au hasard</strong>
                  <small className="muted clamp">Des couches, des effets et des modificateurs tirés au hasard.</small>
                </button>
              </div>
              {props.examples.map((ex) => {
                const id = index ? thumbId(index, 'examples', ex.name) : null
                return (
                <div key={ex.name} className="card">
                  <button className="card-open" onClick={() => props.onExample(ex)} title={ex.description}>
                    <Thumb
                      thumb={id === null ? null : { src: thumbUrl('examples', id), srcSet: thumbSrcSet('examples', id) }}
                      className="card-thumb"
                    />
                    <strong>{ex.name}</strong>
                    <small className="muted clamp">{ex.description}</small>
                  </button>
                </div>
                )
              })}
            </div>
          </section>
      </div>
    </div>
  )
}
