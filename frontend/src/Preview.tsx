// Sheet preview on a canvas (APE-1 to APE-3, NET-5): zoom, pan, scale 1, layers, travel moves.
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ProcessResult } from './api'

import { LAYER_COLORS, lineLength, SMALL_LINE_MM } from './geometry'

const CSS_PX_PER_MM = 96 / 25.4 // scale 1 assumes the browser's 96 px per inch

export interface PreviewOptions {
  visible: Record<number, boolean>
  penWidth: number
  showTravel: boolean
  showSmall: boolean
  showRemoved: boolean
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
  return { layers, small, removed, travel, back }
}

export function Preview({ result, options }: { result: ProcessResult; options: PreviewOptions }) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 800, h: 600 })
  const [view, setView] = useState<View | null>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const paths = useMemo(() => buildPaths(result), [result])
  const [sheetW, sheetH] = result.sheet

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
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, sheetW, sheetH)
    ctx.lineWidth = px
    ctx.strokeStyle = '#888'
    ctx.strokeRect(0, 0, sheetW, sheetH)
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'

    if (options.showRemoved) {
      ctx.strokeStyle = 'rgba(255, 140, 0, 0.8)'
      ctx.lineWidth = Math.max(options.penWidth, 2 * px)
      ctx.stroke(paths.removed)
    }
    result.layers.forEach((layer, i) => {
      if (options.visible[layer.id] === false) return
      ctx.strokeStyle = LAYER_COLORS[i % LAYER_COLORS.length]
      ctx.lineWidth = options.penWidth
      ctx.stroke(paths.layers.get(layer.id)!)
    })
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
    // machine origin, bottom-left corner
    ctx.fillStyle = '#e63946'
    ctx.beginPath()
    ctx.arc(0, sheetH, 3 * px, 0, Math.PI * 2)
    ctx.fill()
  }, [current, size, paths, options, result, sheetW, sheetH])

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
    drag.current = { x: e.clientX, y: e.clientY }
    ;(e.target as Element).setPointerCapture(e.pointerId)
  }
  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag.current) return
    const dx = e.clientX - drag.current.x
    const dy = e.clientY - drag.current.y
    drag.current = { x: e.clientX, y: e.clientY }
    setView({ ...current, x: current.x + dx, y: current.y + dy })
  }
  const onPointerUp = () => {
    drag.current = null
  }

  return (
    <div className="preview">
      <div className="preview-toolbar">
        <button onClick={() => setView(null)}>Ajuster</button>
        <button onClick={scaleOne} title="1 mm à l'écran vaut 1 mm sur le papier (écran à 96 ppp)">
          Échelle 1
        </button>
        <span className="muted">
          {Math.round((current.scale / CSS_PX_PER_MM) * 100)} % · feuille {sheetW} × {sheetH} mm
        </span>
      </div>
      <div ref={wrapRef} className="preview-canvas">
        <canvas
          ref={canvasRef}
          style={{ width: size.w, height: size.h }}
          onWheel={onWheel}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
        />
      </div>
    </div>
  )
}
