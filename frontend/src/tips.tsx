// One tooltip for the whole interface: on hover or keyboard focus, it shows the `data-tip` of
// a term (a setting's help, a heading) or the `title` of a button, sooner and more readable
// than the browser's own. Rendered once, by App.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

const DELAY = 350 // ms before it shows, so that crossing the panel shows nothing
const GAP = 8
const EDGE = 8

export function Tooltips() {
  const [tip, setTip] = useState<{ text: string; at: DOMRect } | null>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let timer = 0
    let over: HTMLElement | null = null
    let title: string | null = null // taken from the element, or the browser would show it too
    const leave = () => {
      window.clearTimeout(timer)
      if (over && title !== null && !over.hasAttribute('title')) over.setAttribute('title', title)
      over = null
      title = null
      setTip(null)
      setPos(null)
    }
    const enter = (target: EventTarget | null) => {
      const el = target instanceof Element ? target.closest<HTMLElement>('[data-tip], [title]') : null
      if (el === over) return
      leave()
      if (!el) return
      const text = el.dataset?.tip || el.getAttribute('title')
      if (!text) return
      over = el
      title = el.getAttribute('title')
      if (title !== null) el.removeAttribute('title')
      timer = window.setTimeout(() => {
        if (el.isConnected) setTip({ text, at: el.getBoundingClientRect() })
      }, DELAY)
    }
    const onOver = (e: PointerEvent) => {
      if (e.pointerType !== 'touch') enter(e.target)
    }
    const onFocus = (e: FocusEvent) => {
      if (e.target instanceof Element && e.target.matches(':focus-visible')) enter(e.target)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') leave()
    }
    document.addEventListener('pointerover', onOver)
    document.addEventListener('focusin', onFocus)
    document.addEventListener('focusout', leave)
    document.addEventListener('pointerdown', leave, true)
    document.addEventListener('scroll', leave, true)
    document.addEventListener('keydown', onKey)
    document.documentElement.addEventListener('pointerleave', leave)
    return () => {
      leave()
      document.removeEventListener('pointerover', onOver)
      document.removeEventListener('focusin', onFocus)
      document.removeEventListener('focusout', leave)
      document.removeEventListener('pointerdown', leave, true)
      document.removeEventListener('scroll', leave, true)
      document.removeEventListener('keydown', onKey)
      document.documentElement.removeEventListener('pointerleave', leave)
    }
  }, [])

  useLayoutEffect(() => {
    const el = box.current
    if (!tip || !el) return
    const { offsetWidth: w, offsetHeight: h } = el
    const below = tip.at.bottom + GAP
    setPos({
      left: Math.max(EDGE, Math.min(tip.at.left, window.innerWidth - w - EDGE)),
      top: below + h > window.innerHeight - EDGE ? Math.max(EDGE, tip.at.top - GAP - h) : below,
    })
  }, [tip])

  if (!tip) return null
  return createPortal(
    <div
      ref={box}
      className="tooltip"
      role="tooltip"
      style={{ left: pos?.left ?? 0, top: pos?.top ?? 0, visibility: pos ? 'visible' : 'hidden' }}
    >
      {tip.text.replace(/ ([:;!?»])/g, '\u00a0$1')}
    </div>,
    document.body,
  )
}
