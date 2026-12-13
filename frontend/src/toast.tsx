// A short message at the bottom of the window; with actions (Annuler, Ouvrir le carnet) it
// stays longer and takes clicks.
import { useEffect } from 'react'

export interface ToastAction {
  label: string
  run: () => void
}

export interface ToastMessage {
  id: number
  text: string
  actions?: ToastAction[]
}

const PLAIN_MS = 3300
const WITH_ACTIONS_MS = 7000

export function Toast({ toast, onClose }: { toast: ToastMessage; onClose: () => void }) {
  const actions = toast.actions ?? []
  useEffect(() => {
    const timer = setTimeout(onClose, actions.length ? WITH_ACTIONS_MS : PLAIN_MS)
    return () => clearTimeout(timer)
  }, [toast.id, actions.length, onClose])
  return (
    <div className={`toast${actions.length ? ' with-actions' : ''}`} role="status">
      <span>{toast.text}</span>
      {actions.map((a) => (
        <button
          key={a.label}
          className="toast-action"
          onClick={() => {
            a.run()
            onClose()
          }}
        >
          {a.label}
        </button>
      ))}
      {actions.length > 0 && (
        <button className="toast-close" onClick={onClose} aria-label="Fermer le message" title="Fermer">
          ✕
        </button>
      )}
    </div>
  )
}
