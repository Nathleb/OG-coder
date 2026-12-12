// Undo and redo over every setting (PRJ-3). A change is recorded once the settings
// stay still for a moment, so dragging a value counts as one step.
import { useCallback, useEffect, useRef, useState } from 'react'

const IDLE_MS = 400
const MAX_STEPS = 100

export function useHistory<T>(current: T, restore: (snapshot: T) => void) {
  const stack = useRef<T[]>([])
  const index = useRef(-1)
  const restoring = useRef(false)
  const [can, setCan] = useState({ undo: false, redo: false })
  const sync = useCallback(() => {
    setCan({ undo: index.current > 0, redo: index.current < stack.current.length - 1 })
  }, [])

  useEffect(() => {
    if (restoring.current) {
      restoring.current = false
      return
    }
    const timer = setTimeout(() => {
      const top = stack.current[index.current]
      if (top !== undefined && JSON.stringify(top) === JSON.stringify(current)) return
      stack.current = [...stack.current.slice(0, index.current + 1), current].slice(-MAX_STEPS)
      index.current = stack.current.length - 1
      sync()
    }, IDLE_MS)
    return () => clearTimeout(timer)
  }, [current, sync])

  const go = useCallback(
    (delta: number) => {
      const next = index.current + delta
      if (next < 0 || next >= stack.current.length) return
      index.current = next
      restoring.current = true
      restore(stack.current[next])
      sync()
    },
    [restore, sync],
  )

  const reset = useCallback(() => {
    stack.current = []
    index.current = -1
    sync()
  }, [sync])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      const target = e.target as HTMLElement
      if (target instanceof HTMLInputElement && target.type === 'text') return // native text undo
      const key = e.key.toLowerCase()
      if (key === 'z' && !e.shiftKey) {
        e.preventDefault()
        go(-1)
      } else if (key === 'y' || (key === 'z' && e.shiftKey)) {
        e.preventDefault()
        go(1)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [go])

  return {
    undo: () => go(-1),
    redo: () => go(1),
    canUndo: can.undo,
    canRedo: can.redo,
    reset,
  }
}
