// Panels that float above the whole window, anchored to a button: the ⋯ menus of the
// outlines and the pickers. They live in a portal, so the scrolling sidebar does not clip
// them; a click outside or Échap closes them.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from './ui'

const GAP = 6
const EDGE = 8 // kept free along the window edges
const TOP = 52 // under the top bar

/** A panel next to `anchor`: below it when there is room, else moved up to fit. */
export function Floating(props: {
  anchor: HTMLElement
  onClose: () => void
  width?: number
  align?: 'start' | 'end'
  className?: string
  label: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ left: number; top: number; maxHeight: number } | null>(null)
  const { anchor, onClose } = props

  useLayoutEffect(() => {
    const place = () => {
      const r = anchor.getBoundingClientRect()
      const el = ref.current
      const width = el?.offsetWidth ?? props.width ?? 240
      const height = el?.scrollHeight ?? 0
      const maxHeight = window.innerHeight - TOP - EDGE
      let left = props.align === 'end' ? r.right - width : r.left
      left = Math.max(EDGE, Math.min(left, window.innerWidth - width - EDGE))
      let top = r.bottom + GAP
      const shown = Math.min(height, maxHeight)
      if (top + shown > window.innerHeight - EDGE) {
        // above the anchor when it fits there, else as low as the window allows
        top = r.top - GAP - shown >= TOP ? r.top - GAP - shown : Math.max(TOP, window.innerHeight - EDGE - shown)
      }
      setPos({ left, top, maxHeight })
    }
    place()
    const observer = new ResizeObserver(place)
    if (ref.current) observer.observe(ref.current)
    window.addEventListener('resize', place)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', place)
    }
  }, [anchor, props.width, props.align])

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node
      if (!ref.current?.contains(t) && !anchor.contains(t)) onClose()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
        anchor.focus()
      }
    }
    // the sidebar scrolling under a floating panel would leave it hanging: close it
    const onScroll = (e: Event) => {
      if (!ref.current?.contains(e.target as Node)) onClose()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey, true)
    document.addEventListener('scroll', onScroll, true)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('scroll', onScroll, true)
    }
  }, [anchor, onClose])

  return createPortal(
    <div
      ref={ref}
      className={`floating ${props.className ?? ''}`}
      role="dialog"
      aria-label={props.label}
      style={{
        width: props.width,
        left: pos?.left ?? -9999,
        top: pos?.top ?? 0,
        maxHeight: pos?.maxHeight,
        visibility: pos ? 'visible' : 'hidden',
      }}
    >
      {props.children}
    </div>,
    document.body,
  )
}

/** A button that opens a floating panel; `children` receive a function that closes it. */
export function FloatingButton(props: {
  button: ReactNode
  title: string
  className?: string
  panelClassName?: string
  width?: number
  align?: 'start' | 'end'
  children: (close: () => void) => ReactNode
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  const close = () => setAnchor(null)
  return (
    <>
      <button
        type="button"
        className={`${props.className ?? ''}${anchor ? ' on' : ''}`}
        title={props.title}
        aria-label={props.title}
        aria-expanded={anchor !== null}
        onClick={(e) => {
          e.stopPropagation()
          const target = e.currentTarget
          setAnchor((a) => (a ? null : target))
        }}
      >
        {props.button}
      </button>
      {anchor && (
        <Floating
          anchor={anchor}
          onClose={close}
          width={props.width}
          align={props.align}
          className={props.panelClassName}
          label={props.title}
        >
          {props.children(close)}
        </Floating>
      )}
    </>
  )
}

export interface MenuAction {
  label: string
  onClick: () => void
  disabled?: boolean
  danger?: boolean
}

/** The ⋯ menu of a row: a short list of actions. */
export function MoreMenu(props: { title: string; actions: MenuAction[] }) {
  return (
    <FloatingButton
      button={<Icon name="more" />}
      title={props.title}
      className="icon more"
      panelClassName="menu"
      align="end"
    >
      {(close) =>
        props.actions.map((a) => (
          <button
            key={a.label}
            type="button"
            className={`menu-item${a.danger ? ' danger' : ''}`}
            disabled={a.disabled}
            onClick={(e) => {
              e.stopPropagation()
              close()
              a.onClick()
            }}
          >
            {a.label}
          </button>
        ))
      }
    </FloatingButton>
  )
}
