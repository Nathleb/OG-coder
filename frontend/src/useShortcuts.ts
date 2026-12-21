// Keyboard shortcuts of the app; the sheet that lists them is in shortcuts.tsx (key ?).
import { useEffect, useRef } from 'react'

export interface ShortcutActions {
  step: (index: number) => void // 0-based step of the top bar
  open: () => void
  help: () => void
  sheet: () => void
  save: () => void
  fullscreen: () => void
  code: () => void
  details: () => void
  escape: () => void
  reroll: (settingsOnly: boolean) => void // CMP-5: R, Maj+R
  validate: () => void // ARC-7: V, the images at full size
  erase: () => void // CMP-10: G
}

const TEXT_INPUTS = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number'])

/** A target with its own undo of typed text (a text field, a text area, the code editor),
 * so Ctrl+Z there undoes the typing, not the app's settings. */
export function editsText(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target instanceof HTMLInputElement) return TEXT_INPUTS.has(target.type)
  return target instanceof HTMLTextAreaElement || target.isContentEditable || target.closest('.cm-editor') !== null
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
      // the code editor keeps its own keys (Ctrl+S runs the sketch, Échap closes a list)
      if (e.defaultPrevented || (e.target instanceof Element && e.target.closest('.cm-editor'))) {
        if (e.key === 'Escape' && !e.defaultPrevented) a.escape()
        return
      }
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
      if (e.key === 'e' || e.key === 'E') return a.code()
      if (e.key === 'd' || e.key === 'D') return a.details()
      if (e.key === 'v' || e.key === 'V') return a.validate()
      if (e.key === 'g' || e.key === 'G') return a.erase()
      if (e.key === 'r') return a.reroll(false)
      if (e.key === 'R') return a.reroll(true)
      if (e.key === '?') return a.sheet()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
