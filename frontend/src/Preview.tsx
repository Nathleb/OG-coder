// Sheet preview on a canvas (APE-1 to APE-3, NET-5): zoom, pan, scale 1, layers, travel moves;
// animated simulation (APE-4) and PNG of the sheet (EXP-4). Its buttons live in the toolbar of
// the work area, which drives it through `handle` and the move and simulate props.
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type ReactNode, type Ref } from 'react'
import type { ImageView, Pen, ProcessResult } from './api'

import { clock, LAYER_COLORS, lineLength, SHORT_OVERLAY, SMALL_LINE_MM } from './geometry'
import { buildTimeline, drawAt, type Timeline, type Timing } from './simulation'
import type { Brush } from './retouch'
import { thumbnailSource } from './thumbnail'
import { editsText } from './useShortcuts'

const CSS_PX_PER_MM = 96 / 25.4 // scale 1 assumes the browser's 96 px per inch
const PNG_PX_PER_MM = 10 // EXP-4: about 250 dpi
const PNG_MAX_SIDE = 8000 // px, below every browser's canvas limit
const SPEEDS = [1, 10, 60, 300]

export interface PreviewOptions {
  visible: Record<number, boolean>
  penWidth: number // the width of a layer whose pen sets none
  pens?: Record<number, Pen> // STY-2: colour and tip width, by layer id
  showTravel: boolean
  showSmall: boolean
  showRemoved: boolean
  imageOpacity: number // APE-1: source image under the lines, 0 hides it
  imageOnly: boolean // APE-7: the preprocessed image step, without lines
  originalImage: boolean // PRE-6: show the imported image instead of the processed one
}

/** What the toolbar of the work area asks of the preview. */
export interface PreviewHandle {
  fit: () => void
  scaleOne: () => void
  savePng: () => void
}

/** The drawing alone, for the thumbnail and the PNG: no helper overlays. */
function clean(options: PreviewOptions): PreviewOptions {
  return { ...options, showSmall: false, showTravel: false, showRemoved: false }
}

/** Zoom and pan: the scale and the point of the sheet at the centre of the canvas. Two previews
 * side by side share it (APE-5), whatever their sizes. */
export interface View {
  scale: number // CSS px per mm
  cx: number // mm, page space
  cy: number
}

/** Where the sheet lies on the canvas: its origin in CSS px and the scale. */
interface Screen {
  scale: number
  x: number
  y: number
}

function addLine(path: Path2D, flat: number[]) {
  path.moveTo(flat[0], flat[1])
  for (let i = 2; i < flat.length; i += 2) path.lineTo(flat[i], flat[i + 1])
}

function buildPaths(result: ProcessResult) {
  const layers = new Map<number, Path2D>()
  const small = new Map<number, Path2D>()
  const removed = new Path2D()
  const joined = new Path2D()
  for (const layer of result.joined) for (const flat of layer.lines) addLine(joined, flat)
  const travel = new Map<number, Path2D>()
  const home = { x: 0, y: result.sheet[1] }
  let pen = home
  for (const layer of result.layers) {
    const path = new Path2D()
    const smallPath = new Path2D()
    const travelPath = new Path2D()
    for (const flat of layer.lines) {
      addLine(path, flat)
      if (lineLength(flat) < SMALL_LINE_MM) addLine(smallPath, flat)
      travelPath.moveTo(pen.x, pen.y)
      travelPath.lineTo(flat[0], flat[1])
      pen = { x: flat[flat.length - 2], y: flat[flat.length - 1] }
    }
    layers.set(layer.id, path)
    small.set(layer.id, smallPath)
    travel.set(layer.id, travelPath)
  }
  const back = new Path2D()
  back.moveTo(pen.x, pen.y)
  back.lineTo(home.x, home.y)
  for (const layer of result.removed) for (const flat of layer.lines) addLine(removed, flat)
  return { layers, small, removed, joined, travel, back }
}

/** One picture of the sheet: an image lies under several couches when they share it. */
function distinct(images: ImageView[]): ImageView[] {
  const seen = new Set<string>()
  return images.filter((im) => {
    const key = `${im.url}|${im.rect.map((v) => v.toFixed(3)).join()}|${im.angle.toFixed(5)}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

/** A point of the sheet in an image on it, as fractions of its width and height (before it
 * turned), or null outside it. */
function imageAt(view: ImageView, x: number, y: number): { u: number; v: number } | null {
  const [ix0, iy0, ix1, iy1] = view.rect
  const a = -view.angle
  const ox = (ix0 + ix1) / 2
  const oy = (iy0 + iy1) / 2
  const ux = ox + (x - ox) * Math.cos(a) - (y - oy) * Math.sin(a)
  const uy = oy + (x - ox) * Math.sin(a) + (y - oy) * Math.cos(a)
  const u = (ux - ix0) / (ix1 - ix0)
  const v = (uy - iy0) / (iy1 - iy0)
  return u >= 0 && v >= 0 && u < 1 && v < 1 ? { u, v } : null
}

/** Loads images; the previous ones stay until the next are all ready. The list returned is
 * the same one between two loads. */
function useImages(urls: string[]): (HTMLImageElement | null)[] {
  const [loaded, setLoaded] = useState<(HTMLImageElement | null)[]>([])
  const key = urls.join('\n')
  useEffect(() => {
    let stop = false
    void Promise.all(
      (key ? key.split('\n') : []).map(async (url) => {
        const img = new Image()
        img.src = url
        // one that expired: the next result brings another
        return img.decode().then(() => img, () => null)
      }),
    ).then((next) => {
      if (!stop) setLoaded(next)
    })
    return () => {
      stop = true
    }
  }, [key])
  return loaded
}

/** Pixels of an image, read once, for the pipette. */
function pixels(img: HTMLImageElement | null): ImageData | null {
  if (!img) return null
  const canvas = document.createElement('canvas')
  canvas.width = img.naturalWidth
  canvas.height = img.naturalHeight
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx) return null
  ctx.drawImage(img, 0, 0)
  return ctx.getImageData(0, 0, canvas.width, canvas.height)
}

type Paths = ReturnType<typeof buildPaths>

/** CMP-8: the lines of a couche being dragged, by output layer, and how far it has moved. */
interface Ghost {
  uid: string
  paths: Map<number, Path2D>
  dx: number // mm, page space
  dy: number
}

function ghostPaths(result: ProcessResult, uid: string | null | undefined): Map<number, Path2D> | null {
  // no couches in the result: the sketch alone, whose one couche is the whole drawing
  if (!uid || !result.couches?.length) return null
  const ghost = result.couches.find((c) => c.uid === uid) // none: a hidden couche
  const paths = new Map<number, Path2D>()
  for (const layer of ghost?.layers ?? []) {
    const path = new Path2D()
    for (const flat of layer.lines) addLine(path, flat)
    paths.set(layer.id, path)
  }
  return paths
}

/** A shift on the sheet (page space, Y down) as a shift of the composition before its
 * placement scales and turns it: mm rightwards and upwards. */
function unplaced(result: ProcessResult, dx: number, dy: number): [number, number] {
  const [a, b] = result.scale ?? [1, 0]
  const n = a * a + b * b || 1
  const x = (dx * a + dy * b) / n
  const y = (dy * a - dx * b) / n
  return [Math.round(x * 10) / 10, Math.round(-y * 10) / 10]
}

interface Scene {
  result: ProcessResult
  paths: Paths
  options: PreviewOptions
  images: { view: ImageView; bitmap: HTMLImageElement | null }[] // the lowest first
  shift: { dx: number; dy: number } | null
  ghost?: Ghost | null
  px: number // one screen pixel in mm
  sim: { timeline: Timeline; t: number } | null
  zone?: { view: ImageView; bitmap: HTMLImageElement } | null // laid over its image
}

function layerColor(result: ProcessResult, i: number, options: PreviewOptions): string {
  const layer = result.layers[i]
  return (layer && options.pens?.[layer.id]?.color) || (layer?.color ?? LAYER_COLORS[i % LAYER_COLORS.length])
}

/** STY-2: the tip width of a layer's pen, in mm. */
function layerWidth(id: number, options: PreviewOptions): number {
  return options.pens?.[id]?.width || options.penWidth
}

/** The white sheet and its edge, in mm. */
function drawPaper(ctx: CanvasRenderingContext2D, sheet: [number, number], px: number) {
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, sheet[0], sheet[1])
  ctx.lineWidth = px
  ctx.strokeStyle = '#888'
  ctx.strokeRect(0, 0, sheet[0], sheet[1])
}

/** What lies on the sheet, in mm (the transform is set by the caller), without moving it:
 * `rest` is everything but the couche dragged (faded while one is), `ghost` that couche alone,
 * its image and zone included. In the simulation, `rest` is what is still to draw. */
function drawContent(ctx: CanvasRenderingContext2D, scene: Scene, part: 'rest' | 'ghost') {
  const { result, paths, options, images, ghost, px, sim, zone } = scene
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  const mine = (couche: string) => (ghost?.uid === couche) === (part === 'ghost')
  const opacity = options.imageOnly ? 1 : options.imageOpacity
  for (const { view, bitmap } of opacity > 0 ? images : []) {
    if (!bitmap || !mine(view.couche)) continue
    // PLA-1: an image turns with its lines, about the centre of its rect
    const [ix0, iy0, ix1, iy1] = view.rect
    ctx.save()
    ctx.globalAlpha = opacity
    ctx.translate((ix0 + ix1) / 2, (iy0 + iy1) / 2)
    if (view.angle) ctx.rotate(view.angle)
    ctx.drawImage(bitmap, -(ix1 - ix0) / 2, -(iy1 - iy0) / 2, ix1 - ix0, iy1 - iy0)
    ctx.restore()
  }
  if (zone && mine(zone.view.couche)) {
    const [ix0, iy0, ix1, iy1] = zone.view.rect
    ctx.save()
    ctx.imageSmoothingEnabled = false
    ctx.translate((ix0 + ix1) / 2, (iy0 + iy1) / 2)
    if (zone.view.angle) ctx.rotate(zone.view.angle)
    ctx.drawImage(zone.bitmap, -(ix1 - ix0) / 2, -(iy1 - iy0) / 2, ix1 - ix0, iy1 - iy0)
    ctx.restore()
  }
  if (options.imageOnly) return
  if (part === 'ghost') {
    for (const [id, path] of ghost?.paths ?? []) {
      if (options.visible[id] === false) continue
      const i = result.layers.findIndex((la) => la.id === id)
      ctx.strokeStyle = i >= 0 ? layerColor(result, i, options) : options.pens?.[id]?.color || LAYER_COLORS[0]
      ctx.lineWidth = layerWidth(id, options)
      ctx.stroke(path)
    }
    return
  }
  if (sim) {
    // APE-4: what is still to draw in light grey; what the plotter has drawn goes over it
    ctx.lineWidth = options.penWidth
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.12)'
    for (const layer of result.layers) ctx.stroke(paths.layers.get(layer.id)!)
    return
  }
  if (options.showRemoved) {
    ctx.strokeStyle = 'rgba(255, 140, 0, 0.8)'
    ctx.lineWidth = Math.max(options.penWidth, 2 * px)
    ctx.stroke(paths.removed)
  }
  // CMP-8: while a couche is dragged, the rest of the drawing fades and its lines move
  if (ghost) ctx.globalAlpha = 0.25
  result.layers.forEach((layer, i) => {
    if (options.visible[layer.id] === false) return
    ctx.strokeStyle = layerColor(result, i, options)
    ctx.lineWidth = layerWidth(layer.id, options)
    ctx.stroke(paths.layers.get(layer.id)!)
  })
  ctx.globalAlpha = 1
  if (options.showRemoved) {
    ctx.strokeStyle = 'rgba(20, 170, 90, 0.9)'
    ctx.lineWidth = Math.max(options.penWidth * 1.5, 2 * px)
    ctx.stroke(paths.joined)
  }
  if (options.showSmall) {
    // a dashed magenta halo around each short trace, the trace itself kept visible inside
    ctx.strokeStyle = SHORT_OVERLAY
    ctx.lineWidth = options.penWidth + 6 * px
    ctx.setLineDash([3 * px, 2 * px])
    for (const layer of result.layers) {
      if (options.visible[layer.id] !== false) ctx.stroke(paths.small.get(layer.id)!)
    }
    ctx.setLineDash([])
    ctx.lineWidth = Math.max(options.penWidth, 1.5 * px)
    result.layers.forEach((layer, i) => {
      if (options.visible[layer.id] === false) return
      ctx.strokeStyle = layerColor(result, i, options)
      ctx.stroke(paths.small.get(layer.id)!)
    })
  }
  if (options.showTravel) {
    ctx.strokeStyle = 'rgba(0, 120, 255, 0.55)'
    ctx.lineWidth = px
    ctx.setLineDash([4 * px, 3 * px])
    for (const layer of result.layers) {
      if (options.visible[layer.id] !== false) ctx.stroke(paths.travel.get(layer.id)!)
    }
    ctx.stroke(paths.back)
    ctx.setLineDash([])
  }
}

/** The whole sheet at rest, for the thumbnail and the PNG. */
function drawScene(ctx: CanvasRenderingContext2D, scene: Scene) {
  drawPaper(ctx, scene.result.sheet, scene.px)
  drawContent(ctx, scene, 'rest')
}

/** A part of the drawing drawn once ahead, for a view, so that moving the view or the part
 * only lays the picture again: retracing a dense drawing takes a long time. */
interface Layer {
  canvas: HTMLCanvasElement
  screen: Screen // the view it was drawn for
  inputs: unknown[] // what it was drawn from, compared one by one
}

const AHEAD = 0.25 // drawn past each side of the canvas, as a share of it: a pan shows it at once
const SETTLE_MS = 150 // the view still this long: the part is drawn again, sharp, for it
const sameInputs = (a: unknown[], b: unknown[]) => a.length === b.length && a.every((v, i) => v === b[i])

/** The part drawn for the view `screen` on a canvas of `size` CSS px. */
function drawLayer(
  layer: Layer | null,
  size: { w: number; h: number },
  dpr: number,
  screen: Screen,
  inputs: unknown[],
  draw: (ctx: CanvasRenderingContext2D) => void,
): Layer {
  const canvas = layer?.canvas ?? document.createElement('canvas')
  const w = Math.round(size.w * (1 + 2 * AHEAD) * dpr)
  const h = Math.round(size.h * (1 + 2 * AHEAD) * dpr)
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w
    canvas.height = h
  }
  const ctx = canvas.getContext('2d')!
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.clearRect(0, 0, w, h)
  const { scale, x, y } = screen
  ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * (x + AHEAD * size.w), dpr * (y + AHEAD * size.h))
  draw(ctx)
  return { canvas, screen, inputs }
}

/** Lays a part on the canvas for the view `now`, moved by (dx, dy) mm; whether it shows that
 * view as sharp as drawing it would (same scale, the canvas covered). */
function layLayer(
  ctx: CanvasRenderingContext2D,
  layer: Layer,
  size: { w: number; h: number },
  dpr: number,
  now: Screen,
  dx = 0,
  dy = 0,
): boolean {
  const k = now.scale / layer.screen.scale
  const x = now.x - (layer.screen.x + AHEAD * size.w) * k + dx * now.scale
  const y = now.y - (layer.screen.y + AHEAD * size.h) * k + dy * now.scale
  const w = (layer.canvas.width / dpr) * k
  const h = (layer.canvas.height / dpr) * k
  ctx.drawImage(layer.canvas, x * dpr, y * dpr, w * dpr, h * dpr)
  return Math.abs(k - 1) < 1e-9 && x <= 0.5 && y <= 0.5 && x + w >= size.w - 0.5 && y + h >= size.h - 0.5
}

const MAX_POINTS = 20_000 // numbers of one gesture, below what the server takes

/** CMP-10: a gesture over the drawing until the computation shows what it did. */
function Gesture({ brush, points, px, live = false }: { brush: Brush; points: number[]; px: number; live?: boolean }) {
  const pairs: string[] = []
  for (let i = 0; i < points.length; i += 2) pairs.push(`${points[i]} ${points[i + 1]}`)
  // a click alone: a segment of no length, which the round caps make a dot
  const d = `M${pairs.join('L')}${pairs.length === 1 ? `L${pairs[0]}` : ''}${brush.tool === 'lasso' ? 'Z' : ''}`
  const width = brush.tool === 'draw' ? Math.max(0.3, px) : brush.tool === 'lasso' ? 1.2 * px : brush.size
  return <path className={`gesture ${brush.tool}${live ? ' live' : ''}`} d={d} strokeWidth={width} />
}

interface Pending {
  result: ProcessResult // the shift only applies until the next result arrives
  dx: number
  dy: number
  couche?: string // CMP-8: the couche dragged; none: the whole drawing
}

export function Preview({
  result,
  options,
  onMove,
  timing,
  header,
  view: sharedView,
  onView,
  role = 'current',
  fileName = 'apercu',
  handle,
  moveMode = false,
  couche,
  onMoveCouche,
  moveCouche = false,
  simulate = false,
  onSimulateEnd,
  theme,
  brush = null,
  onStroke,
  settled = 0,
  zone = null,
  pick = null,
  onPick,
}: {
  result: ProcessResult
  options: PreviewOptions
  onMove?: (dx: number, dy: number) => void // mm, machine axes (Y up); absent: read-only
  timing?: Timing // APE-4: speeds of the machine profile
  header?: ReactNode // a bar above the canvas, in the side by side comparison
  view?: View | null // APE-5: zoom and pan shared with another preview; null fits the sheet
  onView?: (v: View | null) => void // given: the view is the caller's
  role?: 'current' | 'snapshot' // the thumbnails capture the current preview
  fileName?: string // EXP-4: stem of the PNG
  handle?: Ref<PreviewHandle>
  moveMode?: boolean // dragging moves the drawing on the sheet
  couche?: string | null // CMP-8: the selected couche, which Alt + drag moves
  onMoveCouche?: (uid: string, dx: number, dy: number) => void // mm of the composition, Y up
  moveCouche?: boolean // dragging moves the selected couche
  simulate?: boolean // APE-4: the simulation runs while true
  onSimulateEnd?: () => void // the simulation bar was closed
  brush?: Brush | null // CMP-10: the retouching tool in hand
  onStroke?: (points: number[]) => void // a gesture on the sheet, mm of the page
  settled?: number // when the settings of this result were sent: the gestures it already shows
  zone?: { couche: string; url: string } | null // GEN-4, GEN-12: a couche's zone over its image
  pick?: string | null // the couche whose image the pipette is over
  onPick?: (u: number, v: number) => void // a click with the pipette, fractions of the image
  theme?: string // redraws the table colour when the theme changes
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 800, h: 600 })
  const [ownView, setOwnView] = useState<View | null>(null)
  const view = onView ? (sharedView ?? null) : ownView
  const setView = onView ?? setOwnView
  const drag = useRef<{ x: number; y: number; move: 'sheet' | 'couche' | null } | null>(null)
  const [pending, setPending] = useState<Pending | null>(null)
  const held = pending?.result === result ? pending : null
  const paths = useMemo(() => buildPaths(result), [result])
  const ghostOf = useMemo(() => ghostPaths(result, held?.couche), [result, held?.couche])
  // a couche without lines of its own in the result (the sketch alone) moves like the drawing
  const ghost = useMemo(
    () => (held?.couche && ghostOf ? { uid: held.couche, paths: ghostOf, dx: held.dx, dy: held.dy } : null),
    [held, ghostOf],
  )
  const shift = held && !ghost ? held : null
  const views = useMemo(() => distinct(result.images), [result])
  const processed = useImages(views.map((v) => v.url))
  const original = useImages(options.originalImage ? views.map((v) => v.original_url) : [])
  const images = useMemo(
    () => views.map((view, i) => ({ view, bitmap: original[i] ?? processed[i] ?? null })),
    [views, processed, original],
  )
  const zoneView = zone ? result.images.find((v) => v.couche === zone.couche) : undefined
  const [zoneBitmap] = useImages(zone && zoneView ? [zone.url] : [])
  const zoneScene = useMemo(
    () => (zoneView && zoneBitmap ? { view: zoneView, bitmap: zoneBitmap } : null),
    [zoneView, zoneBitmap],
  )
  const top = processed[views.length - 1] ?? null
  const grey = useMemo(() => pixels(top), [top])
  const [probe, setProbe] = useState<number | null>(null)
  const [sheetW, sheetH] = result.sheet
  // APE-4: the simulation restarts from the beginning each time it is turned on
  const [simState, setSim] = useState({ t: 0, playing: true, speed: 60 })
  const [simWas, setSimWas] = useState(simulate)
  if (simulate !== simWas) {
    setSimWas(simulate)
    if (simulate) setSim((s) => ({ ...s, t: 0, playing: true }))
  }
  const sim = simulate ? simState : null
  const simOn = sim !== null
  const timeline = useMemo(() => (simOn && timing ? buildTimeline(result, timing) : null), [simOn, timing, result])
  const playing = sim?.playing ?? false

  // APE-4: the clock moves at `speed` times the real time while playing
  useEffect(() => {
    if (!playing || !timeline) return
    let last = performance.now()
    let raf = 0
    const step = (now: number) => {
      const dt = (now - last) / 1000
      last = now
      setSim((s) => {
        const t = Math.min(timeline.total, s.t + dt * s.speed)
        return { ...s, t, playing: t < timeline.total }
      })
      raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [playing, timeline])

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => {
      setSize({ w: entry.contentRect.width, h: entry.contentRect.height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const shown: View = useMemo(
    () => view ?? { scale: Math.min(size.w / sheetW, size.h / sheetH) * 0.94, cx: sheetW / 2, cy: sheetH / 2 },
    [view, size, sheetW, sheetH],
  )
  const current: Screen = useMemo(
    () => ({ scale: shown.scale, x: size.w / 2 - shown.cx * shown.scale, y: size.h / 2 - shown.cy * shown.scale }),
    [shown, size],
  )
  /** The view that puts the sheet origin at (x, y) CSS px with this scale. */
  const viewOf = (scale: number, x: number, y: number): View => ({
    scale,
    cx: (size.w / 2 - x) / scale,
    cy: (size.h / 2 - y) / scale,
  })

  // CMP-10: the gesture in progress and those the result does not show yet
  const [stroke, setStroke] = useState<number[] | null>(null)
  const [strokes, setStrokes] = useState<{ at: number; brush: Brush; points: number[] }[]>([])
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null) // mm
  const [space, setSpace] = useState(false) // held: the brush lets the view move
  const brushOn = brush !== null
  useEffect(() => {
    if (!brushOn) return
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== 'Space' || editsText(e.target)) return
      e.preventDefault()
      setSpace(e.type === 'keydown')
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('keyup', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('keyup', onKey)
    }
  }, [brushOn])
  const shownStrokes = strokes.filter((s) => s.at > settled)
  const mmAt = (e: { clientX: number; clientY: number }) => {
    const rect = canvasRef.current!.getBoundingClientRect()
    return { x: (e.clientX - rect.left - current.x) / current.scale, y: (e.clientY - rect.top - current.y) / current.scale }
  }
  const round = (v: number) => Math.round(v * 1000) / 1000

  const scaleOne = () => setView({ ...shown, scale: CSS_PX_PER_MM })

  // the parts drawn ahead: everything but a couche dragged, and that couche
  const rest = useRef<Layer | null>(null)
  const moving = useRef<Layer | null>(null)
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = window.devicePixelRatio || 1
    const w = Math.round(size.w * dpr)
    const h = Math.round(size.h * dpr)
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
    }
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const simOnly = Boolean(timeline && sim)
    const scene: Scene = {
      result,
      paths,
      options,
      images,
      shift: null,
      ghost,
      px: 1 / current.scale,
      sim: simOnly && timeline ? { timeline, t: 0 } : null,
      zone: zoneScene,
    }
    const restInputs = [result, paths, options, images, ghost?.uid, ghost?.paths, zoneScene, simOnly, size.w, size.h, dpr]
    const ghostInputs = [result, options, images, ghost?.uid, ghost?.paths, zoneScene, size.w, size.h, dpr]
    // a part moved by (dx, dy) mm is drawn for the view where it lies once moved
    const at = (now: Screen, dx = 0, dy = 0): Screen => ({ ...now, x: now.x + dx * now.scale, y: now.y + dy * now.scale })
    const draw = (now: Screen, sharp: boolean): boolean => {
      // drawn again when what it shows changes, or sharp for the view once it is still
      const forView = { ...scene, px: 1 / now.scale }
      if (!rest.current || !sameInputs(rest.current.inputs, restInputs) || sharp) {
        const where = at(now, shift?.dx, shift?.dy)
        rest.current = drawLayer(rest.current, size, dpr, where, restInputs, (c) => drawContent(c, forView, 'rest'))
      }
      if (ghost && (!moving.current || !sameInputs(moving.current.inputs, ghostInputs) || sharp)) {
        const where = at(now, ghost.dx, ghost.dy)
        moving.current = drawLayer(moving.current, size, dpr, where, ghostInputs, (c) => drawContent(c, forView, 'ghost'))
      }
      if (!ghost) moving.current = null
      const { scale, x, y } = now
      const px = 1 / scale // one CSS pixel in mm
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.fillStyle = getComputedStyle(canvas).getPropertyValue('--canvas-bg') || '#d9d9d9'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * x, dpr * y)
      // the sheet lifts off the table a little
      ctx.save()
      ctx.shadowColor = 'rgba(0, 0, 0, 0.22)'
      ctx.shadowBlur = 16 * dpr
      ctx.shadowOffsetY = 3 * dpr
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, sheetW, sheetH)
      ctx.restore()
      drawPaper(ctx, result.sheet, px)
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      let exact = layLayer(ctx, rest.current, size, dpr, now, shift?.dx, shift?.dy)
      if (ghost && moving.current) exact = layLayer(ctx, moving.current, size, dpr, now, ghost.dx, ghost.dy) && exact
      ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * x, dpr * y)
      if (timeline && sim) {
        ctx.save()
        if (shift) ctx.translate(shift.dx, shift.dy)
        ctx.lineCap = 'round'
        ctx.lineJoin = 'round'
        ctx.lineWidth = options.penWidth
        drawAt(ctx, timeline, sim.t, (i) => layerColor(result, i, options), px)
        ctx.restore()
      }
      // machine origin, bottom-left corner
      ctx.fillStyle = '#e63946'
      ctx.beginPath()
      ctx.arc(0, sheetH, 3 * px, 0, Math.PI * 2)
      ctx.fill()
      return exact
    }
    if (draw(current, false)) return
    // moved or zoomed: the picture laid again stands in until the view is still
    const timer = window.setTimeout(() => draw(current, true), SETTLE_MS)
    return () => window.clearTimeout(timer)
  }, [current, size, paths, options, result, sheetW, sheetH, shift, ghost, images, timeline, sim, theme, zoneScene])

  // PRJ-5: the thumbnail of a saved project is the whole sheet, whatever the zoom
  useEffect(() => {
    if (role !== 'current') return
    const draw = (width: number) => {
      const k = width / sheetW
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(sheetW * k)
      canvas.height = Math.round(sheetH * k)
      const ctx = canvas.getContext('2d')
      if (!ctx) return null
      ctx.setTransform(k, 0, 0, k, 0, 0)
      drawScene(ctx, { result, paths, options: clean(options), images, shift: null, px: 1 / k, sim: null })
      return canvas
    }
    thumbnailSource.draw = draw
    return () => {
      if (thumbnailSource.draw === draw) thumbnailSource.draw = null
    }
  }, [role, result, paths, options, images, sheetW, sheetH])

  // EXP-4: the whole sheet as it is shown, at about 250 dpi
  const savePng = () => {
    const k = Math.min(PNG_PX_PER_MM, PNG_MAX_SIDE / Math.max(sheetW, sheetH))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(sheetW * k)
    canvas.height = Math.round(sheetH * k)
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(k, 0, 0, k, 0, 0)
    drawScene(ctx, { result, paths, options: clean(options), images, shift: null, px: 1 / k, sim: null })
    canvas.toBlob((blob) => {
      if (!blob) return
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${fileName}_apercu.png`
      a.click()
      URL.revokeObjectURL(url)
    }, 'image/png')
  }

  useImperativeHandle(handle, () => ({ fit: () => setView(null), scaleOne, savePng }))

  const onWheel = (e: React.WheelEvent) => {
    const rect = canvasRef.current!.getBoundingClientRect()
    const cx = e.clientX - rect.left
    const cy = e.clientY - rect.top
    const factor = Math.exp(-e.deltaY * 0.0015)
    const scale = Math.min(Math.max(current.scale * factor, 0.2), 400)
    const k = scale / current.scale
    setView(viewOf(scale, cx - (cx - current.x) * k, cy - (cy - current.y) * k))
  }
  const onPointerDown = (e: React.PointerEvent) => {
    if (pick && e.button === 0 && !space) {
      // GEN-4, GEN-12: the pipette takes the grey or colour of the couche's image there
      const p = mmAt(e)
      const under = result.images.find((v) => v.couche === pick)
      const at = under && imageAt(under, p.x - (shift?.dx ?? 0), p.y - (shift?.dy ?? 0))
      if (at) onPick?.(at.u, at.v)
      return
    }
    if (brush && e.button === 0 && !space) {
      const p = mmAt(e)
      setStroke([round(p.x), round(p.y)])
      ;(e.target as Element).setPointerCapture(e.pointerId)
      return
    }
    if (e.button === 1) e.preventDefault()
    const sheet = !brush && Boolean(onMove) && (moveMode || e.shiftKey)
    const layer = !brush && Boolean(onMoveCouche && couche) && (moveCouche || e.altKey)
    drag.current = { x: e.clientX, y: e.clientY, move: layer && !e.shiftKey ? 'couche' : sheet ? 'sheet' : null }
    ;(e.target as Element).setPointerCapture(e.pointerId)
  }
  // PRE-5: grey of the uppermost processed image under the pointer
  const probeAt = (e: React.PointerEvent) => {
    const under = views[views.length - 1]
    if (!grey || !under) return setProbe(null)
    const rect = canvasRef.current!.getBoundingClientRect()
    const x = (e.clientX - rect.left - current.x) / current.scale - (shift?.dx ?? 0)
    const y = (e.clientY - rect.top - current.y) / current.scale - (shift?.dy ?? 0)
    const at = imageAt(under, x, y)
    if (!at) return setProbe(null)
    const px = Math.floor(at.u * grey.width)
    const py = Math.floor(at.v * grey.height)
    setProbe(grey.data[(py * grey.width + px) * 4] / 255)
  }

  const onPointerMove = (e: React.PointerEvent) => {
    probeAt(e)
    if (brush) setPointer(mmAt(e))
    if (stroke) {
      // every position the pointer went through, the ones too close to each other left out
      const events = e.nativeEvent.getCoalescedEvents?.() ?? []
      const step = Math.max(0.8 / current.scale, 0.05)
      const next = [...stroke]
      for (const ev of events.length ? events : [e]) {
        const p = mmAt(ev)
        const n = next.length
        if (n < MAX_POINTS && Math.hypot(p.x - next[n - 2], p.y - next[n - 1]) >= step) next.push(round(p.x), round(p.y))
      }
      if (next.length > stroke.length) setStroke(next)
      return
    }
    if (!drag.current) return
    const dx = e.clientX - drag.current.x
    const dy = e.clientY - drag.current.y
    drag.current = { ...drag.current, x: e.clientX, y: e.clientY }
    if (drag.current.move) {
      const which = drag.current.move === 'couche' ? (couche ?? undefined) : undefined
      const base = held && held.couche === which ? held : { dx: 0, dy: 0 }
      setPending({ result, dx: base.dx + dx / current.scale, dy: base.dy + dy / current.scale, couche: which })
    } else {
      setView(viewOf(current.scale, current.x + dx, current.y + dy))
    }
  }
  const onPointerUp = () => {
    if (stroke) {
      setStroke(null)
      if (brush && (brush.tool !== 'lasso' || stroke.length >= 6)) {
        setStrokes([...shownStrokes, { at: performance.now(), brush, points: stroke }])
        onStroke?.(stroke)
      }
      return
    }
    const move = drag.current?.move
    if (held && (held.dx || held.dy)) {
      if (move === 'sheet' && onMove && !held.couche) {
        onMove(Math.round(held.dx * 10) / 10, Math.round(-held.dy * 10) / 10)
      } else if (move === 'couche' && onMoveCouche && held.couche) {
        const [dx, dy] = unplaced(result, held.dx, held.dy)
        if (dx || dy) onMoveCouche(held.couche, dx, dy)
      }
    }
    drag.current = null
  }

  const rings = brush?.tool === 'erase' || brush?.tool === 'strokes'
  const cursor = pick
    ? 'copy'
    : brush
      ? space
        ? 'grab'
        : rings
          ? 'none'
          : 'crosshair'
      : moveMode || moveCouche
        ? 'move'
        : undefined

  return (
    <div className="preview" data-role={role}>
      {header && <div className="preview-toolbar preview-title">{header}</div>}
      {sim && timeline && (
        <div className="preview-toolbar sim-bar">
          <button
            onClick={() =>
              setSim((s) => ({ ...s, playing: !s.playing, t: !s.playing && s.t >= timeline.total ? 0 : s.t }))
            }
          >
            {sim.playing ? 'Pause' : 'Lecture'}
          </button>
          <input
            type="range"
            min={0}
            max={timeline.total}
            step={0.1}
            value={Math.min(sim.t, timeline.total)}
            onChange={(e) => setSim((s) => ({ ...s, t: Number(e.target.value) }))}
            aria-label="Temps de la simulation"
          />
          <span className="muted">
            {clock(Math.min(sim.t, timeline.total))} / {clock(timeline.total)}
          </span>
          <select
            value={sim.speed}
            onChange={(e) => setSim((s) => ({ ...s, speed: Number(e.target.value) }))}
            aria-label="Vitesse de la simulation"
          >
            {SPEEDS.map((v) => (
              <option key={v} value={v}>
                × {v}
              </option>
            ))}
          </select>
          <span className="spacer" />
          <button className="icon" onClick={() => onSimulateEnd?.()} title="Fermer la simulation" aria-label="Fermer la simulation">
            ✕
          </button>
        </div>
      )}
      <div ref={wrapRef} className="preview-canvas">
        <canvas
          ref={canvasRef}
          style={{ width: size.w, height: size.h, cursor }}
          onWheel={onWheel}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onPointerLeave={() => {
            setProbe(null)
            setPointer(null)
          }}
        />
        {(shownStrokes.length > 0 || brush) && (
          <svg className="retouch-overlay" width={size.w} height={size.h} aria-hidden="true">
            <g transform={`translate(${current.x} ${current.y}) scale(${current.scale})`}>
              {shownStrokes.map((s) => (
                <Gesture key={s.at} brush={s.brush} points={s.points} px={1 / current.scale} />
              ))}
              {brush && stroke && <Gesture brush={brush} points={stroke} px={1 / current.scale} live />}
              {brush && rings && pointer && !space && (
                <circle className="brush-ring" cx={pointer.x} cy={pointer.y} r={brush.size / 2} strokeWidth={1.2 / current.scale} />
              )}
            </g>
          </svg>
        )}
        <div className="preview-scale" aria-live="off">
          {Math.round((current.scale / CSS_PX_PER_MM) * 100)} % · feuille {sheetW} × {sheetH} mm
          {probe !== null && (
            <span className="probe" title="Gris de l'image traitée sous le pointeur">
              <span className="swatch" style={{ background: `rgb(${probe * 255}, ${probe * 255}, ${probe * 255})` }} />
              gris {Math.round(probe * 100)} %
            </span>
          )}
        </div>
      </div>
    </div>
  )
}
