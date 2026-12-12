// Keyboard shortcuts of the app; the sheet that lists them is in shortcuts.tsx (key ?).
import { useEffect, useRef } from 'react'

export interface ShortcutActions {
  step: (index: number) => void // 0-based step of the top bar
  open: () => void
  help: () => void
  sheet: () => void
  save: () => void
  fullscreen: () => void
  escape: () => void
}

function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable
}

/** Single keys act only outside text fields, so typing a value never jumps a step. */
export function useShortcuts(actions: ShortcutActions) {
  const ref = useRef(actions)
  useEffect(() => {
    ref.current = actions
  })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const a = ref.current
      if (e.key === 'Escape') return a.escape()
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        return a.save()
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') {
        e.preventDefault()
        return a.open()
      }
      if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return
      if (/^[1-9]$/.test(e.key)) return a.step(Number(e.key) - 1)
      if (e.key === 'h' || e.key === 'H') return a.help()
      if (e.key === 'f' || e.key === 'F') return a.fullscreen()
      if (e.key === '?') return a.sheet()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
