// APE-5: the bar above each side of the comparison: which side it is and its key figures.
import type { ReactNode } from 'react'
import type { ProcessResult } from './api'
import { duration } from './geometry'
import { mm } from './text'

export function CompareHeader(props: {
  label: string
  result: ProcessResult | null // null: being computed
  other?: ProcessResult | null // the other side, to show the change
  children?: ReactNode // actions at the right
}) {
  const t = props.result?.after.total
  const o = props.other?.after.total
  const delta = (a: number, b: number | undefined) => {
    if (b === undefined || b <= 0 || a === b) return null
    const p = Math.round(((a - b) / b) * 100)
    return p === 0 ? null : <span className={`delta${a < b ? ' good' : ''}`}>{`${p > 0 ? '+' : '−'}${Math.abs(p)} %`}</span>
  }
  return (
    <>
      <strong className="compare-label">{props.label}</strong>
      {t ? (
        <span className="compare-figures">
          <span>
            <strong>{t.lifts.toLocaleString('fr-FR')}</strong> levées {delta(t.lifts, o?.lifts)}
          </span>
          <span>
            <strong>{duration(t.duration)}</strong> {delta(t.duration, o?.duration)}
          </span>
          <span className="compare-length">
            <strong>{mm(t.draw_length)}</strong> tracés
          </span>
        </span>
      ) : (
        <span className="muted small">calcul…</span>
      )}
      <span className="spacer" />
      {props.children}
    </>
  )
}
