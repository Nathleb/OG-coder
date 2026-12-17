// The settings of a technique, built from what it declares, and the zone and techniques of
// a Gris tracé couche (CMP-6): a band of grey or a colour of the image, and one or more
// techniques of the Tracés step, each with all its settings.
import { useState } from 'react'
import type { GeneratorChoice, GeneratorSpec, ParamSpec, ParamValue, Trace } from './api'
import { defaults } from './couches'
import { Check, ChoiceField, NumberField, RangeField, TextField } from './fields'
import { Thumb } from './picker'
import { techniqueThumb } from './techniqueCards'
import { TechniquePicker } from './techniquePicker'
import { fr } from './text'
import { Icon } from './ui'

/** Settings built from the parameters a generator or a sketch declares. */
export function GeneratorFields(props: {
  spec: GeneratorSpec
  values: Record<string, ParamValue>
  onChange: (name: string, v: ParamValue) => void
  mmPerPx: number | null
}) {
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
      />
    )
  }
  return <>{props.spec.params.map(field)}</>
}

/** CMP-6: the zone of a Gris tracé couche and its techniques. */
export function TraceEditor(props: {
  trace: Trace
  onChange: (trace: Trace) => void
  generators: GeneratorSpec[]
  mmPerPx: number | null // the size on paper of a pixel of the grey, for px settings
  withColor: boolean // a colour of the image can be its zone (GEN-12)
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
      <h3 className="inspector-sub">Zone</h3>
      <RangeField
        label="Tons dessinés"
        unit="%"
        low={trace.lighter_than}
        high={trace.darker_than}
        step={1}
        track="linear-gradient(to right, #111, #fff)"
        onChange={(low, high) => set({ lighter_than: low, darker_than: high })}
        help="Les gris que cette couche dessine, du noir (0 %) au blanc (100 %). 0 à 100 % : tout le gris ; 30 à 70 % réservent la couche aux tons moyens. La zone est aussi sa surface pour les modes Cache, Masque et Évide."
      />
      {props.withColor && (
        <div className="field layer-color">
          <Check
            label="Couleur"
            checked={Boolean(trace.color)}
            onChange={(v) => set({ color: v ? '#000000' : null })}
            hint="La couche ne garde que les points de l'image plus proches de sa couleur que de celles des autres couches et du papier"
          />
          {trace.color && (
            <input
              type="color"
              value={trace.color}
              onChange={(e) => set({ color: e.target.value })}
              aria-label="Couleur de la zone"
            />
          )}
        </div>
      )}

      <h3 className="inspector-sub">Techniques</h3>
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
