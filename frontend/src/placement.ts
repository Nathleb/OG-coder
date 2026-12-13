// PLA-1, PLA-3: shifts that align the drawing in the margins or bring it back inside the sheet.
import type { Align } from './api'

export type Bounds = [number, number, number, number] // x0, y0, x1, y1, machine mm (Y up)

/** Fraction of the free space left of and below the drawing, for an alignment (machine Y up). */
function anchorOf(a: Align): [number, number] {
  const x = a.endsWith('l') ? 0 : a.endsWith('r') ? 1 : 0.5
  const y = a.startsWith('t') ? 1 : a.startsWith('b') ? 0 : 0.5
  return [x, y]
}

const round2 = (v: number) => Math.round(v * 100) / 100 || 0 // never -0
// round away from zero to 0.01 mm, so the rounded shift still lands inside
const up = (v: number) => (Math.sign(v) * Math.ceil(Math.abs(v) * 100)) / 100

/** The shift that moves `bounds` to the alignment `a` of the box [lo, hi] on both axes. */
export function shiftToAnchor(bounds: Bounds, a: Align, lo: [number, number], hi: [number, number]): [number, number] {
  const [x0, y0, x1, y1] = bounds
  const [fx, fy] = anchorOf(a)
  const tx = lo[0] + (hi[0] - lo[0] - (x1 - x0)) * fx
  const ty = lo[1] + (hi[1] - lo[1] - (y1 - y0)) * fy
  return [round2(tx - x0), round2(ty - y0)]
}

/** The smallest shift that brings `bounds` inside the margins, else inside the sheet; null when
 * the drawing is larger than the sheet. */
export function shiftInside(bounds: Bounds, sheet: [number, number], margin: number): [number, number] | null {
  const [x0, y0, x1, y1] = bounds
  const [w, h] = sheet
  for (const m of [margin, 0]) {
    if (x1 - x0 > w - 2 * m || y1 - y0 > h - 2 * m) continue
    const into = (lo: number, hi: number, max: number) => up(lo < m ? m - lo : hi > max - m ? max - m - hi : 0)
    return [into(x0, x1, w), into(y0, y1, h)]
  }
  return null
}
