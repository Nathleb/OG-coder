// Statistics before and after the cleanup, and the steps of the pipeline (APE-7, NET-5).
import type { Stats, StepSummary } from './api'
import { duration, SMALL_LINE_MM } from './geometry'
import { viewLabel } from './steps'
import { mm } from './text'

export function StatsTable({
  before,
  after,
  alert,
  feed,
  pens = {},
}: {
  before: Stats
  after: Stats
  alert: number
  feed: number
  pens?: Record<number, { servo?: number | null; feed?: number | null }> // a layer's own S and speed
}) {
  // G1 moves the controller must take in per second while drawing: high values strain the link
  const rate = (s: Stats['total']) =>
    s.draw_length > 0 ? s.segments / (s.draw_length / ((pens[s.id]?.feed ?? feed) / 60)) : 0
  const pen = (id: number) => {
    const p = pens[id]
    const parts = [p?.servo != null && `S${p.servo}`, p?.feed != null && `F${p.feed}`].filter(Boolean)
    return parts.length ? `Stylo baissé et vitesse propres au calque : ${parts.join(' · ')}` : undefined
  }
  const tips: Record<string, string> = {
    'Tracés et levées': 'Un tracé : un trait dessiné sans lever le stylo. Chaque tracé coûte une levée.',
    'Longueur tracée': 'Distance parcourue stylo baissé.',
    'Longueur à vide': 'Distance parcourue stylo levé, entre deux tracés.',
    'Durée estimée': 'Tracé, déplacements et attentes du servo compris.',
    'Tracés hors feuille': 'Tracés qui dépassent du papier. Avant : ils seront coupés au bord.',
    'Lignes G-code': 'Nombre d’instructions envoyées à la machine.',
    'Segments G1 par seconde': 'Instructions que la machine doit lire par seconde. Trop : elle peut saccader.',
  }
  const rows: [string, (s: Stats['total']) => string, boolean?][] = [
    ['Tracés et levées', (s) => s.lifts.toString()],
    [`Tracés < ${SMALL_LINE_MM} mm`, (s) => s.small.toString(), true],
    ['Longueur tracée', (s) => mm(s.draw_length)],
    ['Longueur à vide', (s) => mm(s.travel_length)],
    ['Durée estimée', (s) => duration(s.duration)],
    ['Tracés hors feuille', (s) => s.out_of_sheet.toString()],
    ['Lignes G-code', (s) => s.gcode_lines.toLocaleString('fr-FR')],
    ['Segments G1 par seconde', (s) => Math.round(rate(s)).toString()],
  ]
  const multi = after.layers.length > 1
  return (
    <table className="stats">
      <thead>
        <tr>
          <th />
          <th>Avant</th>
          <th>Après</th>
          {multi &&
            after.layers.map((l) => (
              <th key={l.id} title={pen(l.id)}>
                {l.name}
              </th>
            ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, f, isSmall]) => (
          <tr key={label}>
            <th data-tip={tips[label] ?? (isSmall ? 'Tracés très courts : ils multiplient les levées sans se voir.' : undefined)}>{label}</th>
            <td>{f(before.total)}</td>
            <td
              className={
                (isSmall && after.total.small > alert) ||
                (label.startsWith('Tracés hors') && after.total.out_of_sheet > 0)
                  ? 'alert'
                  : ''
              }
            >
              {f(after.total)}
            </td>
            {multi && after.layers.map((l) => <td key={l.id}>{f(l)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** One row per pipeline step, with what it changed; the shown step is highlighted (APE-7). */
export function StepsTable(props: { steps: StepSummary[]; shown: string; hasImage: boolean }) {
  return (
    <table className="steps">
      <caption>Étapes du calcul (la vue de l'aperçu choisit celle qui s'affiche)</caption>
      <thead>
        <tr>
          <th>Étape</th>
          <th>Tracés</th>
          <th>&lt; {SMALL_LINE_MM} mm</th>
          <th>Longueur</th>
          <th data-tip="Tracés en plus ou en moins par rapport à l’étape d’avant.">Changement</th>
        </tr>
      </thead>
      <tbody>
        {props.hasImage && (
          <tr className={props.shown === 'image' ? 'shown' : ''}>
            <th>Image pré-traitée</th>
            <td colSpan={4} className="muted">
              niveaux de gris après les réglages d'image
            </td>
          </tr>
        )}
        {props.steps.map((st, i) => {
          const prev = props.steps[i - 1]
          const delta = prev ? st.traces - prev.traces : 0
          return (
            <tr key={st.id} className={props.shown === st.id ? 'shown' : ''}>
              <th>{st.id === 'result' ? st.label : viewLabel(st.id, st.label)}</th>
              <td>{st.traces}</td>
              <td>{st.small}</td>
              <td>{mm(st.draw_length)}</td>
              <td>
                {st.removed > 0 && <span className="removed-text">−{st.removed} supprimés </span>}
                {st.joined > 0 && <span className="joined-text">{st.joined} reliés </span>}
                {prev && delta !== 0 && <span className="muted">({delta > 0 ? '+' : ''}{delta})</span>}
                {st.skipped && <span className="alert-text">abandonnée : trop longue</span>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
