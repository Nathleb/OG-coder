// Histogram of line lengths on a log scale, with the minimum length marked (NET-6).
import { fr } from './text'

const MIN_EDGE = 0.1 // mm
const BINS_PER_DECADE = 8

function binIndex(length: number): number {
  if (length < MIN_EDGE) return 0
  return Math.floor(Math.log10(length / MIN_EDGE) * BINS_PER_DECADE) + 1
}

function edge(i: number): number {
  return i === 0 ? 0 : MIN_EDGE * 10 ** ((i - 1) / BINS_PER_DECADE)
}

function counts(lengths: number[], n: number): number[] {
  const out = new Array<number>(n).fill(0)
  for (const v of lengths) out[Math.min(binIndex(v), n - 1)]++
  return out
}

export function Histogram({
  before,
  after,
  minLength,
}: {
  before: number[]
  after: number[]
  minLength: number
}) {
  const maxLen = [...before, ...after].reduce((m, v) => (v > m ? v : m), 1)
  const n = binIndex(maxLen) + 1
  const b = counts(before, n)
  const a = counts(after, n)
  const top = [...b, ...a].reduce((m, v) => (v > m ? v : m), 1)
  const W = 560
  const H = 150
  const pad = { l: 36, r: 8, t: 8, b: 26 }
  const bw = (W - pad.l - pad.r) / n
  const y = (c: number) => H - pad.b - (c / top) * (H - pad.t - pad.b)
  const xOf = (len: number) => {
    if (len <= 0) return pad.l
    const i = Math.log10(len / MIN_EDGE) * BINS_PER_DECADE + 1
    return pad.l + Math.min(Math.max(i, 0), n) * bw
  }
  const removed = before.filter((v) => v < minLength).length
  const ticks = [0.1, 1, 10, 100].filter((t) => t <= maxLen * 1.5)

  return (
    <figure className="histogram">
      <figcaption>
        Longueurs des tracés (échelle log) · <span className="swatch before" /> avant{' '}
        <span className="swatch after" /> après
        {minLength > 0 && (
          <>
            {' '}
            · longueur min {fr(minLength)} mm : {removed} tracés d'origine en dessous
          </>
        )}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Histogramme des longueurs de tracés">
        <line x1={pad.l} x2={W - pad.r} y1={H - pad.b} y2={H - pad.b} className="axis" />
        <text x={pad.l - 4} y={pad.t + 8} className="tick" textAnchor="end">
          {top}
        </text>
        <text x={pad.l - 4} y={H - pad.b} className="tick" textAnchor="end">
          0
        </text>
        {b.map((c, i) => (
          <rect
            key={`b${i}`}
            className="bar-before"
            x={pad.l + i * bw + 1}
            width={Math.max(bw - 2, 1)}
            y={y(c)}
            height={H - pad.b - y(c)}
          >
            <title>
              {fr(edge(i))} à {fr(edge(i + 1))} mm : {c} avant, {a[i]} après
            </title>
          </rect>
        ))}
        {a.map((c, i) => (
          <rect
            key={`a${i}`}
            className="bar-after"
            x={pad.l + i * bw + bw * 0.3}
            width={Math.max(bw * 0.4, 1)}
            y={y(c)}
            height={H - pad.b - y(c)}
            pointerEvents="none"
          />
        ))}
        {ticks.map((t) => (
          <text key={t} x={xOf(t)} y={H - 8} className="tick" textAnchor="middle">
            {fr(t)} mm
          </text>
        ))}
        {minLength > 0 && (
          <line
            x1={xOf(minLength)}
            x2={xOf(minLength)}
            y1={pad.t}
            y2={H - pad.b}
            className="min-line"
          />
        )}
      </svg>
    </figure>
  )
}
