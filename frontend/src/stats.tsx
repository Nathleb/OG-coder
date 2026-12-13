// Statistics before and after the cleanup, and the steps of the pipeline (APE-7, NET-5).
import type { Stats, StepSummary } from './api'
import { NumberField } from './fields'
import { duration, SMALL_LINE_MM } from './geometry'

function mm(v: number): string {
  return v >= 1000 ? `${(v / 1000).toFixed(2)} m` : `${v.toFixed(0)} mm`
}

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

type Total = Stats['total']

function change(before: number, after: number, format: (v: number) => string): { text: string; good: boolean } {
  const pct = before > 0 ? Math.round(((after - before) / before) * 100) : 0
  if (pct === 0) return { text: 'inchangé par le nettoyage', good: false }
  return { text: `${format(before)} avant · ${pct > 0 ? '+' : ''}${pct} %`, good: after < before }
}

/** The figures that matter before plotting, as tiles, with the change made by the cleanup. */
export function Kpis(props: { before: Total; after: Total; alert: number; onAlert: (v: number) => void }) {
  const { before, after } = props
  const tiles: { label: string; value: string; delta: { text: string; good: boolean }; title: string }[] = [
    {
      label: 'Levées de stylo',
      value: after.lifts.toLocaleString('fr-FR'),
      delta: change(before.lifts, after.lifts, (v) => v.toLocaleString('fr-FR')),
      title: 'Nombre de tracés, donc de fois où le stylo se lève et se pose',
    },
    {
      label: 'Durée estimée',
      value: duration(after.duration),
      delta: change(before.duration, after.duration, duration),
      title: 'Temps de tracé, déplacements et temporisations du servo compris',
    },
    {
      label: 'Trait',
      value: mm(after.draw_length),
      delta: change(before.draw_length, after.draw_length, mm),
      title: 'Longueur tracée stylo baissé',
    },
    {
      label: 'À vide',
      value: mm(after.travel_length),
      delta: change(before.travel_length, after.travel_length, mm),
      title: 'Longueur des déplacements stylo levé',
    },
  ]
  const smallAlert = after.small > props.alert
  return (
    <div className="kpis">
      {tiles.map((t) => (
        <div className="kpi" key={t.label} title={t.title}>
          <span className="kpi-label">{t.label}</span>
          <span className="kpi-value">{t.value}</span>
          <span className={`kpi-delta${t.delta.good ? ' good' : ''}`}>{t.delta.text}</span>
        </div>
      ))}
      <div
        className={`kpi${smallAlert ? ' alert' : ''}`}
        title="NET-5 : petits tracés, surlignés en rouge dans l'aperçu ; ce sont eux qui multiplient les levées"
      >
        <span className="kpi-label">Tracés &lt; {SMALL_LINE_MM} mm</span>
        <span className="kpi-value">{after.small.toLocaleString('fr-FR')}</span>
        <NumberField label="alerte au-delà de" step={10} slider={false} value={props.alert} onChange={props.onAlert} />
      </div>
      {after.out_of_sheet > 0 && (
        <div className="kpi alert" title="PLA-3 : l'export sera refusé tant qu'un tracé sort de la feuille (MAC-1)">
          <span className="kpi-label">Hors feuille</span>
          <span className="kpi-value">{after.out_of_sheet}</span>
          <span className="kpi-delta">export refusé</span>
        </div>
      )}
    </div>
  )
}
