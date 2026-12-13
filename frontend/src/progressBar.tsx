// A loading bar: filled to `fraction` when the stage says how far it is, otherwise a moving
// stripe that shows the computation is alive.
import type { CSSProperties } from 'react'

export function ProgressBar({ fraction, label }: { fraction: number | null | undefined; label?: string }) {
  const known = fraction !== null && fraction !== undefined
  return (
    <div
      className={`pbar${known ? '' : ' indeterminate'}`}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={known ? Math.round(fraction * 100) : undefined}
      style={known ? ({ '--p': Math.min(1, Math.max(0, fraction)) } as CSSProperties) : undefined}
    >
      <span />
    </div>
  )
}
