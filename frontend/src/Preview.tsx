// Sheet preview on a canvas (APE-1 to APE-3, NET-5): zoom, pan, scale 1, layers, travel moves;
// animated simulation (APE-4) and PNG of the sheet (EXP-4).
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ProcessResult } from './api'

import { clock, LAYER_COLORS, lineLength, SMALL_LINE_MM } from './geometry'
import { buildTimeline, drawAt, type Timeline, type Timing } from './simulation'
import { thumbnailSource } from './thumbnail'

const CSS_PX_PER_MM = 96 / 25.4 // scale 1 assumes the browser's 96 px per inch
const PNG_PX_PER_MM = 10 // EXP-4: about 250 dpi
const PNG_MAX_SIDE = 8000 // px, below every browser's canvas limit
const SPEEDS = [1, 10, 60, 300]

export interface PreviewOptions {
  visible: Record<number, boolean>
  penWidth: number
  showTravel: boolean
  showSmall: boolean
  showRemoved: boolean
  imageOpacity: number // APE-1: source image under the lines, 0 hides it
  imageOnly: boolean // APE-7: the preprocessed image step, without lines
  originalImage: boolean // PRE-6: show the imported image instead of the processed one
}

interface View {
  scale: number // CSS px per mm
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

/** Loads an image; keeps the previous one on screen until the next is ready. */
function useImage(url: string | undefined): HTMLImageElement | null {
  const [loaded, setLoaded] = useState<{ url: string; img: HTMLImageElement } | null>(null)
  useEffect(() => {
    if (!url) return
    const img = new Image()
    img.onload = () => setLoaded({ url, img })
    img.src = url
    return () => {
      img.onload = null
    }
  }, [url])
  return url ? (loaded?.img ?? null) : null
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

interface Scene {
  result: ProcessResult
  paths: Paths
  options: PreviewOptions
  bitmap: HTMLImageElement | null
  shift: { dx: number; dy: number } | null
  px: number // one screen pixel in mm
  sim: { timeline: Timeline; t: number; feed: number } | null
}

function layerColor(result: ProcessResult, i: number): string {
  return result.layers[i]?.color ?? LAYER_COLORS[i % LAYER_COLORS.length]
}

/** Draws the sheet and its lines, in mm (the transform is set by the caller). */
function drawScene(ctx: CanvasRenderingContext2D, scene: Scene) {
  const { result, paths, options, bitmap, shift, px, sim } = scene
  const [sheetW, sheetH] = result.sheet
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, sheetW, sheetH)
  ctx.lineWidth = px
  ctx.strokeStyle = '#888'
  ctx.strokeRect(0, 0, sheetW, sheetH)
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  if (shift) ctx.translate(shift.dx, shift.dy)
  const opacity = options.imageOnly ? 1 : options.imageOpacity
  if (bitmap && result.image && opacity > 0) {
    const [ix0, iy0, ix1, iy1] = result.image.rect
    ctx.globalAlpha = opacity
    ctx.drawImage(bitmap, ix0, iy0, ix1 - ix0, iy1 - iy0)
    ctx.globalAlpha = 1
  }
  if (options.imageOnly) {
    if (shift) ctx.translate(-shift.dx, -shift.dy)
    return
  }
  if (sim) {
    // APE-4: what is still to draw in light grey, then what the plotter has drawn
    ctx.lineWidth = options.penWidth
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.12)'
    for (const layer of result.layers) ctx.stroke(paths.layers.get(layer.id)!)
    drawAt(ctx, sim.timeline, sim.t, sim.feed, (i) => layerColor(result, i), px)
    if (shift) ctx.translate(-shift.dx, -shift.dy)
    return
  }
  if (options.showRemoved) {
    ctx.strokeStyle = 'rgba(255, 140, 0, 0.8)'
    ctx.lineWidth = Math.max(options.penWidth, 2 * px)
    ctx.stroke(paths.removed)
  }
  result.layers.forEach((layer, i) => {
    if (options.visible[layer.id] === false) return
    ctx.strokeStyle = layerColor(result, i)
    ctx.lineWidth = options.penWidth
    ctx.stroke(paths.layers.get(layer.id)!)
  })
  if (options.showRemoved) {
    ctx.strokeStyle = 'rgba(20, 170, 90, 0.9)'
    ctx.lineWidth = Math.max(options.penWidth * 1.5, 2 * px)
    ctx.stroke(paths.joined)
  }
  if (options.showSmall) {
    ctx.strokeStyle = 'rgba(230, 0, 60, 0.9)'
    ctx.lineWidth = Math.max(options.penWidth * 2, 4 * px)
    for (const layer of result.layers) {
      if (options.visible[layer.id] !== false) ctx.stroke(paths.small.get(layer.id)!)
    }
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
  if (shift) ctx.translate(-shift.dx, -shift.dy)
}

interface Pending {
  result: ProcessResult // the shift only applies until the next result arrives
  dx: number
  dy: number
}

export function Preview({
  result,
  options,
  onMove,
  timing,
  title,
  role = 'current',
  fileName = 'apercu',
}: {
  result: ProcessResult
  options: PreviewOptions
  onMove?: (dx: number, dy: number) => void // mm, machine axes (Y up); absent: read-only
  timing?: Timing // APE-4: speeds of the machine profile
  title?: string // shown first in the toolbar, e.g. in the side by side comparison
  role?: 'current' | 'snapshot' // the thumbnails capture the current preview
  fileName?: string // EXP-4: stem of the PNG
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 800, h: 600 })
  const [view, setView] = useState<View | null>(null)
  const drag = useRef<{ x: number; y: number; move: boolean } | null>(null)
  const [moveMode, setMoveMode] = useState(false)
  const [pending, setPending] = useState<Pending | null>(null)
  const shift = pending?.result === result ? pending : null
  const paths = useMemo(() => buildPaths(result), [result])
  const processed = useImage(result.image?.url)
  const original = useImage(result.image?.original_url)
  const bitmap = options.originalImage ? (original ?? processed) : processed
  const grey = useMemo(() => pixels(processed), [processed])
  const [probe, setProbe] = useState<number | null>(null)
  const [sheetW, sheetH] = result.sheet
  const [sim, setSim] = useState<{ t: number; playing: boolean; speed: number } | null>(null)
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
        if (!s) return s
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

  const fitView = (): View => {
    const scale = Math.min(size.w / sheetW, size.h / sheetH) * 0.94
    return { scale, x: (size.w - sheetW * scale) / 2, y: (size.h - sheetH * scale) / 2 }
  }
  const current = view ?? fitView()

  const scaleOne = () => {
    const cx = size.w / 2
    const cy = size.h / 2
    const mx = (cx - current.x) / current.scale
    const my = (cy - current.y) / current.scale
    setView({ scale: CSS_PX_PER_MM, x: cx - mx * CSS_PX_PER_MM, y: cy - my * CSS_PX_PER_MM })
  }

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.round(size.w * dpr)
    canvas.height = Math.round(size.h * dpr)
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const { scale, x, y } = current
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.fillStyle = getComputedStyle(canvas).getPropertyValue('--canvas-bg') || '#d9d9d9'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * x, dpr * y)
    const px = 1 / scale // one CSS pixel in mm
    // the sheet lifts off the table a little
    ctx.save()
    ctx.shadowColor = 'rgba(0, 0, 0, 0.22)'
    ctx.shadowBlur = 16 * dpr
    ctx.shadowOffsetY = 3 * dpr
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, sheetW, sheetH)
    ctx.restore()
    const simScene = timeline && sim && timing ? { timeline, t: sim.t, feed: timing.feed } : null
    drawScene(ctx, { result, paths, options, bitmap, shift, px, sim: simScene })
    // machine origin, bottom-left corner
    ctx.fillStyle = '#e63946'
    ctx.beginPath()
    ctx.arc(0, sheetH, 3 * px, 0, Math.PI * 2)
    ctx.fill()
  }, [current, size, paths, options, result, sheetW, sheetH, shift, bitmap, timeline, sim, timing])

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
      drawScene(ctx, { result, paths, options, bitmap, shift: null, px: 1 / k, sim: null })
      return canvas
    }
    thumbnailSource.draw = draw
    return () => {
      if (thumbnailSource.draw === draw) thumbnailSource.draw = null
    }
  }, [role, result, paths, options, bitmap, sheetW, sheetH])

  // EXP-4: the whole sheet as it is shown, at about 250 dpi
  const savePng = () => {
    const k = Math.min(PNG_PX_PER_MM, PNG_MAX_SIDE / Math.max(sheetW, sheetH))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(sheetW * k)
    canvas.height = Math.round(sheetH * k)
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(k, 0, 0, k, 0, 0)
    drawScene(ctx, { result, paths, options, bitmap, shift: null, px: 1 / k, sim: null })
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

  const onWheel = (e: React.WheelEvent) => {
    const rect = canvasRef.current!.getBoundingClientRect()
    const cx = e.clientX - rect.left
    const cy = e.clientY - rect.top
    const factor = Math.exp(-e.deltaY * 0.0015)
    const scale = Math.min(Math.max(current.scale * factor, 0.2), 400)
    const k = scale / current.scale
    setView({ scale, x: cx - (cx - current.x) * k, y: cy - (cy - current.y) * k })
  }
  const onPointerDown = (e: React.PointerEvent) => {
    drag.current = { x: e.clientX, y: e.clientY, move: Boolean(onMove) && (moveMode || e.shiftKey) }
    ;(e.target as Element).setPointerCapture(e.pointerId)
  }
  // PRE-5: grey of the processed image under the pointer
  const probeAt = (e: React.PointerEvent) => {
    if (!grey || !result.image) return setProbe(null)
    const rect = canvasRef.current!.getBoundingClientRect()
    const x = (e.clientX - rect.left - current.x) / current.scale - (shift?.dx ?? 0)
    const y = (e.clientY - rect.top - current.y) / current.scale - (shift?.dy ?? 0)
    const [ix0, iy0, ix1, iy1] = result.image.rect
    const px = Math.floor(((x - ix0) / (ix1 - ix0)) * grey.width)
    const py = Math.floor(((y - iy0) / (iy1 - iy0)) * grey.height)
    if (px < 0 || py < 0 || px >= grey.width || py >= grey.height) return setProbe(null)
    setProbe(grey.data[(py * grey.width + px) * 4] / 255)
  }

  const onPointerMove = (e: React.PointerEvent) => {
    probeAt(e)
    if (!drag.current) return
    const dx = e.clientX - drag.current.x
    const dy = e.clientY - drag.current.y
    drag.current = { ...drag.current, x: e.clientX, y: e.clientY }
    if (drag.current.move) {
      const base = shift ?? { dx: 0, dy: 0 }
      setPending({ result, dx: base.dx + dx / current.scale, dy: base.dy + dy / current.scale })
    } else {
      setView({ ...current, x: current.x + dx, y: current.y + dy })
    }
  }
  const onPointerUp = () => {
    if (onMove && drag.current?.move && shift && (shift.dx || shift.dy)) {
      onMove(Math.round(shift.dx * 10) / 10, Math.round(-shift.dy * 10) / 10)
    }
    drag.current = null
  }

  return (
    <div className="preview" data-role={role}>
      <div className="preview-toolbar">
        {title && <strong>{title}</strong>}
        <button onClick={() => setView(null)}>Ajuster</button>
        <button onClick={scaleOne} title="1 mm à l'écran vaut 1 mm sur le papier (écran à 96 ppp)">
          Échelle 1
        </button>
        {onMove && (
          <button
            className={moveMode ? 'primary' : ''}
            onClick={() => setMoveMode((m) => !m)}
            title="Glisser pour déplacer le dessin sur la feuille (ou Maj + glisser)"
          >
            Déplacer le dessin
          </button>
        )}
        <button
          className={simOn ? 'primary' : ''}
          disabled={!timing}
          onClick={() => setSim((s) => (s ? null : { t: 0, playing: true, speed: 60 }))}
          title="APE-4 : rejoue le tracé dans l'ordre réel, aux vitesses du profil machine"
        >
          Simuler
        </button>
        <button onClick={savePng} title="EXP-4 : télécharge la feuille telle qu'affichée, en PNG d'environ 250 ppp">
          PNG
        </button>
        <span className="muted">
          {Math.round((current.scale / CSS_PX_PER_MM) * 100)} % · feuille {sheetW} × {sheetH} mm
        </span>
        {probe !== null && (
          <span className="probe" title="Gris de l'image traitée sous le pointeur, à comparer au seuil">
            <span className="swatch" style={{ background: `rgb(${probe * 255}, ${probe * 255}, ${probe * 255})` }} />
            gris {Math.round(probe * 100)} %
          </span>
        )}
      </div>
      {sim && timeline && (
        <div className="preview-toolbar sim-bar">
          <button
            onClick={() =>
              setSim((s) => s && { ...s, playing: !s.playing, t: !s.playing && s.t >= timeline.total ? 0 : s.t })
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
            onChange={(e) => setSim((s) => s && { ...s, t: Number(e.target.value) })}
            aria-label="Temps de la simulation"
          />
          <span className="muted">
            {clock(Math.min(sim.t, timeline.total))} / {clock(timeline.total)}
          </span>
          <select
            value={sim.speed}
            onChange={(e) => setSim((s) => s && { ...s, speed: Number(e.target.value) })}
            aria-label="Vitesse de la simulation"
          >
            {SPEEDS.map((v) => (
              <option key={v} value={v}>
                × {v}
              </option>
            ))}
          </select>
          <span className="muted">Les pauses de changement de stylo viendront avec les stylos.</span>
        </div>
      )}
      <div ref={wrapRef} className="preview-canvas">
        <canvas
          ref={canvasRef}
          style={{ width: size.w, height: size.h, cursor: moveMode ? 'move' : undefined }}
          onWheel={onWheel}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={() => setProbe(null)}
        />
      </div>
    </div>
  )
}
