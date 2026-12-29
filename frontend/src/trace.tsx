// The settings of a technique, built from what it declares, and the zone and techniques of
// a Gris tracé couche (CMP-6): a band of grey or a colour of the image, and one or more
// techniques, each with all its settings.
import { Fragment, useState, type ComponentProps, type ReactNode } from 'react'
import type { GeneratorChoice, GeneratorSpec, ParamSpec, ParamValue, Trace } from './api'
import { acts, drawAll, drawValue, toggled } from './chance'
import { defaults } from './couches'
import { ChanceTools, Check, ChoiceField, DiceButton, NumberField, TextField } from './fields'
import { Thumb } from './picker'
import { techniqueThumb } from './techniqueCards'
import { TechniquePicker } from './techniquePicker'
import { fr } from './text'
import { Icon } from './ui'
import { ZoneEditor } from './zone'

/** Settings built from the parameters a generator or a sketch declares. With `onLocks`, each
 * setting but a text has its lock and its dice, which draws it anywhere in its range. */
export function GeneratorFields(props: {
  spec: GeneratorSpec
  values: Record<string, ParamValue>
  onChange: (name: string, v: ParamValue) => void
  mmPerPx: number | null
  locks?: string[]
  onLocks?: (locks: string[]) => void
  editors?: Record<string, (tools: ReactNode) => ReactNode> // in place of the fields of some settings; given the lock and dice
}) {
  const { onLocks } = props
  const tools = (p: ParamSpec) =>
    onLocks && (
      <ChanceTools
        label={p.label}
        locked={Boolean(props.locks?.includes(p.name))}
        onLock={() => onLocks(toggled(props.locks, p.name))}
        onDraw={() => {
          const v = drawValue(p)
          if (v !== undefined) props.onChange(p.name, v)
        }}
      />
    )
  const field = (p: ParamSpec) => {
    const value = props.values[p.name] ?? p.default
    if (p.type === 'bool') {
      return (
        <Check
          key={p.name}
          label={p.label}
          checked={Boolean(value)}
          onChange={(v) => props.onChange(p.name, v)}
          help={p.help || undefined}
          tools={tools(p)}
        />
      )
    }
    if (p.type === 'text') {
      return (
        <TextField
          key={p.name}
          label={p.label}
          value={String(value)}
          onChange={(v) => props.onChange(p.name, v)}
          help={p.help || undefined}
        />
      )
    }
    if (p.choices?.length) {
      return (
        <ChoiceField
          key={p.name}
          label={p.label}
          value={Number(value)}
          min={p.min ?? 1}
          choices={p.choices}
          onChange={(v) => props.onChange(p.name, v)}
          help={p.help || undefined}
          tools={tools(p)}
        />
      )
    }
    // a length in image pixels also shows its size on the paper
    const note = p.unit === 'px' && props.mmPerPx ? `≈ ${fr(Number(value) * props.mmPerPx)} mm` : undefined
    return (
      <NumberField
        key={p.name}
        label={p.label}
        unit={p.unit}
        note={note}
        value={Number(value)}
        step={p.step ?? (p.type === 'int' ? 1 : 0.1)}
        integer={p.type === 'int'}
        min={p.min ?? undefined}
        max={p.max ?? undefined}
        onChange={(v) => props.onChange(p.name, v)}
        help={p.help || undefined}
        tools={tools(p)}
      />
    )
  }
  const { params } = props.spec
  const seen = params.filter((p) => acts(p, props.values, params))
  return (
    <>
      {seen.map((p, i) => (
        <Fragment key={p.name}>
          {p.group && p.group !== seen[i - 1]?.group && <h4 className="group-head">{p.group}</h4>}
          {props.editors?.[p.name]?.(tools(p)) ?? field(p)}
        </Fragment>
      ))}
    </>
  )
}

/** The dice of a block of settings: each one not locked drawn anywhere in its range. */
export function DrawAllButton(props: {
  params: ParamSpec[]
  locks?: string[]
  values?: Record<string, ParamValue>
  text?: string // beside the dice, where there is room for it
  onDraw: (drawn: Record<string, ParamValue>) => void
}) {
  return (
    <DiceButton
      className={props.text ? 'ghost dice' : 'icon dice'}
      text={props.text}
      label="Tirer au hasard tous les réglages non verrouillés (Ctrl+Z revient en arrière)"
      onClick={() => props.onDraw(drawAll(props.params, props.locks, props.values))}
    />
  )
}

/** CMP-6: the zone of a Gris tracé couche and its techniques. */
export function TraceEditor(props: {
  trace: Trace
  onChange: (trace: Trace) => void
  generators: GeneratorSpec[]
  mmPerPx: number | null // the size on paper of a pixel of the grey, for px settings
  zone: Omit<ComponentProps<typeof ZoneEditor>, 'zone' | 'onChange' | 'help'>
  onCompare?: (technique: number | null) => void // every technique in place of one, or added
}) {
  const { trace, generators } = props
  const [folded, setFolded] = useState<Record<number, boolean>>({})
  const [picking, setPicking] = useState<{ anchor: HTMLElement; technique: number | null } | null>(null)
  const set = (patch: Partial<Trace>) => props.onChange({ ...trace, ...patch })
  const setChoice = (g: number, next: GeneratorChoice) =>
    set({ generators: trace.generators.map((c, k) => (k === g ? next : c)) })

  return (
    <>
      <h3 className="inspector-sub" data-tip="La partie de l’image que cette couche dessine : une bande de gris, ou une couleur.">Zone</h3>
      <ZoneEditor
        {...props.zone}
        zone={trace}
        onChange={(z) => set(z)}
        help="Les gris que cette couche dessine, du noir (0 %) au blanc (100 %), sur l’histogramme de l’image : 0 à 100 % gardent tout, 30 à 70 % les tons moyens. La pipette les prend sur l’image. La zone est aussi la surface de la couche pour les modes Cache, Masque et Évide."
      />

      <h3 className="inspector-sub" data-tip="Comment le gris devient des traits : hachures, points, contours… Plusieurs peuvent se cumuler.">Techniques</h3>
      {trace.generators.map((choice, g) => {
        const spec = generators.find((s) => s.id === choice.id)
        const fold = folded[g] ?? g > 0
        return (
          <div className={`technique${fold ? ' folded' : ''}`} key={g}>
            <div className="technique-head">
              <button
                type="button"
                className="icon disclosure"
                onClick={() => setFolded({ ...folded, [g]: !fold })}
                title={fold ? 'Déplier les réglages' : 'Replier les réglages'}
                aria-label={fold ? 'Déplier' : 'Replier'}
                aria-expanded={!fold}
              >
                <Icon name={fold ? 'chevronRight' : 'chevronDown'} size={13} />
              </button>
              <button
                type="button"
                className="technique-change"
                onClick={(e) => setPicking({ anchor: e.currentTarget, technique: g })}
                title="Changer de technique"
              >
                <Thumb thumb={techniqueThumb(choice.id)} className="mini" />
                <span className="technique-name">{spec?.name ?? choice.id}</span>
                <span className="chevron" aria-hidden="true" />
              </button>
              {spec && (
                <DrawAllButton
                  params={spec.params}
                  locks={choice.locks}
                  onDraw={(drawn) => setChoice(g, { ...choice, params: { ...choice.params, ...drawn } })}
                />
              )}
              <button
                type="button"
                className="icon danger"
                disabled={trace.generators.length === 1}
                onClick={() => set({ generators: trace.generators.filter((_, k) => k !== g) })}
                title="Retirer cette technique"
                aria-label="Retirer cette technique"
              >
                <Icon name="close" size={13} />
              </button>
            </div>
            {spec && !fold && (
              <div className="technique-body">
                <p className="technique-desc">{spec.description}</p>
                <GeneratorFields
                  spec={spec}
                  values={choice.params}
                  mmPerPx={props.mmPerPx}
                  onChange={(name, v) => setChoice(g, { ...choice, params: { ...choice.params, [name]: v } })}
                  locks={choice.locks}
                  onLocks={(locks) => setChoice(g, { ...choice, locks })}
                />
              </div>
            )}
          </div>
        )
      })}
      <button
        type="button"
        className="ghost add wide"
        disabled={!generators.length}
        onClick={(e) => setPicking({ anchor: e.currentTarget, technique: null })}
        title="Cumuler une autre technique dans cette couche, par exemple des contours et des hachures"
      >
        <Icon name="plus" /> Technique
      </button>

      {picking && (
        <TechniquePicker
          anchor={picking.anchor}
          generators={generators}
          title={picking.technique === null ? 'Ajouter une technique' : 'Changer de technique'}
          value={picking.technique === null ? undefined : trace.generators[picking.technique]?.id}
          onClose={() => setPicking(null)}
          onPick={(id) => {
            const spec = generators.find((s) => s.id === id)
            if (!spec) return
            const t = picking.technique
            if (t === null) {
              set({ generators: [...trace.generators, defaults(spec)] })
              setFolded({ ...folded, [trace.generators.length]: false })
            } else if (trace.generators[t]?.id !== id) {
              setChoice(t, defaults(spec))
            }
          }}
          onCompare={props.onCompare ? () => props.onCompare?.(picking.technique) : undefined}
        />
      )}
    </>
  )
}
