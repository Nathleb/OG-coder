// The picker of techniques, effects, sketches, examples and modifiers: a floating grid of
// cards, each a thumbnail, a name and one line, in groups and optionally in tabs. Arrows
// move between cards, Entrée picks, Échap closes; hovering a card enlarges its picture.
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Floating } from './floating'

export interface PickItem {
  id: string
  name: string
  line: string // one line under the name
  group: string
  thumb: ThumbSource | null
  title?: string // the full description, as a tooltip
}

export interface ThumbSource {
  src: string
  srcSet?: string
  ink?: boolean // dark lines on a transparent background: inverted in the dark theme
}

export interface PickTab {
  id: string
  label: string
  items: PickItem[]
  empty?: string // shown when the tab has no item
}

/** A thumbnail; a missing picture leaves a quiet empty frame. */
export function Thumb({ thumb, className }: { thumb: ThumbSource | null; className?: string }) {
  const [failed, setFailed] = useState<string | null>(null)
  const broken = !thumb || failed === thumb.src
  return (
    <span className={`thumb${className ? ` ${className}` : ''}${broken ? ' empty' : ''}`} aria-hidden="true">
      {!broken && (
        <img
          src={thumb.src}
          srcSet={thumb.srcSet}
          alt=""
          loading="lazy"
          draggable={false}
          className={thumb.ink === false ? '' : 'ink'}
          onError={() => setFailed(thumb.src)}
        />
      )}
    </span>
  )
}

function groupsOf(items: PickItem[]): [string, PickItem[]][] {
  const out = new Map<string, PickItem[]>()
  for (const item of items) out.set(item.group, [...(out.get(item.group) ?? []), item])
  return [...out]
}

/** The card nearest to `from` in a direction, from their positions on screen. */
function neighbour(cards: HTMLElement[], from: number, key: string): number {
  const here = cards[from]?.getBoundingClientRect()
  if (!here) return 0
  if (key === 'ArrowRight') return Math.min(from + 1, cards.length - 1)
  if (key === 'ArrowLeft') return Math.max(from - 1, 0)
  const down = key === 'ArrowDown'
  let best = from
  let bestScore = Infinity
  cards.forEach((card, i) => {
    const r = card.getBoundingClientRect()
    const dy = down ? r.top - here.top : here.top - r.top
    if (dy < 4) return
    const score = dy * 4 + Math.abs(r.left - here.left)
    if (score < bestScore) {
      bestScore = score
      best = i
    }
  })
  return best
}

export function CardPicker(props: {
  anchor: HTMLElement
  title: string
  tabs: PickTab[]
  tab?: string // the tab open first
  value?: string // the current choice, outlined
  onPick: (id: string, tab: string) => void
  onClose: () => void
  footer?: ReactNode
  width?: number
  small?: boolean // smaller cards, for the modifiers
}) {
  const [tab, setTab] = useState(props.tab ?? props.tabs[0]?.id)
  const current = props.tabs.find((t) => t.id === tab) ?? props.tabs[0]
  const groups = useMemo(() => groupsOf(current?.items ?? []), [current])
  const flat = useMemo(() => groups.flatMap(([, items]) => items), [groups])
  const [active, setActive] = useState(() => Math.max(0, flat.findIndex((i) => i.id === props.value)))
  const grid = useRef<HTMLDivElement>(null)

  // the active card has the focus, so the arrows and Entrée act on it
  // (on the next frame: the panel is hidden until it is placed, and hidden cards take no focus)
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const cards = grid.current?.querySelectorAll<HTMLElement>('.pick-card')
      cards?.[active]?.focus()
    })
    return () => cancelAnimationFrame(frame)
  }, [active, tab])

  const onKey = (e: KeyboardEvent) => {
    if (!e.key.startsWith('Arrow')) return
    e.preventDefault()
    const cards = [...(grid.current?.querySelectorAll<HTMLElement>('.pick-card') ?? [])]
    setActive(neighbour(cards, active, e.key))
  }

  const pick = (item: PickItem) => {
    props.onPick(item.id, current.id)
    props.onClose()
  }

  return (
    <Floating
      anchor={props.anchor}
      onClose={props.onClose}
      width={props.width ?? 640}
      className={`picker-pop${props.small ? ' small' : ''}`}
      label={props.title}
    >
      <div className="pick-head">
        <strong>{props.title}</strong>
        {props.tabs.length > 1 && (
          <div className="pick-tabs" role="tablist">
            {props.tabs.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={t.id === current.id}
                className={t.id === current.id ? 'on' : ''}
                onClick={() => {
                  setTab(t.id)
                  setActive(0)
                }}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="pick-body" ref={grid} onKeyDown={onKey} role="listbox" aria-label={props.title}>
        {flat.length === 0 && <p className="muted small pick-empty">{current?.empty ?? 'Rien à choisir.'}</p>}
        {groups.map(([group, items]) => (
          <section key={group} className="pick-group">
            {group && <h3>{group}</h3>}
            <div className="pick-grid">
              {items.map((item) => {
                const index = flat.indexOf(item)
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="option"
                    aria-selected={item.id === props.value}
                    tabIndex={index === active ? 0 : -1}
                    className={`pick-card${item.id === props.value ? ' selected' : ''}`}
                    title={item.title}
                    onFocus={() => setActive(index)}
                    onClick={() => pick(item)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        pick(item)
                      }
                    }}
                  >
                    <Thumb thumb={item.thumb} className="pick-thumb" />
                    <span className="pick-name">{item.name}</span>
                    {item.line && <span className="pick-line">{item.line}</span>}
                  </button>
                )
              })}
            </div>
          </section>
        ))}
      </div>
      {props.footer && <div className="pick-foot">{props.footer}</div>}
    </Floating>
  )
}
