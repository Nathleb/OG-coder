// Shared constants and helpers for the preview and the statistics.

export const SMALL_LINE_MM = 2 // NET-5
// ink-like colours of the layers that have none of their own, far from the overlay colours
// (short traces magenta, travel blue, removed orange, joined green)
export const LAYER_COLORS = ['#1d3557', '#7a4a1e', '#0b6265', '#56408f', '#5b6b2a', '#3d4451']
export const SHORT_OVERLAY = 'rgba(232, 0, 140, 0.85)' // magenta, the short traces halo

/** Estimated plot time, rounded to the minute. */
export function duration(s: number): string {
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return h ? `${h} h ${m.toString().padStart(2, '0')}` : `${m} min`
}

/** Clock of the simulation, m:ss or h:mm:ss. */
export function clock(s: number): string {
  const total = Math.floor(s)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const sec = (total % 60).toString().padStart(2, '0')
  return h ? `${h}:${m.toString().padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** Length in mm of a flat [x0, y0, x1, y1, ...] line. */
export function lineLength(flat: number[]): number {
  let total = 0
  for (let i = 2; i < flat.length; i += 2) {
    total += Math.hypot(flat[i] - flat[i - 2], flat[i + 1] - flat[i - 1])
  }
  return total
}
