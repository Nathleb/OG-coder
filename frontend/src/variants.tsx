// APE-8: a grid of small previews of the same document, one per preset or per value
// of a chosen parameter; a click adopts the variant, which stays adjustable.
import { ProgressBar } from './progressBar'
import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  CleanupParams,
  Couche,
  GeneratorSpec,
  ImageParams,
  LayerSettings,
  ParamValue,
  Preset,
  VariantResult,
} from './api'
import { api } from './api'
import { NumberField } from './fields'
import { duration, LAYER_COLORS } from './geometry'
import { fr } from './text'

/** The settings that make a render, the machine aside. */
export interface Look {
  cleanup: CleanupParams
  image: ImageParams
  layers: LayerSettings[]
  sketch: Record<string, ParamValue>
  composition?: Couche[] | null // CMP-1
}

export interface Variant {
  label: string
  look: Look
}

/** A numeric setting the grid can sweep. */
interface Target {
  key: string
  group: string
  label: string
  unit: string
  min: number | null
  max: number | null
  step: number
  integer: boolean
  get: (l: Look) => number
  set: (l: Look, v: number) => Look
}

const IMAGE_TARGETS: [keyof ImageParams, string, string, number, number, number][] = [
  ['blur', 'Flou', 'px', 0, 20, 0.5],
  ['brightness', 'Luminosité', '%', -100, 100, 5],
  ['contrast', 'Contraste', '%', -100, 100, 5],
  ['gamma', 'Gamma', '', 0.1, 5, 0.1],
  ['clahe', 'Contraste local', '', 0, 100, 5],
  ['resolution', 'Résolution', 'px', 200, 2000, 100],
]

const CLEANUP_TARGETS: [keyof CleanupParams, string, string, number, number][] = [
  ['min_length', 'Longueur minimale', 'mm', 0.1, 0],
  ['group_tolerance', 'Regroupement', 'mm', 0.05, 0],
  ['smooth', 'Lissage', 'passes', 1, 0],
  ['simplify', 'Simplification', 'mm', 0.01, 0],
  ['margin', 'Marge', 'mm', 1, 0],
]

function targetsFor(
  look: Look,
  generators: GeneratorSpec[],
  sketchParams: { name: string; label: string; unit: string; min: number | null; max: number | null; step: number | null; type: string }[] | null,
  hasImage: boolean,
  hasLayers: boolean,
): Target[] {
  const out: Target[] = []
  if (sketchParams) {
    out.push({
      key: 'sketch:seed', group: 'Sketch', label: 'Graine', unit: '', min: 0, max: null, step: 1, integer: true,
      get: (l) => Number(l.sketch.seed ?? 1),
      set: (l, v) => ({ ...l, sketch: { ...l.sketch, seed: v } }),
    })
    for (const p of sketchParams) {
      if (p.type === 'bool' || p.type === 'text') continue
      out.push({
        key: `sketch:${p.name}`, group: 'Sketch', label: p.label, unit: p.unit, min: p.min, max: p.max,
        step: p.step ?? (p.type === 'int' ? 1 : 0.1), integer: p.type === 'int',
        get: (l) => Number(l.sketch[p.name] ?? 0),
        set: (l, v) => ({ ...l, sketch: { ...l.sketch, [p.name]: v } }),
      })
    }
  }
  if (hasLayers) {
    look.layers.forEach((layer, li) => {
      layer.generators.forEach((choice, gi) => {
        const spec = generators.find((g) => g.id === choice.id)
        for (const p of spec?.params ?? []) {
          if (p.type === 'bool' || p.type === 'text') continue
          out.push({
            key: `layer:${li}:${gi}:${p.name}`,
            group: `${layer.name} · ${spec?.name ?? choice.id}`,
            label: p.label, unit: p.unit, min: p.min, max: p.max,
            step: p.step ?? (p.type === 'int' ? 1 : 0.1), integer: p.type === 'int',
            get: (l) => Number(l.layers[li]?.generators[gi]?.params[p.name] ?? p.default),
            set: (l, v) => ({
              ...l,
              layers: l.layers.map((la, i) =>
                i !== li ? la : {
                  ...la,
                  generators: la.generators.map((g, j) => (j !== gi ? g : { ...g, params: { ...g.params, [p.name]: v } })),
                },
              ),
            }),
          })
        }
      })
      for (const [field, label] of [['darker_than', 'Tons dessinés : jusqu’à'], ['lighter_than', 'Tons dessinés : à partir de']] as const) {
        out.push({
          key: `zone:${li}:${field}`, group: `${layer.name} · zone`, label, unit: '%', min: 0, max: 100, step: 5, integer: false,
          get: (l) => l.layers[li]?.[field] ?? 0,
          set: (l, v) => ({ ...l, layers: l.layers.map((la, i) => (i !== li ? la : { ...la, [field]: v })) }),
        })
      }
    })
  }
  if (hasImage) {
    for (const [field, label, unit, min, max, step] of IMAGE_TARGETS) {
      out.push({
        key: `image:${field}`, group: 'Image', label, unit, min, max, step, integer: field === 'resolution',
        get: (l) => Number(l.image[field]),
        set: (l, v) => ({ ...l, image: { ...l.image, [field]: v } }),
      })
    }
  }
  for (const [field, label, unit, step, min] of CLEANUP_TARGETS) {
    out.push({
      key: `cleanup:${field}`, group: 'Nettoyage et placement', label, unit, min, max: null, step, integer: field === 'smooth',
      get: (l) => Number(l.cleanup[field]),
      set: (l, v) => ({ ...l, cleanup: { ...l.cleanup, [field]: v } }),
    })
  }
  return out
}

function defaultRange(t: Target, current: number): [number, number] {
  if (t.key === 'sketch:seed') return [current, current + 5]
  const span = t.min !== null && t.max !== null ? (t.max - t.min) / 2.5 : Math.max(Math.abs(current), t.step * 4)
  const clamp = (v: number) => Math.min(t.max ?? Infinity, Math.max(t.min ?? -Infinity, v))
  const round = (v: number) => Number((Math.round(v / t.step) * t.step).toFixed(4))
  return [round(clamp(current - span / 2)), round(clamp(current + span / 2))]
}

function sweep(from: number, to: number, count: number, t: Target): number[] {
  const n = Math.max(2, Math.round(count))
  const values = Array.from({ length: n }, (_, i) => from + ((to - from) * i) / (n - 1))
  const rounded = values.map((v) => (t.integer ? Math.round(v) : Number(v.toFixed(4))))
  return [...new Set(rounded)]
}

/** Sidebar: what the grid varies. */
export function VariantsPanel(props: {
  look: Look
  presets: Preset[]
  generators: GeneratorSpec[]
  sketchParams: Parameters<typeof targetsFor>[2]
  hasImage: boolean
  hasLayers: boolean
  preferGroup: string
  onShow: (variants: Variant[]) => void
}) {
  const { look } = props
  const targets = useMemo(
    () => targetsFor(look, props.generators, props.sketchParams, props.hasImage, props.hasLayers),
    [look, props.generators, props.sketchParams, props.hasImage, props.hasLayers],
  )
  const canPresets = props.hasLayers && props.presets.length > 0
  const [source, setSource] = useState<'presets' | 'sweep'>(canPresets ? 'presets' : 'sweep')
  const [key, setKey] = useState<string>('')
  const target =
    targets.find((t) => t.key === key) ?? targets.find((t) => t.group.startsWith(props.preferGroup)) ?? targets[0]
  const [range, setRange] = useState<{ key: string; from: number; to: number } | null>(null)
  const [count, setCount] = useState(6)
  const current = target ? target.get(look) : 0
  const [from, to] =
    range && target && range.key === target.key ? [range.from, range.to] : target ? defaultRange(target, current) : [0, 0]

  const show = () => {
    if (source === 'presets' && canPresets) {
      props.onShow(
        props.presets.map((p) => ({
          label: p.name,
          look: {
            cleanup: p.cleanup,
            image: p.image,
            layers: p.layers,
            sketch: look.sketch,
            composition: look.composition,
          },
        })),
      )
    } else if (target) {
      props.onShow(
        sweep(from, to, count, target).map((v) => ({
          label: `${target.label} ${fr(v, 4)}${target.unit ? ` ${target.unit}` : ''}`,
          look: target.set(look, v),
        })),
      )
    }
  }

  const groups = [...new Set(targets.map((t) => t.group))]
  return (
    <>
      <p className="help">
        Plusieurs rendus du même document côte à côte. Un clic sur une variante l'adopte ; elle reste ensuite réglable
        champ par champ, et Ctrl+Z revient aux réglages d'avant.
      </p>
      {canPresets && (
        <div className="row">
          <label className="check">
            <input type="radio" checked={source === 'presets'} onChange={() => setSource('presets')} /> Préréglages
          </label>
          <label className="check">
            <input type="radio" checked={source === 'sweep'} onChange={() => setSource('sweep')} /> Un paramètre
          </label>
        </div>
      )}
      {(source === 'sweep' || !canPresets) && target && (
        <>
          <label className="field">
            <span>Paramètre</span>
            <select value={target.key} onChange={(e) => setKey(e.target.value)}>
              {groups.map((g) => (
                <optgroup key={g} label={g}>
                  {targets
                    .filter((t) => t.group === g)
                    .map((t) => (
                      <option key={t.key} value={t.key}>
                        {t.label}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
          </label>
          <p className="muted small">
            Valeur actuelle : {current}
            {target.unit ? ` ${target.unit}` : ''}
          </p>
          <NumberField
            label="De"
            unit={target.unit}
            step={target.step}
            min={target.min ?? -1e6}
            value={from}
            onChange={(v) => setRange({ key: target.key, from: v, to })}
          />
          <NumberField
            label="À"
            unit={target.unit}
            step={target.step}
            min={target.min ?? -1e6}
            value={to}
            onChange={(v) => setRange({ key: target.key, from, to: v })}
          />
          <NumberField label="Variantes" step={1} min={2} max={16} value={count} onChange={setCount} />
        </>
      )}
      <button className="primary" onClick={show}>
        Voir les variantes
      </button>
    </>
  )
}

function Thumb({ result }: { result: VariantResult }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const [w, h] = result.sheet
    const px = 600
    canvas.width = px
    canvas.height = Math.round((px * h) / w)
    const k = px / w
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.lineWidth = Math.max(0.6, 0.3 * k)
    ctx.lineJoin = 'round'
    result.layers.forEach((layer, i) => {
      ctx.strokeStyle = layer.color ?? LAYER_COLORS[i % LAYER_COLORS.length]
      ctx.beginPath()
      for (const ln of layer.lines) {
        ctx.moveTo(ln[0] * k, ln[1] * k)
        for (let j = 2; j < ln.length; j += 2) ctx.lineTo(ln[j] * k, ln[j + 1] * k)
      }
      ctx.stroke()
    })
  }, [result])
  return <canvas ref={ref} />
}

type Cell = { state: 'wait' } | { state: 'ok'; result: VariantResult } | { state: 'error'; message: string }

/** Main area: the grid, computed one cell after the other. */
export function VariantsGrid(props: {
  docId: string
  profileId: string
  variants: Variant[]
  onAdopt: (v: Variant) => void
  onClose: () => void
}) {
  const { docId, profileId, variants } = props
  // cells belong to the grid they were computed for: a new grid starts empty
  const [computed, setComputed] = useState<{ of: Variant[]; cells: Cell[] }>({ of: variants, cells: [] })
  const cells = computed.of === variants ? computed.cells : []
  useEffect(() => {
    const abort = new AbortController()
    void (async () => {
      for (let i = 0; i < variants.length; i++) {
        if (abort.signal.aborted) return
        let cell: Cell
        try {
          const result = await api.variant(docId, { profile_id: profileId, ...variants[i].look }, abort.signal)
          cell = { state: 'ok', result }
        } catch (e) {
          if (abort.signal.aborted) return
          cell = { state: 'error', message: (e as Error).message }
        }
        setComputed((c) => {
          const next = c.of === variants ? [...c.cells] : []
          next[i] = cell
          return { of: variants, cells: next }
        })
      }
    })()
    return () => abort.abort()
  }, [docId, profileId, variants])

  const done = cells.filter((c) => c && c.state !== 'wait').length
  return (
    <div className="variants">
      <div className="row variants-head">
        <strong>Variantes</strong>
        <span className="muted small">
          {done < variants.length ? `calcul ${done + 1} / ${variants.length}…` : 'cliquez sur une variante pour l\'adopter'}
        </span>
        {done < variants.length && (
          <span className="variants-progress">
            <ProgressBar fraction={done / variants.length} label="Variantes calculées" />
          </span>
        )}
        <button onClick={props.onClose}>Fermer</button>
      </div>
      <div className="variants-grid">
        {variants.map((v, i) => {
          const cell = cells[i] ?? { state: 'wait' }
          return (
            <button
              key={i}
              className="variant"
              disabled={cell.state !== 'ok'}
              onClick={() => props.onAdopt(v)}
              title="Adopter cette variante (Ctrl+Z pour revenir)"
            >
              {cell.state === 'ok' ? <Thumb result={cell.result} /> : <div className="variant-wait">{cell.state === 'wait' ? <ProgressBar fraction={null} label="Calcul de la variante" /> : cell.message}</div>}
              <span className="variant-label">{v.label}</span>
              {cell.state === 'ok' && (
                <span className="muted small">
                  {fr(cell.result.total.lifts, 0)} levées · {duration(cell.result.total.duration)} ·{' '}
                  {fr(cell.result.total.draw_length / 1000, 1)} m
                </span>
              )}
            </button>
          )
        })}
      </div>
    </div>
  )
}
