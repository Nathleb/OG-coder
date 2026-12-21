// Undo and redo over every setting (PRJ-3). A change is recorded once the settings
// stay still for a moment, so dragging a value counts as one step.
import { useCallback, useEffect, useRef, useState } from 'react'
import { editsText } from './useShortcuts'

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

  const latest = useRef(current)
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cancelPending = useCallback(() => {
    if (pending.current !== null) clearTimeout(pending.current)
    pending.current = null
  }, [])
  // records the settings as they are now, unless they are the step already on top
  const commit = useCallback(() => {
    cancelPending()
    const value = latest.current
    const top = stack.current[index.current]
    if (top !== undefined && JSON.stringify(top) === JSON.stringify(value)) return
    stack.current = [...stack.current.slice(0, index.current + 1), value].slice(-MAX_STEPS)
    index.current = stack.current.length - 1
    sync()
  }, [sync, cancelPending])

  useEffect(() => {
    latest.current = current
    if (restoring.current) {
      restoring.current = false
      return
    }
    pending.current = setTimeout(commit, IDLE_MS)
    return cancelPending
  }, [current, commit, cancelPending])

  const go = useCallback(
    (delta: number) => {
      // a change still waiting for its pause is a step of its own: undo goes back from it
      if (pending.current !== null) commit()
      const next = index.current + delta
      if (next < 0 || next >= stack.current.length) return
      index.current = next
      restoring.current = true
      restore(stack.current[next])
      sync()
    },
    [restore, sync, commit],
  )

  const reset = useCallback(() => {
    stack.current = []
    index.current = -1
    sync()
  }, [sync])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      if (editsText(e.target)) return // the field's own undo of the typing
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
    commit, // what waits for its pause becomes a step now
  }
}
