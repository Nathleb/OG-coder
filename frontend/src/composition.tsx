// CMP-1 to CMP-4: the couches of the workshop, stacked like layers in a paint program. Each
// couche draws an effect (the open sketch, another sketch, a built-in effect), goes
// through its modifiers, and draws, covers or masks the couches below it.
import { useState } from 'react'
import type { Couche, CoucheMode, EffectCatalogue, EffectSpec, ParamSpec, ParamValue, Step } from './api'
import { ChoiceField, NumberField } from './fields'
import { GeneratorFields } from './layers'

const SELF = 'self'
const MAX_SEED = 99999
const PENS = 8

const MODES: { id: CoucheMode; label: string; tag: string; help: string }[] = [
  { id: 'draw', label: 'Tracer', tag: '', help: 'ses traits s’ajoutent à ceux du dessous.' },
  { id: 'cover', label: 'Tracer et cacher', tag: 'cache', help: 'tracée, elle efface le dessous sous sa surface.' },
  { id: 'clip', label: 'Masque : garder', tag: 'masque', help: 'non tracée, le dessous ne reste que dans sa surface.' },
  { id: 'cut', label: 'Masque : évider', tag: 'évide', help: 'non tracée, le dessous disparaît dans sa surface.' },
]
const MODE_HELP =
  'La surface d’une couche : l’intérieur de ses formes fermées et l’épaisseur de ses traits (un texte : ses traits seuls), élargie de l’écart. ' +
  MODES.map((m) => `${m.label} : ${m.help}`).join(' ')

function uid(): string {
  return Math.random().toString(36).slice(2, 10)
}

function newCouche(effect: string): Couche {
  return { uid: uid(), effect: { id: effect, params: {} }, mode: 'draw', gap: 1, pen: 0, seed: 0, visible: true, modifiers: [] }
}

const SELF_COUCHE: Couche = { ...newCouche(SELF), uid: SELF }

/** A select of effects or modifiers, grouped by category. */
function SpecSelect(props: {
  specs: EffectSpec[]
  value: string
  placeholder?: string
  selfName?: string
  onChange: (id: string) => void
  label: string
}) {
  const groups = [...new Set(props.specs.map((s) => s.category))]
  return (
    <select
      className="choice spec-select"
      value={props.value}
      aria-label={props.label}
      onChange={(e) => e.target.value && props.onChange(e.target.value)}
    >
      {props.placeholder && <option value="">{props.placeholder}</option>}
      {props.selfName !== undefined && <option value={SELF}>Ce sketch : {props.selfName}</option>}
      {groups.map((g) => (
        <optgroup key={g} label={g}>
          {props.specs
            .filter((s) => s.category === g)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  )
}

export function CompositionEditor(props: {
  couches: Couche[] | null // null: the sketch alone
  onChange: (couches: Couche[] | null) => void
  catalogue: EffectCatalogue | null
  selfName: string
  selfParams: ParamSpec[]
  selfValues: Record<string, ParamValue>
  onSelfChange: (values: Record<string, ParamValue>) => void
}) {
  const { catalogue } = props
  const couches = props.couches ?? [SELF_COUCHE]
  const [folded, setFolded] = useState<Record<string, boolean>>({})
  const effects = catalogue?.effects ?? []
  const modifiers = catalogue?.modifiers ?? []
  const set = (next: Couche[]) => props.onChange(next)
  const update = (i: number, c: Couche) => set(couches.map((x, k) => (k === i ? c : x)))
  const move = (i: number, delta: number) => {
    const next = [...couches]
    const [item] = next.splice(i, 1)
    next.splice(i + delta, 0, item)
    set(next)
  }
  const specOf = (id: string): EffectSpec | undefined =>
    id === SELF
      ? { id: SELF, name: `Ce sketch : ${props.selfName}`, category: '', description: 'Le dessin du fichier ouvert, avec ses réglages.', params: props.selfParams }
      : effects.find((e) => e.id === id)

  return (
    <div className="composition">
      {couches.length === 0 && (
        <p className="muted small">Aucune couche : ajoutez un effet, ou chargez un exemple.</p>
      )}
      {couches.map((c, i) => {
        const spec = specOf(c.effect.id)
        const isSelf = c.effect.id === SELF
        const fold = folded[c.uid] ?? false
        const values = isSelf ? props.selfValues : c.effect.params
        const setParam = (name: string, v: ParamValue) =>
          isSelf
            ? props.onSelfChange({ ...props.selfValues, [name]: v })
            : update(i, { ...c, effect: { ...c.effect, params: { ...c.effect.params, [name]: v } } })
        const setModifier = (m: number, step: Step) =>
          update(i, { ...c, modifiers: c.modifiers.map((x, k) => (k === m ? step : x)) })
        return (
          <div className={`layer couche${c.visible ? '' : ' off'}${c.mode === 'clip' || c.mode === 'cut' ? ' mask' : ''}`} key={c.uid}>
            <div className="layer-head">
              <button
                className="icon"
                onClick={() => update(i, { ...c, visible: !c.visible })}
                title={c.visible ? 'Masquer cette couche' : 'Afficher cette couche'}
                aria-pressed={c.visible}
              >
                {c.visible ? '◉' : '○'}
              </button>
              <button className="link couche-title" onClick={() => setFolded({ ...folded, [c.uid]: !fold })} title="Replier ou déplier">
                {fold ? '▸' : '▾'} {spec?.name ?? c.effect.id}
                {c.mode !== 'draw' && <span className="couche-mode"> · {MODES.find((m) => m.id === c.mode)?.tag}</span>}
              </button>
              <span className="icon-group">
                <button className="icon" disabled={i === 0} onClick={() => move(i, -1)} title="Monter : passer par-dessus">
                  ↑
                </button>
                <button className="icon" disabled={i === couches.length - 1} onClick={() => move(i, 1)} title="Descendre">
                  ↓
                </button>
                <button
                  className="icon"
                  onClick={() => set([...couches.slice(0, i + 1), { ...c, uid: uid() }, ...couches.slice(i + 1)])}
                  title="Dupliquer la couche"
                >
                  ⧉
                </button>
                <button className="icon danger" onClick={() => set(couches.filter((_, k) => k !== i))} title="Supprimer la couche">
                  ✕
                </button>
              </span>
            </div>
            {!fold && (
              <>
                <SpecSelect
                  specs={effects}
                  value={c.effect.id}
                  selfName={props.selfName}
                  label="Effet de la couche"
                  onChange={(id) => update(i, { ...c, effect: { id, params: {} } })}
                />
                {spec && <p className="technique-desc">{spec.description}</p>}
                <ChoiceField
                  label="Mode"
                  value={MODES.findIndex((m) => m.id === c.mode) + 1}
                  min={1}
                  choices={MODES.map((m) => m.label)}
                  onChange={(v) => update(i, { ...c, mode: MODES[v - 1].id })}
                  help={MODE_HELP}
                />
                {c.mode !== 'draw' && (
                  <NumberField
                    label="Écart"
                    unit="mm"
                    step={0.25}
                    min={-30}
                    max={60}
                    value={c.gap}
                    onChange={(v) => update(i, { ...c, gap: v })}
                    help="La surface de la couche élargie de cet écart (négatif : rétrécie), pour laisser du blanc autour."
                  />
                )}
                <ChoiceField
                  label="Calque"
                  value={c.pen}
                  min={0}
                  choices={['Ceux de l’effet', ...Array.from({ length: PENS }, (_, k) => `Calque ${k + 1}`)]}
                  onChange={(v) => update(i, { ...c, pen: v })}
                  help="Le calque (le stylo) de ses traits. Deux calques se tracent l’un après l’autre, avec deux stylos."
                />
                {!isSelf && (
                  <div className="row">
                    <NumberField
                      label="Graine de la couche"
                      step={1}
                      min={0}
                      max={MAX_SEED}
                      slider={false}
                      value={c.seed}
                      onChange={(v) => update(i, { ...c, seed: v })}
                      help="S'ajoute à la graine du sketch : deux couches du même effet diffèrent."
                    />
                    <button onClick={() => update(i, { ...c, seed: Math.floor(Math.random() * MAX_SEED) })} title="Tirer une graine">
                      Tirer
                    </button>
                  </div>
                )}
                {spec && (
                  <GeneratorFields
                    spec={{ id: spec.id, name: spec.name, description: '', params: spec.params }}
                    values={values}
                    mmPerPx={null}
                    onChange={setParam}
                  />
                )}
                {c.modifiers.map((m, k) => {
                  const mspec = modifiers.find((x) => x.id === m.id)
                  return (
                    <div className="technique modifier" key={k}>
                      <div className="technique-head">
                        <strong className="modifier-name">{mspec?.name ?? m.id}</strong>
                        <span className="icon-group">
                          <button
                            className="icon"
                            disabled={k === 0}
                            onClick={() => {
                              const next = [...c.modifiers]
                              ;[next[k - 1], next[k]] = [next[k], next[k - 1]]
                              update(i, { ...c, modifiers: next })
                            }}
                            title="Appliquer plus tôt"
                          >
                            ↑
                          </button>
                          <button
                            className="icon danger"
                            onClick={() => update(i, { ...c, modifiers: c.modifiers.filter((_, x) => x !== k) })}
                            title="Retirer ce modificateur"
                          >
                            ✕
                          </button>
                        </span>
                      </div>
                      {mspec && (
                        <>
                          <p className="technique-desc">{mspec.description}</p>
                          <GeneratorFields
                            spec={{ id: mspec.id, name: mspec.name, description: '', params: mspec.params }}
                            values={m.params}
                            mmPerPx={null}
                            onChange={(name, v) => setModifier(k, { ...m, params: { ...m.params, [name]: v } })}
                          />
                        </>
                      )}
                    </div>
                  )
                })}
                <SpecSelect
                  specs={modifiers}
                  value=""
                  placeholder="+ Modificateur…"
                  label="Ajouter un modificateur"
                  onChange={(id) => update(i, { ...c, modifiers: [...c.modifiers, { id, params: {} }] })}
                />
              </>
            )}
          </div>
        )
      })}
      <div className="row composition-add">
        <SpecSelect
          specs={effects}
          value=""
          placeholder="+ Couche…"
          selfName={props.selfName}
          label="Ajouter une couche"
          onChange={(id) => set([newCouche(id), ...couches])}
        />
        {catalogue && catalogue.examples.length > 0 && (
          <select
            className="choice"
            value=""
            aria-label="Charger un exemple"
            onChange={(e) => {
              const ex = catalogue.examples[Number(e.target.value)]
              if (ex) set(ex.couches.map((c) => ({ ...c })))
            }}
          >
            <option value="">Exemples…</option>
            {catalogue.examples.map((ex, k) => (
              <option key={ex.name} value={k} title={ex.description}>
                {ex.name}
              </option>
            ))}
          </select>
        )}
      </div>
      {props.couches !== null && (
        <button className="ghost" onClick={() => props.onChange(null)} title="Revenir au sketch seul, sans couches">
          Le sketch seul
        </button>
      )}
      <p className="help">
        CMP-1 : les couches s’empilent, la première de la liste par-dessus. Chacune trace un effet (ce sketch, un autre
        sketch du dossier, un effet intégré), le transforme par ses modificateurs dans l’ordre, puis trace, cache ou
        masque les couches du dessous. Ctrl+Z revient en arrière.
      </p>
    </div>
  )
}
