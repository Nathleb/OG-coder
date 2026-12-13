// Timeline of the plot in its real order, for the animated simulation (APE-4).
// Same timing model as the backend estimate (stats.py): travel at G0 speed, drawing at
// the feed (the layer's own when it sets one), a servo dwell after each pen down and pen
// up. Pen change pauses join it with the pen library (STY).
import type { ProcessResult } from './api'

export interface Timing {
  feed: number // mm/min, drawing
  travel: number // mm/min, pen up
  dwell: number // s, after each M3 and M5
}

interface TimedLine {
  flat: number[]
  layer: number // index in result.layers
  travelStart: number // s
  drawStart: number // s, pen down and dwell done
  end: number // s, last point reached
  cum: Float64Array // length from the start to each point, mm
  feed: number // mm/s, the layer's or the profile's
}

interface Chunk {
  layer: number
  first: number // index of the first line
  last: number // index of the last line
  path: Path2D
}

export interface Timeline {
  lines: TimedLine[]
  chunks: Chunk[]
  total: number // s, back home included
  home: { x: number; y: number }
}

const CHUNK = 200 // lines per prebuilt path

export function buildTimeline(result: ProcessResult, timing: Timing): Timeline {
  const home = { x: 0, y: result.sheet[1] }
  const travel = timing.travel / 60
  const lines: TimedLine[] = []
  const chunks: Chunk[] = []
  let pen = home
  let t = 0
  result.layers.forEach((layer, li) => {
    const feed = (layer.feed ?? timing.feed) / 60
    for (const flat of layer.lines) {
      const travelStart = t
      t += Math.hypot(flat[0] - pen.x, flat[1] - pen.y) / travel + timing.dwell
      const drawStart = t
      const cum = new Float64Array(flat.length / 2)
      for (let i = 1; i < cum.length; i++) {
        cum[i] = cum[i - 1] + Math.hypot(flat[2 * i] - flat[2 * i - 2], flat[2 * i + 1] - flat[2 * i - 1])
      }
      t += cum[cum.length - 1] / feed
      lines.push({ flat, layer: li, travelStart, drawStart, end: t, cum, feed })
      t += timing.dwell
      pen = { x: flat[flat.length - 2], y: flat[flat.length - 1] }
      const last = chunks[chunks.length - 1]
      const index = lines.length - 1
      if (!last || last.layer !== li || index - last.first >= CHUNK) {
        chunks.push({ layer: li, first: index, last: index, path: new Path2D() })
      }
      const chunk = chunks[chunks.length - 1]
      chunk.last = index
      addLine(chunk.path, flat)
    }
  })
  t += Math.hypot(home.x - pen.x, home.y - pen.y) / travel
  return { lines, chunks, total: t, home }
}

function addLine(path: Path2D, flat: number[], upTo = flat.length) {
  path.moveTo(flat[0], flat[1])
  for (let i = 2; i < upTo; i += 2) path.lineTo(flat[i], flat[i + 1])
}

/** Index of the first line still being drawn, or not started, at time t. */
function current(lines: TimedLine[], t: number): number {
  let lo = 0
  let hi = lines.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (lines[mid].end <= t) lo = mid + 1
    else hi = mid
  }
  return lo
}

/** Draws what the plotter has drawn at time t, and the pen; `color` gives each layer's colour. */
export function drawAt(
  ctx: CanvasRenderingContext2D,
  tl: Timeline,
  t: number,
  color: (layer: number) => string,
  px: number,
) {
  const j = current(tl.lines, t)
  for (const chunk of tl.chunks) {
    if (chunk.first >= j) break
    ctx.strokeStyle = color(chunk.layer)
    if (chunk.last < j) {
      ctx.stroke(chunk.path)
      continue
    }
    const partial = new Path2D()
    for (let i = chunk.first; i < j; i++) addLine(partial, tl.lines[i].flat)
    ctx.stroke(partial)
  }
  let pen = tl.home
  let down = false
  const line = tl.lines[j]
  if (line && t >= line.drawStart) {
    // drawing line j: up to the distance covered since the pen went down
    const dist = (t - line.drawStart) * line.feed
    let k = 1
    while (k < line.cum.length - 1 && line.cum[k] < dist) k++
    const f = Math.min(1, (dist - line.cum[k - 1]) / (line.cum[k] - line.cum[k - 1] || 1))
    const x = line.flat[2 * k - 2] + (line.flat[2 * k] - line.flat[2 * k - 2]) * f
    const y = line.flat[2 * k - 1] + (line.flat[2 * k + 1] - line.flat[2 * k - 1]) * f
    const path = new Path2D()
    addLine(path, line.flat, 2 * k)
    path.lineTo(x, y)
    ctx.strokeStyle = color(line.layer)
    ctx.stroke(path)
    pen = { x, y }
    down = true
  } else {
    // travelling to line j (or home after the last line), pen up
    const prev = tl.lines[j - 1]
    const from = prev ? { x: prev.flat[prev.flat.length - 2], y: prev.flat[prev.flat.length - 1] } : tl.home
    const to = line ? { x: line.flat[0], y: line.flat[1] } : tl.home
    const start = prev ? prev.end : 0
    const stop = line ? line.drawStart : tl.total
    const f = stop > start ? Math.min(1, (t - start) / (stop - start)) : 1
    pen = { x: from.x + (to.x - from.x) * f, y: from.y + (to.y - from.y) * f }
  }
  ctx.beginPath()
  ctx.arc(pen.x, pen.y, 4 * px, 0, Math.PI * 2)
  if (down) {
    ctx.fillStyle = '#e63946'
    ctx.fill()
  } else {
    ctx.strokeStyle = '#e63946'
    ctx.lineWidth = 1.5 * px
    ctx.stroke()
  }
}
