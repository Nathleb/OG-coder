// CMP-10: retouching the drawing by hand: the tool in hand, and the conversion of a gesture
// made on the sheet into the space of each couche it touches.
import type { Couche, Edit, ProcessResult, RetouchTool } from './api'
import { DRAWING, handCouche } from './couches'

export interface Brush {
  tool: RetouchTool
  size: number // mm on the sheet
  all: boolean // rub out every visible couche, not only the selected one
}

export const DEFAULT_BRUSH: Brush = { tool: 'erase', size: 5, all: true }

/** Where the couche's own space lies on the sheet: p -> p * k + t, complex numbers. */
function spaceOf(c: Couche, result: ProcessResult): { k: [number, number]; t: [number, number] } | null {
  const ghost = result.couches?.find((g) => g.uid === c.uid)
  if (ghost) return { k: ghost.scale, t: ghost.shift }
  // not computed yet: a couche left where it draws only has the placement of the sheet
  if (c.dx || c.dy || (c.scale ?? 100) !== 100 || c.rotation) return null
  return { k: result.scale, t: result.shift }
}

/** A gesture on the sheet (mm, page space) as a retouch of this couche. */
function editFor(c: Couche, result: ProcessResult, tool: RetouchTool, size: number, points: number[]): Edit | null {
  const space = spaceOf(c, result)
  if (!space) return null
  const [a, b] = space.k
  const n = a * a + b * b
  if (!(n > 0)) return null
  const out: number[] = []
  for (let i = 0; i < points.length; i += 2) {
    const x = points[i] - space.t[0]
    const y = points[i + 1] - space.t[1]
    out.push(Math.round(((x * a + y * b) / n) * 1000) / 1000, Math.round(((y * a - x * b) / n) * 1000) / 1000)
  }
  const width = size / Math.sqrt(n)
  return { tool, size: Math.min(2000, Math.max(0.001, Math.round(width * 1000) / 1000)), points: out }
}

const withEdit = (c: Couche, edit: Edit): Couche => ({ ...c, edits: [...(c.edits ?? []), edit] })

/** The couches after a gesture, and the couche it went to; null when nothing could take it. */
export function retouched(
  couches: Couche[],
  selected: Couche | undefined,
  result: ProcessResult,
  brush: Brush,
  points: number[],
): { couches: Couche[]; select: string | null } | null {
  if (brush.tool === 'draw') {
    // the drawing couche in hand, or a new one on top, on the pen of the selected couche
    const own = selected?.effect.id === DRAWING && selected.visible && selected.mode === 'draw' ? selected : null
    const target = own ?? handCouche(selected?.pen || 1)
    const edit = editFor(target, result, 'draw', brush.size, points)
    if (!edit) return null
    const next = withEdit(target, edit)
    return own
      ? { couches: couches.map((c) => (c.uid === own.uid ? next : c)), select: null }
      : { couches: [next, ...couches], select: next.uid }
  }
  let touched = false
  const next = couches.map((c) => {
    // a mask has no lines of its own on the sheet
    if (!c.visible || (c.mode !== 'draw' && c.mode !== 'cover')) return c
    if (!brush.all && c.uid !== selected?.uid) return c
    const edit = editFor(c, result, brush.tool, brush.size, points)
    if (!edit) return c
    touched = true
    return withEdit(c, edit)
  })
  return touched ? { couches: next, select: null } : null
}
