// APE-9: the preview alone on the whole screen. The page also asks the browser for its own
// full screen; if the browser refuses, the preview still fills the window. Leaving the
// browser's full screen (Échap) leaves the mode too.
import { useCallback, useEffect, useState } from 'react'

export function useFullscreen() {
  const [on, setOn] = useState(false)

  useEffect(() => {
    const sync = () => {
      if (!document.fullscreenElement) setOn(false)
    }
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])

  const set = useCallback((next: boolean) => {
    setOn(next)
    if (next && !document.fullscreenElement) {
      document.documentElement.requestFullscreen?.().catch(() => undefined)
    } else if (!next && document.fullscreenElement) {
      document.exitFullscreen().catch(() => undefined)
    }
  }, [])

  return [on, set] as const
}
