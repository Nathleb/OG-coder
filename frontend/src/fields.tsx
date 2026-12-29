// Form fields: a label, a slider when the range is known, a number, and a description
// folded behind an info button (shown for every field when the help is turned on).
import { useId, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { fr, parseNumber } from './text'
import { Icon } from './ui'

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
      title="Garder l'aide affichée sous le réglage"
    >
      ?
    </button>
  )
}

/** A number typed with a decimal comma or point, shown with a comma; the arrow keys step it.
 * A typed value is kept within min and max (and whole when `integer`): the field shows it
 * once left or validated with Entrée. */
export function NumberInput(props: {
  value: number
  onChange: (v: number) => void
  step?: number
  min?: number
  max?: number
  integer?: boolean
  id?: string
  label?: string
  className?: string
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const step = props.step ?? 1
  const digits = Math.max(decimals(step), 2)
  const clamp = (v: number) =>
    Math.min(props.max ?? Infinity, Math.max(props.min ?? -Infinity, props.integer ? Math.round(v) : v))
  return (
    <input
      id={props.id}
      className={`number${props.className ? ` ${props.className}` : ''}`}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      spellCheck={false}
      aria-label={props.label}
      value={draft ?? fr(props.value, Math.max(digits, 4), false)}
      onChange={(e) => {
        setDraft(e.target.value)
        const v = parseNumber(e.target.value)
        if (v !== null) props.onChange(clamp(v))
      }}
      onBlur={() => setDraft(null)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') setDraft(null)
        if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
        e.preventDefault()
        const delta = (e.key === 'ArrowUp' ? 1 : -1) * step * (e.shiftKey ? 10 : 1)
        setDraft(null)
        props.onChange(Number(clamp(props.value + delta).toFixed(digits)))
      }}
    />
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
  integer?: boolean // a whole number (an int setting of the API)
  tools?: ReactNode // buttons after the label, such as its lock and dice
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
        <label htmlFor={id} data-tip={props.help}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        {props.tools}
        <span className="input-unit">
          <NumberInput
            id={id}
            value={props.value}
            step={step}
            min={min}
            max={max}
            integer={props.integer}
            onChange={commit}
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

/** Two values on one scale, low and high, as a slider with two handles over a background
 * (the grey zone of a layer over a gradient from black to white). */
export function RangeField(props: {
  label: string
  low: number
  high: number
  onChange: (low: number, high: number) => void
  min?: number
  max?: number
  step?: number
  unit?: string
  help?: string
  track?: string // CSS background of the track
  histogram?: number[] // how many values fall in each part of the range, drawn on the track
  extra?: ReactNode // under the track
}) {
  const [open, setOpen] = useState(false)
  const min = props.min ?? 0
  const max = props.max ?? 100
  const step = props.step ?? 1
  const unit = props.unit ? `\u202f${props.unit}` : ''
  const pos = (v: number) => `${((v - min) / (max - min)) * 100}%`
  return (
    <div className={`setting range-setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <span className="range-label" data-tip={props.help}>
          {props.label} : <strong>{fr(props.low, 1)}{unit}</strong> à <strong>{fr(props.high, 1)}{unit}</strong>
        </span>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
      </div>
      <div
        className={`range2${props.histogram ? ' hist' : ''}`}
        style={{ '--lo': pos(props.low), '--hi': pos(props.high), '--track': props.track } as CSSProperties}
      >
        {props.histogram && <Bars values={props.histogram} />}
        <span className="range2-track" aria-hidden="true" />
        <span className="range2-veil lo" aria-hidden="true" />
        <span className="range2-veil hi" aria-hidden="true" />
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={props.low}
          // two handles on the same value: the one that can still move is on top
          style={{ zIndex: props.low > (min + max) / 2 ? 2 : 0 }}
          aria-label={`${props.label} : de`}
          onChange={(e) => props.onChange(Math.min(e.target.valueAsNumber, props.high), props.high)}
        />
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={props.high}
          style={{ zIndex: 1 }}
          aria-label={`${props.label} : à`}
          onChange={(e) => props.onChange(props.low, Math.max(e.target.valueAsNumber, props.low))}
        />
      </div>
      {props.extra}
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}

/** A histogram filling its box, the tallest bar at the top; a square root shows the small
 * counts next to a large one. */
function Bars({ values }: { values: number[] }) {
  const top = Math.sqrt(Math.max(...values, 1e-9))
  const w = 100 / values.length
  return (
    <svg className="range2-bars" viewBox="0 0 100 100" preserveAspectRatio="none">
      {values.map((v, i) => {
        const h = (Math.sqrt(v) / top) * 100
        return h > 0 ? <rect key={i} x={i * w} y={100 - h} width={w} height={h} /> : null
      })}
    </svg>
  )
}

/** One choice among a few, as a row of buttons; each may have an icon. */
export function Segmented<T extends string>(props: {
  label: string
  value: T
  options: { id: T; label: string; icon?: ReactNode; hint?: string }[]
  onChange: (v: T) => void
  help?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <span data-tip={props.help}>{props.label}</span>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
      </div>
      <div className="segmented" role="radiogroup" aria-label={props.label}>
        {props.options.map((o) => (
          <button
            key={o.id}
            type="button"
            role="radio"
            aria-checked={o.id === props.value}
            className={o.id === props.value ? 'on' : ''}
            onClick={() => props.onChange(o.id)}
            title={o.hint}
          >
            {o.icon}
            <span>{o.label}</span>
          </button>
        ))}
      </div>
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}

/** A seed: its number and a dice button that draws a new one. */
export function SeedField(props: { label: string; value: number; max: number; onChange: (v: number) => void; help?: string }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <label htmlFor={id} data-tip={props.help}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        <span className="input-unit seed">
          <NumberInput id={id} value={props.value} step={1} min={0} max={props.max} integer onChange={props.onChange} />
          <DiceButton onClick={() => props.onChange(Math.floor(Math.random() * (props.max + 1)))} />
        </span>
      </div>
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}

export function DiceButton(props: { onClick: () => void; label?: string; text?: string; className?: string }) {
  const label = props.label ?? 'Nouvelle graine'
  return (
    <button
      type="button"
      className={props.className ?? 'icon dice'}
      onClick={props.onClick}
      title={label}
      aria-label={props.text ?? label}
    >
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
        <rect x="2" y="2" width="12" height="12" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
        <circle cx="5.3" cy="5.3" r="1.1" fill="currentColor" />
        <circle cx="10.7" cy="10.7" r="1.1" fill="currentColor" />
        <circle cx="8" cy="8" r="1.1" fill="currentColor" />
        <circle cx="10.7" cy="5.3" r="1.1" fill="currentColor" />
        <circle cx="5.3" cy="10.7" r="1.1" fill="currentColor" />
      </svg>
      {props.text}
    </button>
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
  tools?: ReactNode
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <label htmlFor={id} data-tip={props.help}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        {props.tools}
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
export function Help({ text, children, tools }: { text?: string; children: ReactNode; tools?: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`setting${open ? ' help-open' : ''}`}>
      <div className="field">
        {children}
        {text && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={text.slice(0, 30)} />}
        {tools}
      </div>
      {text && <p className="help">{text}</p>}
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
  tools?: ReactNode
}) {
  const check = (
    <label className="check" title={props.hint}>
      <input
        type="checkbox"
        role="switch"
        checked={props.checked}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      <span data-tip={props.help}>{props.label}</span>
    </label>
  )
  return props.help || props.tools ? (
    <Help text={props.help} tools={props.tools}>
      {check}
    </Help>
  ) : (
    check
  )
}

/** The lock and dice of a setting, shown when the pointer is over it; a locked setting
 * keeps its lock in sight. Chance leaves a locked setting alone. */
export function ChanceTools(props: { label: string; locked: boolean; onLock: () => void; onDraw?: () => void }) {
  return (
    <span className={`chance${props.locked ? ' locked' : ''}`}>
      <button
        type="button"
        className={`tool lock${props.locked ? ' on' : ''}`}
        onClick={props.onLock}
        aria-pressed={props.locked}
        title={props.locked ? 'Verrouillé : le hasard le garde. Cliquer pour le déverrouiller' : 'Verrouiller : le hasard le gardera'}
        aria-label={`${props.locked ? 'Déverrouiller' : 'Verrouiller'} : ${props.label}`}
      >
        <Icon name={props.locked ? 'lock' : 'unlock'} size={13} />
      </button>
      {props.onDraw && (
        <DiceButton className="tool dice" onClick={props.onDraw} label={`Tirer au hasard : ${props.label}`} />
      )}
    </span>
  )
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
const MAX_TEXT = 100_000 // characters of a text setting, as MAX_TEXT in backend generators.py

/** A text file, read as UTF-8, or as Windows-1252 when it is not valid UTF-8. */
async function readText(file: File): Promise<string> {
  const bytes = await file.arrayBuffer()
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('windows-1252').decode(bytes)
  }
}

export function TextField(props: { label: string; value: string; onChange: (v: string) => void; help?: string }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const [over, setOver] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const load = async (f: File | undefined) => {
    if (!f) return
    const text = (await readText(f)).replace(/\r\n?/g, '\n')
    props.onChange(text.slice(0, MAX_TEXT))
    const count = Math.min(text.length, MAX_TEXT).toLocaleString('fr-FR')
    setNote(
      text.length > MAX_TEXT
        ? `${f.name} : ${count} premiers caractères gardés sur ${text.length.toLocaleString('fr-FR')}.`
        : `${f.name} : ${count} caractères.`,
    )
  }
  return (
    <div className={`setting text-setting${open ? ' help-open' : ''}`}>
      <div className="field">
        <label htmlFor={id} data-tip={props.help}>{props.label}</label>
        {props.help && <InfoButton open={open} onToggle={() => setOpen((o) => !o)} label={props.label} />}
        <button
          type="button"
          className="text-file"
          title="Remplacer le texte par le contenu d'un fichier .txt (ou le déposer sur le champ)"
          onClick={() => file.current?.click()}
        >
          Fichier…
        </button>
        <input
          ref={file}
          type="file"
          accept=".txt,.md,.csv,text/plain"
          hidden
          onChange={(e) => {
            void load(e.target.files?.[0])
            e.target.value = ''
          }}
        />
      </div>
      <textarea
        id={id}
        className={over ? 'drop-over' : undefined}
        rows={Math.min(6, Math.max(1, props.value.split('\n').length))}
        value={props.value}
        maxLength={MAX_TEXT}
        spellCheck={false}
        onChange={(e) => {
          setNote('')
          props.onChange(e.target.value)
        }}
        onDragOver={(e) => {
          if (!e.dataTransfer.types.includes('Files')) return
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          const f = e.dataTransfer.files[0]
          setOver(false)
          if (!f) return
          e.preventDefault()
          e.stopPropagation() // not an import of the whole window
          void load(f)
        }}
      />
      {note && <p className="muted small">{note}</p>}
      {props.help && <p className="help">{props.help}</p>}
    </div>
  )
}
