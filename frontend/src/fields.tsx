// Form fields: a label, a slider when the range is known, a number, and a description
// folded behind an info button (shown for every field when the help is turned on).
import { useId, useState, type CSSProperties, type ReactNode } from 'react'

const SLIDER_MAX_STEPS = 2000 // beyond this many steps a slider is too coarse to be useful

function decimals(step: number): number {
  const s = String(step)
  return s.includes('.') ? s.length - s.indexOf('.') - 1 : 0
}

function InfoButton({ open, onToggle, label }: { open: boolean; onToggle: () => void; label: string }) {
  return (
    <button
      type="button"
      className={`info${open ? ' open' : ''}`}
      onClick={onToggle}
      aria-expanded={open}
      aria-label={`Aide : ${label}`}
      title="Afficher l'aide"
    >
      ?
    </button>
  )
}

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
  slider?: boolean // false: number only, even with a known range
  note?: string // a short equivalent shown beside the slider, e.g. a size in mm
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const step = props.step ?? 0.1
  const min = props.min ?? 0
  const { max } = props
  const withSlider =
    props.slider !== false && max !== undefined && max > min && (max - min) / step <= SLIDER_MAX_STEPS
  const commit = (v: number) => {
    if (Number.isNaN(v)) return
    props.onChange(Number(v.toFixed(Math.max(decimals(step), 2))))
  }
  const fill = withSlider ? ((Math.min(Math.max(props.value, min), max) - min) / (max - min)) * 100 : 0
  return (
    <div className={`setting${open ? ' help-open' : ''}`} title={props.hint}>
      <div className="field">
        <label htmlFor={id}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        <span className="input-unit">
          <input
            id={id}
            type="number"
            value={props.value}
            step={step}
            min={min}
            max={max}
            onChange={(e) => commit(e.target.valueAsNumber)}
          />
          {props.unit && <small>{props.unit}</small>}
        </span>
      </div>
      {withSlider && (
        <div className="slider-row">
        <input
          className="slider"
          type="range"
          min={min}
          max={max}
          step={step}
          value={props.value}
          style={{ '--fill': `${fill}%` } as CSSProperties}
          onChange={(e) => commit(e.target.valueAsNumber)}
          aria-label={props.label}
          tabIndex={-1}
        />
        {props.note && <small className="note">{props.note}</small>}
        </div>
      )}
      {!withSlider && props.note && <small className="note">{props.note}</small>}
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}

/** A setting with named values: an int from `min`, shown as a list of names. */
export function ChoiceField(props: {
  label: string
  value: number
  min: number
  choices: string[]
  onChange: (v: number) => void
  help?: string
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <label htmlFor={id}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        <select
          id={id}
          className="choice"
          value={props.value}
          onChange={(e) => props.onChange(Number(e.target.value))}
        >
          {props.choices.map((name, i) => (
            <option key={name} value={props.min + i}>
              {name}
            </option>
          ))}
        </select>
      </div>
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}

/** A setting with its description, folded behind an info button. */
export function Help({ text, children }: { text: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        {children}
        <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={text.slice(0, 30)} />
      </div>
      <p className="help">{text}</p>
    </div>
  )
}

/** A switch. */
export function Check(props: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  hint?: string
  help?: string
}) {
  const check = (
    <label className="check" title={props.hint}>
      <input
        type="checkbox"
        role="switch"
        checked={props.checked}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      <span>{props.label}</span>
    </label>
  )
  return props.help ? <Help text={props.help}>{check}</Help> : check
}

/** A toggle shaped like a pill, for the view options above the preview. */
export function Chip(props: {
  label: ReactNode
  on: boolean
  onChange: (v: boolean) => void
  hint?: string
  dot?: string // colour of a dot before the label
}) {
  return (
    <button
      type="button"
      className={`chip${props.on ? ' on' : ''}`}
      aria-pressed={props.on}
      onClick={() => props.onChange(!props.on)}
      title={props.hint}
    >
      {props.dot && <span className="dot" style={{ background: props.dot }} />}
      {props.label}
    </button>
  )
}

/** A text setting: a few lines of text, such as the words an effect draws. */
export function TextField(props: { label: string; value: string; onChange: (v: string) => void; help?: string }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting text-setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <label htmlFor={id}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
      </div>
      <textarea
        id={id}
        rows={Math.min(6, Math.max(1, props.value.split('\n').length))}
        value={props.value}
        spellCheck={false}
        onChange={(e) => props.onChange(e.target.value)}
      />
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}
