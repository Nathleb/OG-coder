// Form fields with their description underneath.
import type { ReactNode } from 'react'

export function NumberField(props: {
  label: string
  value: number
  onChange: (v: number) => void
  step?: number
  min?: number
  max?: number
  unit?: string
  hint?: string
  help?: string
}) {
  const field = (
    <label className="field" title={props.hint}>
      <span>{props.label}</span>
      <span className="input-unit">
        <input
          type="number"
          value={props.value}
          step={props.step ?? 0.1}
          min={props.min ?? 0}
          max={props.max}
          onChange={(e) => {
            const v = e.target.valueAsNumber
            if (!Number.isNaN(v)) props.onChange(v)
          }}
        />
        {props.unit && <small>{props.unit}</small>}
      </span>
    </label>
  )
  return props.help ? <Help text={props.help}>{field}</Help> : field
}

/** A setting with its description shown underneath. */
export function Help({ text, children }: { text: string; children: ReactNode }) {
  return (
    <div className="setting">
      {children}
      <p className="help">{text}</p>
    </div>
  )
}

export function Check(props: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  hint?: string
  help?: string
}) {
  const check = (
    <label className="check" title={props.hint}>
      <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} />
      {props.label}
    </label>
  )
  return props.help ? <Help text={props.help}>{check}</Help> : check
}
