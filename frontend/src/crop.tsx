// ENT-5: crop by dragging a rectangle on the whole image, turned and mirrored as it will be
// drawn. Handles resize it, a drag inside moves it, a drag outside draws a new one.
// The crop is stored as percentages of the image before it turns (the backend crops first).
import { useEffect, useRef, useState } from 'react'
import type { ImageParams } from './api'
import { api } from './api'

type Rect = [number, number, number, number] // x0, y0, x1, y1 as fractions of the shown image
type Crop = Pick<ImageParams, 'crop_left' | 'crop_top' | 'crop_right' | 'crop_bottom'>

const MIN = 0.02 // smallest side of the crop, fraction of the image

/** A point of the image before turning to the shown image: quarter turns clockwise, then mirrors. */
function forward(u: number, v: number, p: ImageParams): [number, number] {
  for (let i = 0; i < ((p.rotate % 4) + 4) % 4; i++) [u, v] = [1 - v, u]
  if (p.mirror_x) u = 1 - u
  if (p.mirror_y) v = 1 - v
  return [u, v]
}

function backward(u: number, v: number, p: ImageParams): [number, number] {
  if (p.mirror_x) u = 1 - u
  if (p.mirror_y) v = 1 - v
  for (let i = 0; i < ((p.rotate % 4) + 4) % 4; i++) [u, v] = [v, 1 - u]
  return [u, v]
}

function corners(a: [number, number], b: [number, number]): Rect {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]
}

function rectOf(p: ImageParams): Rect {
  const a = forward(p.crop_left / 100, p.crop_top / 100, p)
  const b = forward(1 - p.crop_right / 100, 1 - p.crop_bottom / 100, p)
  return corners(a, b)
}

function cropOf(r: Rect, p: ImageParams): Crop {
  const [x0, y0, x1, y1] = corners(backward(r[0], r[1], p), backward(r[2], r[3], p))
  const pct = (v: number) => Math.round(Math.min(Math.max(v, 0), 1) * 1000) / 10
  return { crop_left: pct(x0), crop_top: pct(y0), crop_right: pct(1 - x1), crop_bottom: pct(1 - y1) }
}

const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v))

type Grip = 'move' | 'new' | `${'' | 'n' | 's'}${'' | 'w' | 'e'}`
const GRIPS: Grip[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']

export function CropEditor(props: {
  docId: string
  image: ImageParams
  onCrop: (crop: Crop) => void
  onClose: () => void
}) {
  const { image } = props
  const box = useRef<HTMLDivElement>(null)
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null)
  const [area, setArea] = useState({ w: 800, h: 600 })
  const [draft, setDraft] = useState<Rect | null>(null) // while dragging
  const drag = useRef<{ grip: Grip; start: [number, number]; from: Rect } | null>(null)
  const committed = rectOf(image)
  const rect = draft ?? committed
  const url = api.sourceUrl(props.docId, image)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setArea({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Échap drops the drag in progress, else closes the editor
  const { onClose } = props
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      if (drag.current) {
        drag.current = null
        setDraft(null)
      } else onClose()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onClose])

  // the image fitted in the area
  const ratio = natural ? natural.w / natural.h : 4 / 3
  const pad = 28
  const fitW = Math.max(50, Math.min(area.w - 2 * pad, (area.h - 2 * pad) * ratio))
  const fitH = fitW / ratio
  const left = (area.w - fitW) / 2
  const top = (area.h - fitH) / 2

  const at = (e: React.PointerEvent): [number, number] => {
    const r = box.current!.getBoundingClientRect()
    return [clamp((e.clientX - r.left - left) / fitW), clamp((e.clientY - r.top - top) / fitH)]
  }

  const begin = (grip: Grip) => (e: React.PointerEvent) => {
    e.stopPropagation()
    e.preventDefault()
    box.current?.setPointerCapture(e.pointerId)
    const p = at(e)
    drag.current = { grip, start: p, from: grip === 'new' ? [p[0], p[1], p[0], p[1]] : rect }
    setDraft(drag.current.from)
  }

  const move = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    const [px, py] = at(e)
    const [x0, y0, x1, y1] = d.from
    if (d.grip === 'new') return setDraft(corners(d.start, [px, py]))
    if (d.grip === 'move') {
      const dx = clamp(px - d.start[0], -x0, 1 - x1)
      const dy = clamp(py - d.start[1], -y0, 1 - y1)
      return setDraft([x0 + dx, y0 + dy, x1 + dx, y1 + dy])
    }
    let [a, b, c, f] = d.from
    if (d.grip.includes('w')) a = Math.min(px, c - MIN)
    if (d.grip.includes('e')) c = Math.max(px, a + MIN)
    if (d.grip.includes('n')) b = Math.min(py, f - MIN)
    if (d.grip.includes('s')) f = Math.max(py, b + MIN)
    setDraft([a, b, c, f])
  }

  const end = () => {
    const d = drag.current
    drag.current = null
    if (!d || !draft) return setDraft(null)
    const [x0, y0, x1, y1] = draft
    // a click without a drag keeps the crop as it was
    if (d.grip === 'new' && (x1 - x0 < MIN || y1 - y0 < MIN)) return setDraft(null)
    props.onCrop(cropOf(draft, image))
    setDraft(null)
  }

  const [x0, y0, x1, y1] = rect
  const whole = x0 <= 0.001 && y0 <= 0.001 && x1 >= 0.999 && y1 >= 0.999
  const px = natural ? `${Math.round((x1 - x0) * natural.w)} × ${Math.round((y1 - y0) * natural.h)} px de l'aperçu` : ''
  const style = (r: Rect) => ({
    left: left + r[0] * fitW,
    top: top + r[1] * fitH,
    width: (r[2] - r[0]) * fitW,
    height: (r[3] - r[1]) * fitH,
  })

  return (
    <div className="crop-editor">
      <div className="preview-toolbar crop-bar">
        <strong>Recadrer</strong>
        <span className="muted small crop-hint">
          Glissez sur l'image pour tracer le cadre, ses poignées pour l'ajuster, l'intérieur pour le déplacer.
        </span>
        <span className="spacer" />
        <button
          disabled={whole}
          onClick={() => props.onCrop({ crop_left: 0, crop_top: 0, crop_right: 0, crop_bottom: 0 })}
          title="Revenir à l'image entière"
        >
          Réinitialiser
        </button>
        <button className="primary" onClick={props.onClose} title="Fermer le recadrage (Échap)">
          Terminé
        </button>
      </div>
      <div
        ref={box}
        className="crop-area"
        onPointerDown={begin('new')}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      >
        <img
          src={url}
          alt="Image à recadrer"
          draggable={false}
          onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
          style={{ left, top, width: fitW, height: fitH }}
        />
        {/* what the crop leaves out, dimmed */}
        {(
          [
            [0, 0, 1, y0],
            [0, y1, 1, 1],
            [0, y0, x0, y1],
            [x1, y0, 1, y1],
          ] as Rect[]
        ).map((r, k) => (
          <div key={k} className="crop-shade" style={style(r)} />
        ))}
        {/* the whole image: a drag draws the frame; a crop: a drag inside moves it */}
        <div className={`crop-rect${whole ? ' whole' : ''}`} style={style(rect)} onPointerDown={begin(whole ? 'new' : 'move')}>
          <span className="crop-third v1" />
          <span className="crop-third v2" />
          <span className="crop-third h1" />
          <span className="crop-third h2" />
          {GRIPS.map((g) => (
            <span key={g} className={`crop-grip ${g}`} onPointerDown={begin(g)} aria-hidden="true" />
          ))}
        </div>
        {px && draft && <span className="crop-size">{px}</span>}
      </div>
    </div>
  )
}
