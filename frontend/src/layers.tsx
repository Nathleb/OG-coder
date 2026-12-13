// Layers of an image document: a zone of grey, optionally a colour, and one or more
// techniques each (GEN-3, GEN-4, GEN-12); the list order is the drawing order (CAL-1).
import { useState } from 'react'
import type { GeneratorChoice, GeneratorSpec, LayerSettings, ParamSpec, ParamValue } from './api'
import { Check, ChoiceField, NumberField, TextField } from './fields'
import { LAYER_COLORS } from './geometry'
import { defaults, newLayer } from './layerDefaults'
import { TechniquePicker } from './techniquePicker'

/** Settings built from the parameters a generator or a sketch declares (GEN-1, GNR-3). */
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
          help={p.help}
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
          help={p.help}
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
          help={p.help}
        />
      )
    }
    // a length in image pixels also shows its size on the paper
    const note = p.unit === 'px' && props.mmPerPx ? `≈ ${(Number(value) * props.mmPerPx).toFixed(2)} mm` : undefined
    return (
      <NumberField
        key={p.name}
        label={p.label}
        unit={p.unit}
        note={note}
        value={Number(value)}
        step={p.step ?? (p.type === 'int' ? 1 : 0.1)}
        min={p.min ?? undefined}
        max={p.max ?? undefined}
        onChange={(v) => props.onChange(p.name, v)}
        help={p.help}
      />
    )
  }
  return <>{props.spec.params.map(field)}</>
}

export function LayersEditor(props: {
  layers: LayerSettings[]
  onChange: (layers: LayerSettings[]) => void
  generators: GeneratorSpec[]
  mmPerPx: number | null
  onSeparate: (count: number) => Promise<void> // GEN-12
}) {
  const { layers, generators } = props
  const [colorCount, setColorCount] = useState(3)
  const [separating, setSeparating] = useState(false)
  const update = (i: number, layer: LayerSettings) => props.onChange(layers.map((l, k) => (k === i ? layer : l)))
  const move = (i: number, delta: number) => {
    const next = [...layers]
    const [item] = next.splice(i, 1)
    next.splice(i + delta, 0, item)
    props.onChange(next)
  }
  return (
    <>
      {layers.map((layer, i) => (
        <div className="layer" key={i}>
          <div className="layer-head">
            <span
              className="layer-dot"
              style={{ background: layer.color ?? LAYER_COLORS[i % LAYER_COLORS.length] }}
              aria-hidden="true"
            />
            <input
              className="layer-name"
              value={layer.name}
              onChange={(e) => update(i, { ...layer, name: e.target.value })}
              aria-label="Nom du calque"
            />
            <span className="icon-group">
              <button className="icon" disabled={i === 0} onClick={() => move(i, -1)} title="Tracer plus tôt">
                ↑
              </button>
              <button
                className="icon"
                disabled={i === layers.length - 1}
                onClick={() => move(i, 1)}
                title="Tracer plus tard"
              >
                ↓
              </button>
              <button
                className="icon danger"
                disabled={layers.length === 1}
                onClick={() => props.onChange(layers.filter((_, k) => k !== i))}
                title="Supprimer le calque"
              >
                ✕
              </button>
            </span>
          </div>
          <NumberField
            label="Plus sombre que"
            unit="%"
            step={5}
            max={100}
            value={layer.darker_than}
            onChange={(v) => update(i, { ...layer, darker_than: v })}
            help="Zone du calque (GEN-4) : seuls les gris plus sombres que cette valeur comptent. 100 : toute l'image."
          />
          <NumberField
            label="Plus clair que"
            unit="%"
            step={5}
            max={100}
            value={layer.lighter_than}
            onChange={(v) => update(i, { ...layer, lighter_than: v })}
            help="Et plus clairs que celle-ci. Par exemple 70 et 30 réservent le calque aux tons moyens. 0 : sans limite."
          />
          <div className="row layer-color">
            <Check
              label="Couleur"
              checked={Boolean(layer.color)}
              onChange={(v) => update(i, { ...layer, color: v ? '#000000' : null })}
              hint="GEN-12 : le calque ne garde que les pixels plus proches de sa couleur que de celles des autres calques et du papier"
            />
            {layer.color && (
              <input
                type="color"
                value={layer.color}
                onChange={(e) => update(i, { ...layer, color: e.target.value })}
                aria-label="Couleur du calque"
              />
            )}
          </div>
          {layer.generators.map((choice, g) => {
            const spec = generators.find((s) => s.id === choice.id)
            const setChoice = (next: GeneratorChoice) =>
              update(i, { ...layer, generators: layer.generators.map((c, k) => (k === g ? next : c)) })
            return (
              <div className="technique" key={g}>
                <div className="technique-head">
                  <TechniquePicker
                    generators={generators}
                    value={choice.id}
                    onChange={(id) => {
                      const next = generators.find((s) => s.id === id)
                      if (next) setChoice(defaults(next))
                    }}
                  />
                  <button
                    className="icon danger"
                    disabled={layer.generators.length === 1}
                    onClick={() => update(i, { ...layer, generators: layer.generators.filter((_, k) => k !== g) })}
                    title="Retirer cette technique"
                  >
                    ✕
                  </button>
                </div>
                {spec && (
                  <>
                    <p className="technique-desc">{spec.description}</p>
                    <GeneratorFields
                      spec={spec}
                      values={choice.params}
                      mmPerPx={props.mmPerPx}
                      onChange={(name, v) => setChoice({ ...choice, params: { ...choice.params, [name]: v } })}
                    />
                  </>
                )}
              </div>
            )
          })}
          <button
            className="ghost add"
            disabled={!generators.length}
            onClick={() => update(i, { ...layer, generators: [...layer.generators, defaults(generators[0])] })}
            title="GEN-3 : cumuler une autre technique dans ce calque, par exemple des contours et des hachures"
          >
            + Technique
          </button>
        </div>
      ))}
      <button
        className="ghost add wide"
        onClick={() => props.onChange([...layers, newLayer(layers.length + 1, generators[0])])}
      >
        + Calque
      </button>
      <p className="help">
        Chaque calque a sa zone de gris et ses techniques, cumulées (contours et hachures par exemple). Les calques
        sont tracés dans l'ordre de la liste.
      </p>
      <div className="row separate">
        <NumberField
          label="Couleurs"
          step={1}
          min={1}
          max={12}
          slider={false}
          value={colorCount}
          onChange={setColorCount}
        />
        <button
          disabled={separating}
          onClick={() => {
            setSeparating(true)
            void props.onSeparate(colorCount).finally(() => setSeparating(false))
          }}
        >
          {separating ? 'Séparation…' : 'Séparer les couleurs'}
        </button>
      </div>
      <p className="help">
        GEN-12 : remplace les calques par un calque par couleur dominante de l'image, le papier mis à part, avec les
        techniques du premier calque. Ctrl+Z revient en arrière.
      </p>
    </>
  )
}
