// The one-line status under the preview: the figures that matter before plotting, with the
// change made by the cleanup. "Détails" opens the drawer with the steps, the per-layer table
// and the length histogram.
import type { ProcessResult } from './api'
import { NumberField } from './fields'
import { duration, SMALL_LINE_MM } from './geometry'
import { Histogram } from './Histogram'
import { StatsTable, StepsTable } from './stats'
import { mm } from './text'
import { Icon } from './ui'

function pct(before: number, after: number): string | null {
  if (before <= 0) return null
  const p = Math.round(((after - before) / before) * 100)
  return p === 0 ? null : `${p > 0 ? '+' : '−'}${Math.abs(p)} %`
}

export function StatusBar(props: {
  result: ProcessResult | null
  stale: boolean // a newer computation is running: the figures are greyed
  onValidate: () => void // ARC-7: compute the quick preview at full size
  open: boolean
  onToggle: () => void
  alert: number
}) {
  const { result } = props
  const after = result?.after.total
  const before = result?.before.total
  const lifts = after && before ? pct(before.lifts, after.lifts) : null
  return (
    <div className={`status-bar${props.stale ? ' stale' : ''}`}>
      {after && before ? (
        <span className="status-figures">
          <span title="Levées de stylo : une par tracé. Entre parenthèses, l'effet du nettoyage">
            <strong>{after.lifts.toLocaleString('fr-FR')}</strong> levées
            {lifts && <span className={`delta${after.lifts < before.lifts ? ' good' : ''}`}> {lifts}</span>}
          </span>
          <span title="Durée estimée du tracé, déplacements et temporisations du servo compris">
            <strong>{duration(after.duration)}</strong>
          </span>
          <span title="Longueur tracée stylo baissé">
            <strong>{mm(after.draw_length)}</strong> tracés
          </span>
          <span title="Longueur des déplacements stylo levé">
            <strong>{mm(after.travel_length)}</strong> à vide
          </span>
          <span
            className={after.small > props.alert ? 'alert' : ''}
            title={`Tracés de moins de ${SMALL_LINE_MM} mm : ce sont eux qui multiplient les levées`}
          >
            <strong>{after.small.toLocaleString('fr-FR')}</strong> courts
          </span>
          {before.out_of_sheet > 0 && after.out_of_sheet === 0 && (
            <span title="Ces tracés dépassaient de la feuille : ils sont coupés à son bord (vue « Hors feuille »)">
              <strong>{before.out_of_sheet.toLocaleString('fr-FR')}</strong> coupés au bord
            </span>
          )}
          {after.out_of_sheet > 0 && (
            <span className="alert" title="L'export sera refusé tant qu'un tracé sort de la feuille">
              <strong>{after.out_of_sheet}</strong> hors feuille
            </span>
          )}
          {result?.warnings?.map((w) => (
            <span key={w} className="alert" title={`${w} Le dessin reste exact et exportable.`}>
              {w.split(' : ')[0]}
            </span>
          ))}
        </span>
      ) : (
        <span className="muted">{props.stale ? 'Calcul en cours…' : 'Pas encore de dessin'}</span>
      )}
      {result?.draft && (
        <span className="draft-mark" title="Calculé sur une image réduite : même densité, moins de détail. Les chiffres sont approchés.">
          Aperçu rapide
          <button type="button" className="primary" onClick={props.onValidate} disabled={props.stale} title="Calculer sur l'image en taille réelle (V)">
            Calculer en taille réelle
          </button>
        </span>
      )}
      <span className="spacer" />
      <button
        className="ghost status-toggle"
        onClick={props.onToggle}
        aria-expanded={props.open}
        disabled={!result}
        title="Étapes, statistiques par calque et longueurs des tracés"
      >
        Détails <Icon name={props.open ? 'chevronDown' : 'chevronUp'} size={13} />
      </button>
    </div>
  )
}

export function DetailsDrawer(props: {
  result: ProcessResult
  shown: string
  alert: number
  onAlert: (v: number) => void
  feed: number
  minLength: number
}) {
  const { result } = props
  return (
    <div className="details-drawer">
      <div className="details-col">
        <StepsTable steps={result.steps} shown={props.shown} hasImage={result.images.length > 0} />
        <StatsTable
          before={result.before}
          after={result.after}
          alert={props.alert}
          feed={props.feed}
          pens={Object.fromEntries(result.layers.map((l) => [l.id, l]))}
        />
      </div>
      <div className="details-col">
        <Histogram before={result.before.lengths} after={result.after.lengths} minLength={props.minLength} />
        <NumberField
          label={`Alerte au-delà de N tracés < ${SMALL_LINE_MM} mm`}
          step={10}
          slider={false}
          value={props.alert}
          onChange={props.onAlert}
          hint="Le nombre de tracés courts s'affiche en rouge dans la barre d'état au-delà de ce seuil"
        />
      </div>
    </div>
  )
}
