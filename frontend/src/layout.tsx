// Mise en page (PLA-1 to PLA-3): fit to the sheet or free size, alignment, rotation, and the
// traces that leave the sheet with the button that brings them back.
import type { Align, CleanupParams, MachineProfile, ProcessResult } from './api'
import { NumberField, Segmented } from './fields'
import { shiftInside, shiftToAnchor } from './placement'

const round2 = (v: number) => Math.round(v * 100) / 100 || 0 // never -0
import { fr } from './text'

const ANCHORS: { id: Align; label: string }[] = [
  { id: 'tl', label: 'En haut à gauche' },
  { id: 't', label: 'En haut, centré' },
  { id: 'tr', label: 'En haut à droite' },
  { id: 'l', label: 'À gauche, centré' },
  { id: 'c', label: 'Au centre' },
  { id: 'r', label: 'À droite, centré' },
  { id: 'bl', label: 'En bas à gauche' },
  { id: 'b', label: 'En bas, centré' },
  { id: 'br', label: 'En bas à droite' },
]

/** PLA-3: the lines that went past the sheet, cut at its edge, and how to bring the drawing
 * back; shared by the Mise en page and Export steps. */
export function OutOfSheet(props: {
  result: ProcessResult
  margin: number
  onShift: (dx: number, dy: number) => void
  onFit: () => void
}) {
  const out = props.result.before.total.out_of_sheet // before the cut at the edge
  const bounds = props.result.bounds
  if (!out || !bounds) return null
  const shift = shiftInside(bounds, props.result.sheet, props.margin)
  return (
    <div className="out-of-sheet" role="status">
      <p>
        <strong>
          {fr(out, 0)} tracé{out > 1 ? 's' : ''} dépasse{out > 1 ? 'nt' : ''} de la feuille
        </strong>{' '}
        : coupé{out > 1 ? 's' : ''} à son bord, ce qui dépasse n'est ni affiché ni tracé (vue « Hors feuille »).
      </p>
      {shift ? (
        <button className="primary" onClick={() => props.onShift(shift[0], shift[1])}>
          Ramener dans la feuille
        </button>
      ) : (
        <button className="primary" onClick={props.onFit}>
          Ajuster à la feuille
        </button>
      )}
    </div>
  )
}

export function LayoutSettings(props: {
  cleanup: CleanupParams
  result: ProcessResult | null
  profile: MachineProfile | undefined
  onFit: (fit: boolean) => void
  onMargin: (v: number) => void
  onAlign: (a: Align) => void
  onRotation: (deg: number) => void
  onFree: (patch: Partial<CleanupParams>) => void // size and offsets: leave the fit mode
  onShift: (dx: number, dy: number) => void
}) {
  const { cleanup: c, result } = props
  const place = result?.placement
  const fit = c.fit
  // the fields show the placement as it is, also in fit mode: typing one leaves the fit
  const scale = fit && place ? round2(place.scale) : c.scale
  const offX = fit && place ? round2(place.offset_x) : c.offset_x
  const offY = fit && place ? round2(place.offset_y) : c.offset_y
  const bounds = result?.bounds ?? null
  const sheet = result?.sheet ?? (props.profile ? [props.profile.width, props.profile.height] : null)
  const align = (a: Align) => {
    if (fit) return props.onAlign(a)
    if (!bounds || !sheet) return
    const m = c.margin
    const [dx, dy] = shiftToAnchor(bounds, a, [m, m], [sheet[0] - m, sheet[1] - m])
    props.onShift(dx, dy)
  }
  const turn = (deg: number) => {
    const v = (((c.rotation + deg) % 360) + 540) % 360 - 180 // in ]-180, 180]
    props.onRotation(v === -180 ? 180 : v)
  }
  return (
    <>
      <section>
        <Segmented
          label="Mode"
          value={fit ? 'fit' : 'free'}
          options={[
            { id: 'fit', label: 'Ajuster à la feuille', hint: 'Le dessin remplit la feuille, marges comprises' },
            { id: 'free', label: 'Taille libre', hint: 'Taille en % ou en mm, position par décalage' },
          ]}
          onChange={(v) => props.onFit(v === 'fit')}
          help="Ajuster à la feuille agrandit ou réduit le dessin pour qu'il remplisse la feuille, marges comprises, à l'alignement choisi. Déplacer le dessin à la main ou taper une taille ou un décalage passe en taille libre, sans le faire bouger."
        />
        <NumberField
          label="Marge"
          unit="mm"
          step={1}
          max={50}
          value={c.margin}
          onChange={props.onMargin}
          help="Espace laissé blanc sur chaque bord de la feuille : l'ajustement, l'alignement et « Ramener dans la feuille » la respectent."
        />
        <NumberField
          label="Taille"
          unit="%"
          step={1}
          min={1}
          max={400}
          value={scale}
          onChange={(v) => props.onFree({ scale: v })}
          help="Agrandit ou réduit le dessin autour de son centre, en % de sa taille d'origine."
        />
        {place && (
          <NumberField
            label="Largeur"
            unit="mm"
            step={1}
            min={1}
            slider={false}
            value={round2(place.width)}
            onChange={(v) => place.width > 0 && props.onFree({ scale: round2((scale * v) / place.width) })}
            note={`hauteur ${fr(place.height, 1)} mm`}
            help="Largeur du cadre du dessin sur le papier ; la hauteur suit."
          />
        )}
      </section>
      <section>
        <h2 data-tip="Où est le dessin entier sur la feuille.">Position</h2>
        <div className="align-row">
          <div className="align-grid" role="group" aria-label="Alignement">
            {ANCHORS.map((a) => (
              <button
                key={a.id}
                className={fit && c.align === a.id ? 'on' : ''}
                aria-pressed={fit ? c.align === a.id : undefined}
                onClick={() => align(a.id)}
                title={a.label}
                aria-label={a.label}
                disabled={!fit && !bounds}
              >
                <span className="align-dot" />
              </button>
            ))}
          </div>
          <p className="muted small">
            {fit
              ? 'Où le dessin ajusté se place dans les marges.'
              : 'Pousse le dessin contre ce bord ou ce coin des marges.'}
          </p>
        </div>
        <NumberField
          label="Décalage X (→)"
          unit="mm"
          step={1}
          min={-1000}
          slider={false}
          value={offX}
          onChange={(v) => props.onFree({ offset_x: v })}
          help="Déplace le dessin vers la droite ; une valeur négative le déplace vers la gauche."
        />
        <NumberField
          label="Décalage Y (↑)"
          unit="mm"
          step={1}
          min={-1000}
          slider={false}
          value={offY}
          onChange={(v) => props.onFree({ offset_y: v })}
          help="Déplace le dessin vers le haut de la machine ; une valeur négative le déplace vers le bas."
        />
        <p className="muted small">
          Dans l'aperçu : le bouton « Déplacer le dessin » de la barre d'outils, ou Maj + glisser.
        </p>
      </section>
      <section>
        <h2 data-tip="Tourne le dessin entier, toutes couches comprises.">Rotation</h2>
        <div className="rotation-row">
          <button onClick={() => turn(90)} title="Un quart de tour vers la gauche" aria-label="Tourner de 90° vers la gauche">
            ↺ 90°
          </button>
          <button onClick={() => turn(-90)} title="Un quart de tour vers la droite" aria-label="Tourner de 90° vers la droite">
            ↻ 90°
          </button>
          {c.rotation !== 0 && (
            <button className="ghost" onClick={() => props.onRotation(0)}>
              Remettre droit
            </button>
          )}
        </div>
        <NumberField
          label="Angle"
          unit="°"
          step={1}
          min={-180}
          max={180}
          value={c.rotation}
          onChange={props.onRotation}
          help="Tourne le dessin autour de son centre, dans le sens inverse des aiguilles d'une montre pour un angle positif. L'ajustement à la feuille tient compte de la rotation."
        />
      </section>
      {bounds && sheet && (
        <section>
          <p className="small placement-extent">
            X {fr(bounds[0], 1)} à {fr(bounds[2], 1)} mm · Y {fr(bounds[1], 1)} à {fr(bounds[3], 1)} mm
          </p>
          {result && (
            <OutOfSheet result={result} margin={c.margin} onShift={props.onShift} onFit={() => props.onFit(true)} />
          )}
        </section>
      )}
    </>
  )
}
