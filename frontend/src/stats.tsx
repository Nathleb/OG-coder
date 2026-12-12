// Statistics before and after the cleanup, and the steps of the pipeline (APE-7, NET-5).
import type { Stats, StepSummary } from './api'
import { duration, SMALL_LINE_MM } from './geometry'

function mm(v: number): string {
  return v >= 1000 ? `${(v / 1000).toFixed(2)} m` : `${v.toFixed(0)} mm`
}

export function StatsTable({ before, after, alert, feed }: { before: Stats; after: Stats; alert: number; feed: number }) {
  // G1 moves the controller must take in per second while drawing: high values strain the link
  const rate = (s: Stats['total']) => (s.draw_length > 0 ? s.segments / (s.draw_length / (feed / 60)) : 0)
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
          {multi && after.layers.map((l) => <th key={l.id}>{l.name}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, f, isSmall]) => (
          <tr key={label}>
            <th>{label}</th>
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

/** One row per pipeline step, with what it changed; a click shows that step (APE-7). */
export function StepsTable(props: {
  steps: StepSummary[]
  shown: string
  hasImage: boolean
  onShow: (id: string) => void
}) {
  return (
    <table className="steps">
      <caption>Étapes : cliquez pour afficher la sortie d'une étape</caption>
      <thead>
        <tr>
          <th>Étape</th>
          <th>Tracés</th>
          <th>&lt; {SMALL_LINE_MM} mm</th>
          <th>Longueur</th>
          <th>Changement</th>
        </tr>
      </thead>
      <tbody>
        {props.hasImage && (
          <tr className={props.shown === 'image' ? 'shown' : ''} onClick={() => props.onShow('image')}>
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
            <tr key={st.id} className={props.shown === st.id ? 'shown' : ''} onClick={() => props.onShow(st.id)}>
              <th>{st.label}</th>
              <td>{st.traces}</td>
              <td>{st.small}</td>
              <td>{mm(st.draw_length)}</td>
              <td>
                {st.removed > 0 && <span className="removed-text">−{st.removed} supprimés </span>}
                {st.joined > 0 && <span className="joined-text">{st.joined} reliés </span>}
                {prev && delta !== 0 && <span className="muted">({delta > 0 ? '+' : ''}{delta})</span>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
