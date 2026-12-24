// STY-1, STY-2: the pen box and the pens of a project. A couche draws on an output layer
// (`Couche.pen`); the pen of that layer (`Settings.pens`) is a copy of a pen of the box, so
// the couches that take the same pen share its layer and are drawn together, one pen change
// between two pens.
import type { BoxPen, Pen } from './api'

export const MAX_LAYER = 24 // as the server bounds a couche's pen

/** The lowest output layers not in use, as many as asked, as far as there are. */
export function freeLayers(count: number, used: Iterable<number>): number[] {
  const taken = new Set(used)
  const out: number[] = []
  for (let id = 1; id <= MAX_LAYER && out.length < count; id++) if (!taken.has(id)) out.push(id)
  return out
}

/** The output layer of a pen of the box: the one it already has, else a free one; 0 when
 * every layer is taken. */
export function layerOfPen(box: string, pens: Record<string, Pen>, used: Iterable<number>): number {
  const own = Object.entries(pens).find(([, p]) => p.box === box)
  if (own) return Number(own[0])
  const taken = [...used, ...Object.entries(pens).filter(([, p]) => p.box).map(([id]) => Number(id))]
  return freeLayers(1, taken)[0] ?? 0
}

/** The pens of a project with a pen of the box, the first, for each layer a couche draws on
 * that has no ink of its own yet; the same object when every one has. */
export function withPens(pens: Record<string, Pen>, layers: number[], box: BoxPen[]): Record<string, Pen> {
  const bare = [...new Set(layers)].filter((id) => id > 0 && !pens[id]?.box && !pens[id]?.color)
  if (!bare.length || !box.length) return pens
  return { ...pens, ...Object.fromEntries(bare.map((id) => [id, { ...pens[id], ...penCopy(box[0]) }])) }
}

/** What a layer keeps of a pen of the box. */
export function penCopy(pen: BoxPen): Pen {
  return { box: pen.id, name: pen.name, color: pen.color, width: pen.width }
}

/** The pens of a project brought up to date with the box; the same object when nothing
 * changed. A pen gone from the box stays as it was. */
export function synced(pens: Record<string, Pen>, box: BoxPen[]): Record<string, Pen> {
  let changed = false
  const out: Record<string, Pen> = {}
  for (const [id, pen] of Object.entries(pens)) {
    const from = pen.box ? box.find((b) => b.id === pen.box) : undefined
    const next = from ? { ...pen, ...penCopy(from) } : pen
    changed ||= next.name !== pen.name || next.color !== pen.color || next.width !== pen.width
    out[id] = next
  }
  return changed ? out : pens
}

function rgb(hex: string): [number, number, number] {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number]
}

/** GEN-12: the pen of the box whose ink is nearest a colour, if any is near enough. */
export function nearestPen(color: string, box: BoxPen[]): BoxPen | null {
  const [r, g, b] = rgb(color)
  let best: BoxPen | null = null
  let bestD = NEAR_INK
  for (const pen of box) {
    const [pr, pg, pb] = rgb(pen.color)
    const d = Math.hypot(r - pr, g - pg, b - pb)
    if (d < bestD) [best, bestD] = [pen, d]
  }
  return best
}

const NEAR_INK = 90 // RGB distance: past it, a colour has no pen of its own in the box

/** An id for a new pen of the box, from its name. */
export function penId(name: string, box: BoxPen[]): string {
  const base =
    name
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 18) || 'stylo'
  let id = base
  for (let n = 2; box.some((p) => p.id === id); n++) id = `${base}-${n}`
  return id
}
