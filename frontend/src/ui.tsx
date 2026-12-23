// Small shared pieces of the shell: line icons and a popover that closes on outside clicks.
import { useEffect, useRef, useState, type ReactNode } from 'react'

const PATHS = {
  fit: 'M2.5 5.5v-3h3M10.5 2.5h3v3M13.5 10.5v3h-3M5.5 13.5h-3v-3M5.5 5.5h5v5h-5z',
  fullscreen: 'M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4',
  exitFit: 'M6 2v4H2M14 6h-4V2M10 14v-4h4M2 10h4v4',
  move: 'M8 1.5v13M1.5 8h13M8 1.5 6 3.5M8 1.5l2 2M8 14.5l-2-2M8 14.5l2-2M1.5 8l2-2M1.5 8l2 2M14.5 8l-2-2M14.5 8l-2 2',
  moveCouche:
    'M5.5 5.5h5v5h-5zM8 1.5v2.5M8 12v2.5M1.5 8H4M12 8h2.5M8 1.5 6.8 2.7M8 1.5l1.2 1.2M8 14.5l-1.2-1.2M8 14.5l1.2-1.2M1.5 8l1.2-1.2M1.5 8l1.2 1.2M14.5 8l-1.2-1.2M14.5 8l-1.2 1.2',
  play: 'M4.5 2.8v10.4L13 8z',
  compare: 'M2.5 3h5v10h-5zM8.5 3h5v10h-5z',
  grid: 'M2.5 2.5h4.5v4.5H2.5zM9 2.5h4.5v4.5H9zM2.5 9h4.5v4.5H2.5zM9 9h4.5v4.5H9z',
  more: 'M3.5 8h.01M8 8h.01M12.5 8h.01',
  undo: 'M5.5 3 2.5 6l3 3M2.5 6H10a3.5 3.5 0 0 1 0 7H7',
  redo: 'M10.5 3l3 3-3 3M13.5 6H6a3.5 3.5 0 0 0 0 7h3',
  chevronDown: 'M4 6l4 4 4-4',
  chevronUp: 'M4 10l4-4 4 4',
  chevronRight: 'M6 4l4 4-4 4',
  close: 'M3.5 3.5l9 9M12.5 3.5l-9 9',
  camera: 'M2 5h2.5l1.2-1.8h4.6L11.5 5H14v8H2zM8 6.6a2.4 2.4 0 1 0 0 4.8 2.4 2.4 0 0 0 0-4.8z',
  upload: 'M8 10.5V2.5M8 2.5 5 5.5M8 2.5l3 3M2.5 10v3.5h11V10',
  plus: 'M8 3v10M3 8h10',
  dice: 'M3 2.5h10a.5.5 0 0 1 .5.5v10a.5.5 0 0 1-.5.5H3a.5.5 0 0 1-.5-.5V3a.5.5 0 0 1 .5-.5zM5.4 5.4h.01M10.6 10.6h.01M8 8h.01M10.6 5.4h.01M5.4 10.6h.01',
  lock: 'M4.5 7.5h7v6h-7zM6 7.5V5.5a2 2 0 0 1 4 0v2',
  unlock: 'M4.5 7.5h7v6h-7zM6 7.5V5.5a2 2 0 0 1 3.9-.6',
  target: 'M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3M8 4.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z',
  code: 'M5.5 4 1.5 8l4 4M10.5 4l4 4-4 4',
  restore: 'M2.5 3v3.5H6M2.8 6.3A5.5 5.5 0 1 1 3 10.5',
  eye: 'M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8 12.1 12.5 8 12.5 1.5 8 1.5 8zM8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z',
  eyeOff: 'M2.5 2.5l11 11M6.4 4A6.6 6.6 0 0 1 8 3.5c4.1 0 6.5 4.5 6.5 4.5a11 11 0 0 1-1.9 2.4M10 11.9a6 6 0 0 1-2 .6C3.9 12.5 1.5 8 1.5 8a11 11 0 0 1 2.3-2.8',
  trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 9h5.8l.6-9',
  arrowUp: 'M8 13V3M4 7l4-4 4 4',
  arrowDown: 'M8 3v10M4 9l4 4 4-4',
  image: 'M2.5 3h11v10h-11zM2.5 11l3.5-3.5 3 3 2-2 2.5 2.5M10.5 5.8h.01',
  eraser: 'M6 13.5h7.5M9.2 2.8l4 4-6 6H5l-2.5-2.5zM6.2 5.8l4 4',
  strokes: 'M2.5 12.5c3-6 5 1 8-5M11 3.5l3 3M14 3.5l-3 3',
  lasso: 'M8 2.8c3.2 0 5.6 1.6 5.6 3.8S11.2 10.4 8 10.4 2.4 8.8 2.4 6.600 4.800 2.800 8 2.800zM5 10.2c-1.4.8-1.2 2.8.6 2.8',
  pipette: 'M13 3l-2-2-3 3-1-1-1.5 1.5 5 5L12 8l-1-1zM7.5 6.5l-5 5V14h2.5l5-5',
  pencil: 'M3 13l.7-2.8 7-7 2.1 2.1-7 7zM9.2 4.7l2.1 2.1',
  modeDraw: 'M3 13l2.5-.5 7-7-2-2-7 7zM9.5 4.5l2 2',
  modeCover: 'M2.5 2.5h7v7h-7zM6.5 6.5h7v7h-7z',
  modeClip: 'M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM5 8h6',
  modeCut: 'M2.5 2.5h11v11h-11zM8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6z',
}

export type IconName = keyof typeof PATHS

export function Icon({ name, size = 15 }: { name: IconName; size?: number }) {
  const filled = name === 'play'
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} aria-hidden="true" className="icon-svg">
      <path
        d={PATHS[name]}
        fill={filled ? 'currentColor' : 'none'}
        stroke="currentColor"
        strokeWidth={name === 'more' ? 2.6 : 1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

/** A button that opens a floating panel under it; a click outside or Échap closes it. */
export function Popover(props: {
  button: ReactNode
  title: string
  className?: string
  buttonClassName?: string
  align?: 'left' | 'right'
  children: (close: () => void) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  return (
    <div className="popover-anchor" ref={ref}>
      <button
        className={`${props.buttonClassName ?? ''}${open ? ' on' : ''}`}
        onClick={() => setOpen((o) => !o)}
        title={props.title}
        aria-label={props.title}
        aria-expanded={open}
      >
        {props.button}
      </button>
      {open && (
        <div className={`popover ${props.align === 'right' ? 'right' : ''} ${props.className ?? ''}`} role="dialog">
          {props.children(() => setOpen(false))}
        </div>
      )}
    </div>
  )
}
