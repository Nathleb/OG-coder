// APE-8: a grid of small previews of the same document, one per preset or per value
// of a chosen parameter; a click adopts the variant, which stays adjustable.
import { ProgressBar } from './progressBar'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { BoxPen, CleanupParams, GeneratorSpec, ImageParams, Preset, Trace, VariantResult } from './api'
import { api } from './api'
import { usedImages } from './couches'
import { NumberField } from './fields'
import { duration, LAYER_COLORS } from './geometry'
import { presetVariant, sameLook, type Look, type Variant } from './looks'
import { withPens } from './penBox'
import { fr } from './text'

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
  // CMP-6: the techniques and the zone of each Gris tracé couche
  const traced = (look.composition ?? []).filter((c) => c.trace)
  for (const couche of traced) {
    const name = couche.name || 'Gris tracé'
    const withTrace = (l: Look, f: (t: Trace) => Trace): Look => ({
      ...l,
      composition: (l.composition ?? []).map((c) => (c.uid === couche.uid && c.trace ? { ...c, trace: f(c.trace) } : c)),
    })
    const traceOf = (l: Look) => (l.composition ?? []).find((c) => c.uid === couche.uid)?.trace
    couche.trace?.generators.forEach((choice, gi) => {
      const spec = generators.find((g) => g.id === choice.id)
      for (const p of spec?.params ?? []) {
        if (p.type === 'bool' || p.type === 'text') continue
        out.push({
          key: `couche:${couche.uid}:${gi}:${p.name}`,
          group: `${name} · ${spec?.name ?? choice.id}`,
          label: p.label, unit: p.unit, min: p.min, max: p.max,
          step: p.step ?? (p.type === 'int' ? 1 : 0.1), integer: p.type === 'int',
          get: (l) => Number(traceOf(l)?.generators[gi]?.params[p.name] ?? p.default),
          set: (l, v) =>
            withTrace(l, (t) => ({
              ...t,
              generators: t.generators.map((g, j) => (j !== gi ? g : { ...g, params: { ...g.params, [p.name]: v } })),
            })),
        })
      }
    })
    for (const [field, label] of [['darker_than', 'Tons dessinés : jusqu’à'], ['lighter_than', 'Tons dessinés : à partir de']] as const) {
      out.push({
        key: `zone:${couche.uid}:${field}`, group: `${name} · zone`, label, unit: '%', min: 0, max: 100, step: 5, integer: false,
        get: (l) => traceOf(l)?.[field] ?? 0,
        set: (l, v) => withTrace(l, (t) => ({ ...t, [field]: v })),
      })
    }
  }
  const images = Object.entries(usedImages(look.images, look.composition))
  for (const [key, image] of images) {
    for (const [field, label, unit, min, max, step] of IMAGE_TARGETS) {
      out.push({
        key: `image:${key}:${field}`, group: images.length > 1 ? `Image · ${image.name}` : 'Image', label, unit, min, max, step, integer: field === 'resolution',
        get: (l) => Number(l.images[key]?.params[field] ?? 0),
        set: (l, v) => ({
          ...l,
          images: { ...l.images, [key]: { ...l.images[key], params: { ...l.images[key].params, [field]: v } } },
        }),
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
  preferGroup: string
  onShow: (variants: Variant[]) => void
}) {
  const { look } = props
  const targets = useMemo(
    () => targetsFor(look, props.generators, props.sketchParams),
    [look, props.generators, props.sketchParams],
  )
  const canPresets = props.presets.length > 0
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
      props.onShow(props.presets.map((p) => presetVariant(look, p)))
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
  const active = props.presets.find((p) => sameLook(presetVariant(look, p).look, look))
  return (
    <>
      <p className="help">
        Plusieurs rendus du même document côte à côte. Un clic sur une variante l'adopte ; elle reste ensuite réglable
        champ par champ, et Ctrl+Z revient aux réglages d'avant.
      </p>
      {canPresets && (
        <p className="muted small">
          Préréglage actuel : <strong>{active ? active.name : 'aucun, réglages modifiés'}</strong>
        </p>
      )}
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
            label="De" help="Première valeur essayée."
            unit={target.unit}
            step={target.step}
            min={target.min ?? -1e6}
            max={target.max ?? undefined}
            integer={target.integer}
            slider={false}
            value={from}
            onChange={(v) => setRange({ key: target.key, from: v, to })}
          />
          <NumberField
            label="À" help="Dernière valeur essayée."
            unit={target.unit}
            step={target.step}
            min={target.min ?? -1e6}
            max={target.max ?? undefined}
            integer={target.integer}
            slider={false}
            value={to}
            onChange={(v) => setRange({ key: target.key, from, to: v })}
          />
          <NumberField label="Variantes" help="Nombre d’essais côte à côte entre ces deux valeurs." step={1} min={2} max={16} integer value={count} onChange={setCount} />
        </>
      )}
      <button className="primary" onClick={show}>
        Voir les variantes
      </button>
    </>
  )
}

function Thumb({ result, look, box }: { result: VariantResult; look: Look; box: BoxPen[] }) {
  const [w, h] = result.sheet
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const px = 600
    canvas.width = px
    canvas.height = Math.round((px * h) / w)
    const k = px / w
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.lineWidth = Math.max(0.6, 0.3 * k)
    ctx.lineJoin = 'round'
    const plain = result.layers.filter((la) => !la.color)
    const pens = withPens(look.pens ?? {}, plain.map((la) => la.id), box) // as the preview will draw it
    result.layers.forEach((layer, i) => {
      ctx.strokeStyle = pens[layer.id]?.color ?? layer.color ?? LAYER_COLORS[i % LAYER_COLORS.length]
      ctx.beginPath()
      for (const ln of layer.lines) {
        ctx.moveTo(ln[0] * k, ln[1] * k)
        for (let j = 2; j < ln.length; j += 2) ctx.lineTo(ln[j] * k, ln[j + 1] * k)
      }
      ctx.stroke()
    })
  }, [result, look, box, w, h])
  return <canvas ref={ref} style={{ aspectRatio: `${w} / ${h}` }} />
}

type Cell = { state: 'wait' } | { state: 'ok'; result: VariantResult } | { state: 'error'; message: string }

/** Main area: the grid, computed one cell after the other. */
export function VariantsGrid(props: {
  docId: string
  profileId: string
  current: Look // the settings in use: their cell is marked
  variants: Variant[]
  box: BoxPen[] // STY-1: the inks of the cells
  onAdopt: (v: Variant) => void
  onClose: () => void
}) {
  const { docId, profileId, variants } = props
  // cells belong to the grid they were computed for: a new grid starts empty
  const [computed, setComputed] = useState<{ of: Variant[]; cells: Cell[] }>({ of: variants, cells: [] })
  const cells = computed.of === variants ? computed.cells : []
  useEffect(() => {
    const abort = new AbortController()
    const grid = crypto.randomUUID() // the server stops this grid's cell when it closes
    void (async () => {
      for (let i = 0; i < variants.length; i++) {
        if (abort.signal.aborted) return
        let cell: Cell
        try {
          const result = await api.variant(docId, { profile_id: profileId, ...variants[i].look }, grid, abort.signal)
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
    return () => {
      abort.abort()
      void api.cancelVariant(docId, grid).catch(() => undefined)
    }
  }, [docId, profileId, variants])

  const done = cells.filter((c) => c && c.state !== 'wait').length
  const activeIndex = variants.findIndex((v) => sameLook(v.look, props.current))
  return (
    <div className="variants">
      <div className="row variants-head">
        <strong>Variantes</strong>
        <span className="muted small variants-state">
          {done < variants.length ? `calcul ${done + 1} / ${variants.length}…` : 'cliquez sur une variante pour l\'adopter'}
          {' · '}
          {activeIndex >= 0 ? (
            <>
              réglage actuel : <strong>{variants[activeIndex].label}</strong>
            </>
          ) : (
            'le réglage actuel n’est pas dans la grille'
          )}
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
          const active = i === activeIndex
          return (
            <button
              key={i}
              className={`variant${active ? ' active' : ''}`}
              disabled={cell.state !== 'ok'}
              onClick={() => props.onAdopt(v)}
              aria-current={active || undefined}
              title={active ? 'Le réglage en cours' : 'Adopter cette variante (Ctrl+Z pour revenir)'}
            >
              {cell.state === 'ok' ? (
                <Thumb result={cell.result} look={v.look} box={props.box} />
              ) : (
                <div className="variant-wait">
                  {cell.state === 'wait' ? <ProgressBar fraction={null} label="Calcul de la variante" /> : cell.message}
                </div>
              )}
              <span className="variant-label">
                {v.label}
                {active && <span className="variant-badge">Actuel</span>}
              </span>
              <span className="variant-figures muted small">
                {cell.state === 'ok'
                  ? `${fr(cell.result.total.lifts, 0)} levées · ${duration(cell.result.total.duration)} · ${fr(cell.result.total.draw_length / 1000, 1)} m`
                  : '\u00a0'}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
