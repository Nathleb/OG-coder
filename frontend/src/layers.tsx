// Layers of an image document: a zone of grey, optionally a colour, and one or more
// techniques each; the list order is the drawing order. The outline lists the layers in
// compact rows, the inspector under it shows the settings of the selected one.
import { useState } from 'react'
import type { GeneratorChoice, GeneratorSpec, LayerSettings, ParamSpec, ParamValue } from './api'
import { Check, ChoiceField, NumberField, RangeField, TextField } from './fields'
import { MoreMenu } from './floating'
import { LAYER_COLORS } from './geometry'
import { defaults, newLayer } from './layerDefaults'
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
        min={p.min ?? undefined}
        max={p.max ?? undefined}
        onChange={(v) => props.onChange(p.name, v)}
        help={p.help || undefined}
      />
    )
  }
  return <>{props.spec.params.map(field)}</>
}

/** The techniques of a layer in a few words: "Hachures tonales + Contours par seuil". */
function summary(layer: LayerSettings, generators: GeneratorSpec[]): string {
  if (!layer.generators.length) return 'Aucune technique'
  return layer.generators.map((c) => generators.find((g) => g.id === c.id)?.name ?? c.id).join(' + ')
}

function move<T>(list: T[], i: number, delta: number): T[] {
  const next = [...list]
  const [item] = next.splice(i, 1)
  next.splice(i + delta, 0, item)
  return next
}

const COLOR_COUNTS = Array.from({ length: 11 }, (_, i) => i + 2)

export function LayersEditor(props: {
  layers: LayerSettings[]
  onChange: (layers: LayerSettings[]) => void
  generators: GeneratorSpec[]
  mmPerPx: number | null
  onSeparate: (count: number) => Promise<void>
  selected: number
  onSelect: (index: number) => void
  onToggleVisible: (id: number) => void // APE-3, by layer id (its position from 1)
  onCompare: (layer: number, technique: number | null) => void // every technique on the image
}) {
  const { layers, generators } = props
  const [colorCount, setColorCount] = useState(3)
  const [separating, setSeparating] = useState(false)
  const [folded, setFolded] = useState<Record<string, boolean>>({})
  const [picking, setPicking] = useState<{ anchor: HTMLElement; technique: number | null } | null>(null)
  const index = Math.min(Math.max(props.selected, 0), layers.length - 1)
  const layer = layers[index]
  const update = (i: number, next: LayerSettings) => props.onChange(layers.map((l, k) => (k === i ? next : l)))
  const colorOf = (l: LayerSettings, i: number) => l.pen?.color || l.color || LAYER_COLORS[i % LAYER_COLORS.length]

  const setChoice = (g: number, next: GeneratorChoice) =>
    update(index, { ...layer, generators: layer.generators.map((c, k) => (k === g ? next : c)) })

  return (
    <>
      <div className="outline-head">
        <h2>Calques</h2>
        <button
          type="button"
          className="ghost small-add"
          onClick={() => {
            props.onChange([...layers, newLayer(layers.length + 1, generators[0])])
            props.onSelect(layers.length)
          }}
          title="Un calque de plus, tracé après les autres"
        >
          <Icon name="plus" size={13} /> Calque
        </button>
      </div>
      <div className="outline" role="listbox" aria-label="Calques">
        {layers.map((l, i) => {
          const id = i + 1
          const off = l.hidden === true
          return (
            <div
              key={i}
              role="option"
              aria-selected={i === index}
              tabIndex={0}
              className={`outline-row${i === index ? ' selected' : ''}${off ? ' off' : ''}`}
              onClick={() => props.onSelect(i)}
              onKeyDown={(e) => {
                if (e.target !== e.currentTarget) return
                if (e.key === 'ArrowDown' && i < layers.length - 1) props.onSelect(i + 1)
                if (e.key === 'ArrowUp' && i > 0) props.onSelect(i - 1)
              }}
            >
              <button
                type="button"
                className="icon eye"
                onClick={(e) => {
                  e.stopPropagation()
                  props.onToggleVisible(id)
                }}
                title={off ? "Montrer le calque dans l'aperçu" : "Cacher le calque dans l'aperçu"}
                aria-label={off ? 'Montrer le calque' : 'Cacher le calque'}
                aria-pressed={!off}
              >
                <Icon name={off ? 'eyeOff' : 'eye'} />
              </button>
              <span className="layer-dot" style={{ background: colorOf(l, i) }} aria-hidden="true" />
              <span className="row-text">
                <span className="row-name">{l.name}</span>
                <span className="row-sub">{summary(l, generators)}</span>
              </span>
              <MoreMenu
                title={`Actions du calque ${l.name}`}
                actions={[
                  {
                    label: 'Dupliquer',
                    onClick: () => {
                      props.onChange([...layers.slice(0, i + 1), { ...l, name: `${l.name} (copie)` }, ...layers.slice(i + 1)])
                      props.onSelect(i + 1)
                    },
                  },
                  {
                    label: 'Monter (tracé plus tôt)',
                    disabled: i === 0,
                    onClick: () => {
                      props.onChange(move(layers, i, -1))
                      props.onSelect(i - 1)
                    },
                  },
                  {
                    label: 'Descendre (tracé plus tard)',
                    disabled: i === layers.length - 1,
                    onClick: () => {
                      props.onChange(move(layers, i, 1))
                      props.onSelect(i + 1)
                    },
                  },
                  {
                    label: 'Supprimer',
                    danger: true,
                    disabled: layers.length === 1,
                    onClick: () => {
                      props.onChange(layers.filter((_, k) => k !== i))
                      props.onSelect(Math.max(0, i === index ? i - 1 : index > i ? index - 1 : index))
                    },
                  },
                ]}
              />
            </div>
          )
        })}
      </div>
      <div className="outline-actions">
        <span className="split-button">
          <button
            type="button"
            disabled={separating}
            onClick={() => {
              setSeparating(true)
              void props.onSeparate(colorCount).finally(() => setSeparating(false))
            }}
            title="Remplace les calques par un calque par couleur dominante de l'image, le papier mis à part, avec les techniques du premier calque. Ctrl+Z revient en arrière."
          >
            {separating ? 'Séparation…' : 'Séparer les couleurs'}
          </button>
          <select
            value={colorCount}
            onChange={(e) => setColorCount(Number(e.target.value))}
            aria-label="Nombre de couleurs"
            title="Nombre de couleurs"
          >
            {COLOR_COUNTS.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </span>
      </div>
      <p className="help">
        Chaque calque a sa zone de gris et ses techniques, cumulées (contours et hachures par exemple). Les calques
        sont tracés dans l'ordre de la liste.
      </p>

      {layer && (
        <div className="inspector" aria-label={`Réglages du calque ${layer.name}`}>
          <div className="inspector-name">
            <span className="layer-dot" style={{ background: colorOf(layer, index) }} aria-hidden="true" />
            <input
              className="layer-name"
              value={layer.name}
              onChange={(e) => update(index, { ...layer, name: e.target.value })}
              aria-label="Nom du calque"
            />
          </div>
          <RangeField
            label="Tons dessinés"
            unit="%"
            low={layer.lighter_than}
            high={layer.darker_than}
            step={1}
            track="linear-gradient(to right, #111, #fff)"
            onChange={(low, high) => update(index, { ...layer, lighter_than: low, darker_than: high })}
            help="Les gris que ce calque dessine, du noir (0 %) au blanc (100 %). 0 à 100 % : toute l'image ; 30 à 70 % réservent le calque aux tons moyens."
          />
          <div className="field layer-color">
            <Check
              label="Couleur"
              checked={Boolean(layer.color)}
              onChange={(v) => update(index, { ...layer, color: v ? '#000000' : null })}
              hint="Le calque ne garde que les pixels plus proches de sa couleur que de celles des autres calques et du papier"
            />
            {layer.color && (
              <input
                type="color"
                value={layer.color}
                onChange={(e) => update(index, { ...layer, color: e.target.value })}
                aria-label="Couleur du calque"
              />
            )}
          </div>

          <h3 className="inspector-sub">Stylo</h3>
          <div className="field layer-color">
            <span>Encre</span>
            <input
              type="color"
              value={colorOf(layer, index)}
              onChange={(e) => update(index, { ...layer, pen: { ...layer.pen, color: e.target.value } })}
              aria-label="Couleur de l'encre"
              title="La couleur du stylo dans l'aperçu"
            />
          </div>
          <NumberField
            label="Largeur de la pointe"
            unit="mm"
            step={0.05}
            min={0.05}
            max={5}
            value={layer.pen?.width ?? 0}
            onChange={(v) => update(index, { ...layer, pen: { ...layer.pen, width: v > 0 ? v : null } })}
            help="La largeur du trait de ce stylo, pour juger la densité dans l'aperçu. 0 : la largeur de l'aperçu (menu ⋯ de la barre)."
          />

          <h3 className="inspector-sub">Techniques</h3>
          {layer.generators.map((choice, g) => {
            const spec = generators.find((s) => s.id === choice.id)
            const key = `${index}:${g}`
            const fold = folded[key] ?? g > 0
            return (
              <div className={`technique${fold ? ' folded' : ''}`} key={g}>
                <div className="technique-head">
                  <button
                    type="button"
                    className="icon disclosure"
                    onClick={() => setFolded({ ...folded, [key]: !fold })}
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
                    disabled={layer.generators.length === 1}
                    onClick={() => update(index, { ...layer, generators: layer.generators.filter((_, k) => k !== g) })}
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
            title="Cumuler une autre technique dans ce calque, par exemple des contours et des hachures"
          >
            <Icon name="plus" /> Technique
          </button>
        </div>
      )}

      {picking && layer && (
        <TechniquePicker
          anchor={picking.anchor}
          generators={generators}
          title={picking.technique === null ? 'Ajouter une technique' : 'Changer de technique'}
          value={picking.technique === null ? undefined : layer.generators[picking.technique]?.id}
          onClose={() => setPicking(null)}
          onPick={(id) => {
            const spec = generators.find((s) => s.id === id)
            if (!spec) return
            const t = picking.technique
            if (t === null) {
              update(index, { ...layer, generators: [...layer.generators, defaults(spec)] })
              setFolded({ ...folded, [`${index}:${layer.generators.length}`]: false })
            } else if (layer.generators[t]?.id !== id) {
              setChoice(t, defaults(spec))
            }
          }}
          onCompare={() => props.onCompare(index, picking.technique)}
        />
      )}
    </>
  )
}
