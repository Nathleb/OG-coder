// The picker of techniques, effects, sketches, examples and modifiers: a floating grid of
// cards, each a thumbnail, a name and one line, in groups and optionally in tabs. Arrows
// move between cards, Entrée picks, Échap closes; hovering a card enlarges its picture. A search
// field filters the cards by name and description, accents ignored; Entrée in it picks the first.
// A long catalogue (many cards in many groups) gets an index of its groups on the left, which
// jumps to one and marks the one in view.
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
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

/** Lower case without accents, so that "metaballes" finds "Métaballes". */
function plain(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

function matches(item: PickItem, words: string[]): boolean {
  const text = plain(`${item.name} ${item.line} ${item.title ?? ''}`)
  return words.every((w) => text.includes(w))
}

const INDEXED = 5 // from this many groups, the picker shows their index,
const INDEXED_CARDS = 24 // when it holds more cards than this
const INDEX_WIDTH = 150 // px, the index column, added to the picker's width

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
  const [query, setQuery] = useState('')
  const groups = useMemo(() => {
    const words = plain(query).split(/\s+/).filter(Boolean)
    return groupsOf((current?.items ?? []).filter((item) => matches(item, words)))
  }, [current, query])
  const flat = useMemo(() => groups.flatMap(([, items]) => items), [groups])
  const [active, setActive] = useState(() => Math.max(0, flat.findIndex((i) => i.id === props.value)))
  const grid = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  // the search field has the focus first; the cards take it once the arrows reach them
  const inCards = useRef(false)
  // decided on the whole catalogue: a search does not take the index away nor narrow the panel
  const indexed = useMemo(() => {
    const items = current?.items ?? []
    return items.length > INDEXED_CARDS && new Set(items.map((item) => item.group)).size >= INDEXED
  }, [current])
  const sections = useRef(new Map<string, HTMLElement>())
  const [inView, setInView] = useState<string | null>(null)

  // the group jumped to: the last groups cannot reach the top, the list ending first
  const jumped = useRef<string | null>(null)

  // the group in view: the last whose title has reached the top of the scrolled cards, or at
  // the end of the list the one jumped to
  const follow = useCallback(() => {
    const body = grid.current
    if (!body || !indexed) return
    let seen = groups[0]?.[0] ?? null
    for (const [group] of groups) {
      const section = sections.current.get(group)
      if (section && section.offsetTop <= body.scrollTop + 24) seen = group
    }
    const atEnd = body.scrollTop + body.clientHeight >= body.scrollHeight - 2
    // scrolled away from the end, or the group gone from a search: the jump is over
    if (!atEnd || !groups.some(([group]) => group === jumped.current)) jumped.current = null
    setInView(atEnd && jumped.current ? jumped.current : seen)
  }, [groups, indexed])
  useEffect(follow, [follow])

  const jump = (group: string) => {
    const body = grid.current
    const section = sections.current.get(group)
    if (!body || !section) return
    jumped.current = group
    body.scrollTop = section.offsetTop - 4
    follow()
  }

  // the focused element follows the keyboard (on the next frame: the panel is hidden until it
  // is placed, and hidden elements take no focus)
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      if (!inCards.current) {
        search.current?.focus()
        return
      }
      const cards = grid.current?.querySelectorAll<HTMLElement>('.pick-card')
      cards?.[active]?.focus()
    })
    return () => cancelAnimationFrame(frame)
  }, [active, tab])

  const toCards = (index: number) => {
    inCards.current = true
    setActive(index)
    // the same index does not rerun the effect: focus now
    grid.current?.querySelectorAll<HTMLElement>('.pick-card')[index]?.focus()
  }

  const onKey = (e: KeyboardEvent) => {
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && e.key !== ' ') {
      // typing on a card goes on in the search field
      e.preventDefault()
      inCards.current = false
      setQuery((q) => q + e.key)
      search.current?.focus()
      return
    }
    if (!e.key.startsWith('Arrow')) return
    e.preventDefault()
    const cards = [...(grid.current?.querySelectorAll<HTMLElement>('.pick-card') ?? [])]
    setActive(neighbour(cards, active, e.key))
  }

  const onSearchKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && flat.length > 0) {
      e.preventDefault()
      pick(flat[0])
    } else if (e.key === 'ArrowDown' && flat.length > 0) {
      e.preventDefault()
      toCards(0)
    }
  }

  const pick = (item: PickItem) => {
    props.onPick(item.id, current.id)
    props.onClose()
  }

  return (
    <Floating
      anchor={props.anchor}
      onClose={props.onClose}
      width={(props.width ?? 640) + (indexed ? INDEX_WIDTH : 0)}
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
                  inCards.current = false
                }}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}
        <input
          ref={search}
          type="search"
          className="pick-search"
          placeholder="Rechercher…"
          aria-label="Rechercher"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActive(0)
          }}
          onKeyDown={onSearchKey}
        />
      </div>
      <div className="pick-main">
        {indexed && (
          <nav className="pick-index" aria-label="Familles">
            {groups.map(([group, items]) => (
              <button
                key={group}
                type="button"
                className={group === inView ? 'on' : ''}
                aria-current={group === inView ? 'true' : undefined}
                onClick={() => jump(group)}
              >
                <span>{group || 'Autres'}</span>
                <span className="pick-count">{items.length}</span>
              </button>
            ))}
          </nav>
        )}
        <div className="pick-body" ref={grid} onKeyDown={onKey} onScroll={follow} role="listbox" aria-label={props.title}>
          {flat.length === 0 && <p className="muted small pick-empty">{query ? `Rien ne correspond à « ${query} ».` : (current?.empty ?? 'Rien à choisir.')}</p>}
          {groups.map(([group, items]) => (
            <section
              key={group}
              className="pick-group"
              ref={(el) => {
                if (el) sections.current.set(group, el)
                else sections.current.delete(group)
              }}
            >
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
                      onFocus={() => {
                        inCards.current = true
                        setActive(index)
                      }}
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
      </div>
      {props.footer && <div className="pick-foot">{props.footer}</div>}
    </Floating>
  )
}
