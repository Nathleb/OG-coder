// Picker of the technique of a layer: a card per generator, with a small picture of what it
// draws. The list comes from /api/generators; an unknown id gets a generic picture.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { GeneratorSpec } from './api'

const S = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round' } as const

function range(n: number): number[] {
  return Array.from({ length: n }, (_, i) => i)
}

const ICONS: Record<string, ReactNode> = {
  centerline: <path {...S} d="M5 26c4-10 8-14 13-10s7 6 13-8M14 20c2 3 5 5 9 4" />,
  contours: (
    <>
      <path {...S} d="M8 22c-3-6 2-14 9-13s10 4 9 10-6 8-11 8-5-1-7-5z" />
      <path {...S} d="M24 9c2-2 4-1 4 1s-2 3-4 1z" />
    </>
  ),
  hatching: (
    <g {...S}>
      {range(6).map((i) => (
        <path key={i} d={`M${4 + i * 5} 28L${12 + i * 5} 4`} opacity={i % 2 ? 0.55 : 1} />
      ))}
    </g>
  ),
  tonal: (
    <g {...S}>
      {range(5).map((i) => (
        <path key={i} d={`M${4 + i * 6} 28L${14 + i * 6} 4`} />
      ))}
      {range(3).map((i) => (
        <path key={`b${i}`} d={`M${4 + i * 5} 14L${14 + i * 5} 28`} opacity={0.6} />
      ))}
    </g>
  ),
  levels: (
    <g {...S}>
      <ellipse cx="17" cy="16" rx="12" ry="9" />
      <ellipse cx="18" cy="16" rx="7.5" ry="5.5" />
      <ellipse cx="19" cy="16" rx="3" ry="2" />
    </g>
  ),
  concentric: (
    <g {...S}>
      <rect x="4" y="5" width="25" height="22" rx="6" />
      <rect x="8.5" y="9.5" width="16" height="13" rx="3.5" />
      <rect x="13" y="14" width="7" height="4" rx="1.5" />
    </g>
  ),
  flow: (
    <g {...S}>
      <path d="M3 9c6-4 11 4 16 0s8-4 11-2" />
      <path d="M3 16c6-4 11 4 16 0s8-4 11-2" />
      <path d="M3 23c6-4 11 4 16 0s8-4 11-2" />
    </g>
  ),
  waves: (
    <g {...S}>
      <path d="M3 9q2-3 4 0t4 0 4 0 4 0 4 0 4 0 4 0" />
      <path d="M3 16q2-4 4 0t4 0q2-2 4 0t4 0 4 0 4 0 4 0" />
      <path d="M3 23q2-1 4 0t4 0 4 0q2-4 4 0t4 0 4 0 4 0" />
    </g>
  ),
  spiral: (
    <path
      {...S}
      d="M17 16c0-1 1.6-1.4 2.4-.4 1.2 1.6-.4 4-2.6 4-3 0-4.6-3.2-3.4-5.8 1.6-3.6 6.6-4.2 9.2-1.4 3.4 3.6 1.4 9.6-3.2 10.8-5.4 1.4-10.4-3-10-8.4.4-6.2 7-10 12.8-7.8"
    />
  ),
  stipple: (
    <g fill="currentColor">
      {[
        [6, 8], [11, 6], [16, 9], [9, 13], [14, 14], [19, 13], [24, 8], [7, 19], [12, 19], [17, 18], [21, 18], [26, 15],
        [10, 24], [15, 23], [19, 23], [23, 22], [27, 21], [13, 27], [18, 27], [22, 27], [26, 26],
      ].map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={i < 7 ? 0.9 : 1.3} />
      ))}
    </g>
  ),
  tsp: <path {...S} d="M4 7h5v5H5v6h6v-5h4v8h-6v5h8v-6h4v-8h-4V7h7v5h4v15h-6" />,
  halftone: (
    <g {...S}>
      {[
        [7, 8, 1], [16, 8, 2], [25, 8, 3], [11.5, 16, 2.2], [20.5, 16, 3.4], [7, 24, 3], [16, 24, 4], [25, 24, 4.4],
      ].map(([x, y, r], i) => (
        <circle key={i} cx={x} cy={y} r={r * 0.85} />
      ))}
    </g>
  ),
  scribble: (
    <path
      {...S}
      d="M3 22c2-4 5-4 5-1s-3 3-2-1 4-6 6-3-2 4-2 1 3-6 6-4-1 5-1 2 3-7 6-5-1 6 0 3 4-8 7-6"
    />
  ),
  darkest: (
    <g {...S}>
      <path d="M5 27 9 19l-3-4 7-3-2-6 6 3 4-5 1 7 7-1-4 6 5 4-7 2 1 6-6-3-3 5-1-6z" />
      <path d="M12 20l4-3 3 2 2-4" opacity={0.6} />
    </g>
  ),
  shapes: (
    <g {...S}>
      <circle cx="8" cy="8" r="3.5" />
      <rect x="19" y="5" width="7" height="7" />
      <path d="M8 19.5l4 7H4z" />
      <path d="M23 18v9M18.5 22.5h9" />
    </g>
  ),
  mesh: (
    <g {...S}>
      <path d="M4 26 9 6l9 6 10-6-3 12 4 8H4l8-8 6-6M9 6l3 12 13 0M18 12l7 6M12 18l6 8 7-8M18 12l-6 6" />
    </g>
  ),
  relief: (
    <g {...S}>
      <path d="M3 10h8l3-4 3 4h13" />
      <path d="M3 16h6l4-7 3 4 2-2 3 5h9" />
      <path d="M3 22h5l3-3 5-8 4 9 3-2 3 4h4" />
      <path d="M3 28h27" />
    </g>
  ),
  cross_stitch: (
    <g {...S}>
      {[
        [5, 5], [13, 5], [13, 13], [21, 13], [5, 21], [13, 21], [21, 21],
      ].map(([x, y], i) => (
        <path key={i} d={`M${x} ${y}l6 6M${x + 6} ${y}l-6 6`} />
      ))}
    </g>
  ),
}

export function TechniqueIcon({ id }: { id: string }) {
  return (
    <svg className="technique-icon" viewBox="0 0 32 32" aria-hidden="true">
      {ICONS[id] ?? <path {...S} d="M6 24 16 6l10 18z" />}
    </svg>
  )
}

/** First sentence of a description, without the rule ID it may start with. */
function summary(description: string): string {
  const text = description.replace(/^[A-Z]{3}-\d+\s*:\s*/, '')
  const end = text.search(/[.:;](\s|$)/)
  const first = end > 0 ? text.slice(0, end) : text
  return first.charAt(0).toUpperCase() + first.slice(1)
}

export function TechniquePicker(props: {
  generators: GeneratorSpec[]
  value: string
  onChange: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  // the menu opens where the window has room for it: below the button, or above when low
  const [place, setPlace] = useState({ up: false, max: 600 })
  const ref = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const current = props.generators.find((g) => g.id === props.value)

  useEffect(() => {
    if (!open) return
    menuRef.current?.querySelector('.selected')?.scrollIntoView({ block: 'nearest' })
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])

  const toggle = () => {
    if (!open && ref.current) {
      const r = ref.current.getBoundingClientRect()
      const below = window.innerHeight - r.bottom - 16
      const above = r.top - 64 // under the top bar
      const up = below < 360 && above > below
      setPlace({ up, max: Math.min(600, Math.max(160, up ? above : below)) })
    }
    setOpen((o) => !o)
  }

  return (
    <div className="picker" ref={ref}>
      <button type="button" className="picker-current" onClick={toggle} aria-expanded={open}>
        <TechniqueIcon id={props.value} />
        <span className="picker-name">{current?.name ?? props.value}</span>
        <span className="chevron" aria-hidden="true" />
      </button>
      {open && (
        <div
          className={`picker-menu${place.up ? ' up' : ''}`}
          style={{ maxHeight: place.max }}
          role="listbox"
          aria-label="Technique"
          ref={menuRef}
        >
          {props.generators.map((g) => (
            <button
              type="button"
              role="option"
              aria-selected={g.id === props.value}
              key={g.id}
              className={`picker-card${g.id === props.value ? ' selected' : ''}`}
              onClick={() => {
                props.onChange(g.id)
                setOpen(false)
              }}
              title={g.description}
            >
              <TechniqueIcon id={g.id} />
              <span className="picker-card-name">{g.name}</span>
              <span className="picker-card-desc">{summary(g.description)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
