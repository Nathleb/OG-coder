// Small shared pieces of the shell: line icons and a popover that closes on outside clicks.
import { useEffect, useRef, useState, type ReactNode } from 'react'

const PATHS = {
  fit: 'M2.5 5.5v-3h3M10.5 2.5h3v3M13.5 10.5v3h-3M5.5 13.5h-3v-3M5.5 5.5h5v5h-5z',
  fullscreen: 'M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4',
  exitFit: 'M6 2v4H2M14 6h-4V2M10 14v-4h4M2 10h4v4',
  move: 'M8 1.5v13M1.5 8h13M8 1.5 6 3.5M8 1.5l2 2M8 14.5l-2-2M8 14.5l2-2M1.5 8l2-2M1.5 8l2 2M14.5 8l-2-2M14.5 8l-2 2',
  play: 'M4.5 2.8v10.4L13 8z',
  compare: 'M2.5 3h5v10h-5zM8.5 3h5v10h-5z',
  grid: 'M2.5 2.5h4.5v4.5H2.5zM9 2.5h4.5v4.5H9zM2.5 9h4.5v4.5H2.5zM9 9h4.5v4.5H9z',
  more: 'M3.5 8h.01M8 8h.01M12.5 8h.01',
  undo: 'M5.5 3 2.5 6l3 3M2.5 6H10a3.5 3.5 0 0 1 0 7H7',
  redo: 'M10.5 3l3 3-3 3M13.5 6H6a3.5 3.5 0 0 0 0 7h3',
  chevronDown: 'M4 6l4 4 4-4',
  chevronUp: 'M4 10l4-4 4 4',
  chevronRight: 'M6 4l4 4-4 4',
  sun: 'M8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 1v1.6M8 13.4V15M1 8h1.6M13.4 8H15M3 3l1.1 1.1M11.9 11.9 13 13M3 13l1.1-1.1M11.9 4.1 13 3',
  moon: 'M13.5 9.6A5.6 5.6 0 0 1 6.4 2.5a5.6 5.6 0 1 0 7.1 7.1z',
  auto: 'M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 2v12',
  close: 'M3.5 3.5l9 9M12.5 3.5l-9 9',
  camera: 'M2 5h2.5l1.2-1.8h4.6L11.5 5H14v8H2zM8 6.6a2.4 2.4 0 1 0 0 4.8 2.4 2.4 0 0 0 0-4.8z',
  upload: 'M8 10.5V2.5M8 2.5 5 5.5M8 2.5l3 3M2.5 10v3.5h11V10',
  plus: 'M8 3v10M3 8h10',
  target: 'M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3M8 4.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z',
  code: 'M5.5 4 1.5 8l4 4M10.5 4l4 4-4 4',
  restore: 'M2.5 3v3.5H6M2.8 6.3A5.5 5.5 0 1 1 3 10.5',
  eye: 'M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8 12.1 12.5 8 12.5 1.5 8 1.5 8zM8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z',
  eyeOff: 'M2.5 2.5l11 11M6.4 4A6.6 6.6 0 0 1 8 3.5c4.1 0 6.5 4.5 6.5 4.5a11 11 0 0 1-1.9 2.4M10 11.9a6 6 0 0 1-2 .6C3.9 12.5 1.5 8 1.5 8a11 11 0 0 1 2.3-2.8',
  trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 9h5.8l.6-9',
  arrowUp: 'M8 13V3M4 7l4-4 4 4',
  arrowDown: 'M8 3v10M4 9l4 4 4-4',
  image: 'M2.5 3h11v10h-11zM2.5 11l3.5-3.5 3 3 2-2 2.5 2.5M10.5 5.8h.01',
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
