// The couches of the workshop, stacked like layers in a paint program. Each couche draws an
// effect (the open sketch, another sketch, a built-in effect), goes through its modifiers,
// and draws, covers or masks the couches below it. The outline lists the couches in
// compact rows, the inspector under it shows the settings of the selected one.
import { useState } from 'react'
import { api, randomSeed, sketches, type Couche, type CoucheMode, type EffectCatalogue, type EffectSpec, type ParamSpec, type ParamValue, type SketchFile, type Step } from './api'
import { ChoiceField, DiceButton, NumberField, SeedField, Segmented } from './fields'
import { MoreMenu } from './floating'
import { GeneratorFields } from './layers'
import { CardPicker, Thumb, type PickItem, type ThumbSource } from './picker'
import { firstSentence } from './text'
import { thumbId, thumbSrcSet, thumbUrl, useThumbIndex, type ThumbIndex } from './thumbs'
import { Icon, type IconName } from './ui'

const SELF = 'self'
const SKETCH_PREFIX = 'sketch:'
const SKETCHES_CATEGORY = 'Sketches'
const MAX_SEED = 99999
const PENS = 12

const MODES: { id: CoucheMode; label: string; icon: IconName; help: string }[] = [
  { id: 'draw', label: 'Tracer', icon: 'modeDraw', help: 'ses traits s’ajoutent à ceux du dessous.' },
  { id: 'cover', label: 'Cache', icon: 'modeCover', help: 'tracée, elle efface le dessous sous sa surface.' },
  { id: 'clip', label: 'Masque', icon: 'modeClip', help: 'non tracée, le dessous ne reste que dans sa surface.' },
  { id: 'cut', label: 'Évide', icon: 'modeCut', help: 'non tracée, le dessous disparaît dans sa surface.' },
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

function move<T>(list: T[], i: number, delta: number): T[] {
  const next = [...list]
  const [item] = next.splice(i, 1)
  next.splice(i + delta, 0, item)
  return next
}

/** Pictures of what a couche can draw: the static ones of the effects, the rendered ones of
 * the sketches of the folder. */
interface Pictures {
  index: ThumbIndex | null
  files: SketchFile[]
  self: string // file of the open sketch
}

function effectThumb(id: string, pics: Pictures): ThumbSource | null {
  if (id === SELF || id.startsWith(SKETCH_PREFIX)) {
    const name = id === SELF ? pics.self : id.slice(SKETCH_PREFIX.length)
    const file = pics.files.find((f) => f.name === name)
    return { src: sketches.thumbnailUrl(name, file?.updated) }
  }
  if (pics.index && !pics.index.effects.includes(id)) return null
  return { src: thumbUrl('effects', id), srcSet: thumbSrcSet('effects', id) }
}

function modifierThumb(id: string, index: ThumbIndex | null): ThumbSource | null {
  if (index && !index.modifiers.includes(id)) return null
  return { src: thumbUrl('modifiers', id), srcSet: thumbSrcSet('modifiers', id) }
}

function item(spec: EffectSpec, thumb: ThumbSource | null, group = spec.category): PickItem {
  return { id: spec.id, name: spec.name, line: firstSentence(spec.description), title: spec.description, group, thumb }
}

type Picking =
  | { kind: 'add'; anchor: HTMLElement; tab: 'effects' | 'examples' }
  | { kind: 'change'; anchor: HTMLElement }
  | { kind: 'modifier'; anchor: HTMLElement }

export function CompositionEditor(props: {
  couches: Couche[] | null // null: the sketch alone
  onChange: (couches: Couche[] | null) => void
  catalogue: EffectCatalogue | null
  selfFile: string
  selfName: string
  selfParams: ParamSpec[]
  selfValues: Record<string, ParamValue>
  onSelfChange: (values: Record<string, ParamValue>) => void
  sketchFiles: SketchFile[]
  selected: string | null // uid of the selected couche
  onSelect: (uid: string) => void
}) {
  const { catalogue } = props
  const couches = props.couches ?? [SELF_COUCHE]
  const index = useThumbIndex()
  const pics: Pictures = { index, files: props.sketchFiles, self: props.selfFile }
  const [picking, setPicking] = useState<Picking | null>(null)
  const [openModifier, setOpenModifier] = useState<number | null>(0)
  const effects = catalogue?.effects ?? []
  const modifiers = catalogue?.modifiers ?? []
  const set = (next: Couche[]) => props.onChange(next)
  const [drawing, setDrawing] = useState(false)
  /** CMP-5: draw the couches again at random, the locked ones kept (Ctrl+Z goes back). */
  const drawRandom = async () => {
    setDrawing(true)
    try {
      const next = await api.rerollComposition(randomSeed(), couches, false)
      set(next)
      if (next[0]) props.onSelect(next[0].uid)
    } catch {
      // the server did not answer: the couches stay as they were
    } finally {
      setDrawing(false)
    }
  }
  const at = Math.max(0, couches.findIndex((c) => c.uid === props.selected))
  const couche = couches[at] as Couche | undefined
  const update = (c: Couche) => set(couches.map((x, k) => (k === at ? c : x)))

  const selfSpec: EffectSpec = {
    id: SELF,
    name: props.selfName,
    category: 'Ce sketch',
    description: 'Le dessin du fichier ouvert, avec ses réglages.',
    params: props.selfParams,
  }
  const specOf = (id: string): EffectSpec | undefined => (id === SELF ? selfSpec : effects.find((e) => e.id === id))
  const nameOf = (id: string) => specOf(id)?.name ?? id.replace(SKETCH_PREFIX, '')

  const builtIn = effects.filter((e) => e.category !== SKETCHES_CATEGORY)
  const folder = effects.filter(
    (e) => e.category === SKETCHES_CATEGORY && e.id !== SKETCH_PREFIX + props.selfFile,
  )
  const effectTabs = [
    {
      id: 'effects',
      label: 'Effets',
      items: [item(selfSpec, effectThumb(SELF, pics)), ...builtIn.map((e) => item(e, effectThumb(e.id, pics)))],
    },
    {
      id: 'sketches',
      label: 'Sketches du dossier',
      items: folder.map((e) => ({ ...item(e, effectThumb(e.id, pics), ''), line: '' })),
      empty: 'Aucun autre sketch dans le dossier.',
    },
  ]
  const exampleTab = {
    id: 'examples',
    label: 'Exemples',
    items: (catalogue?.examples ?? []).map((ex, k) => {
      const id = index ? thumbId(index, 'examples', ex.name) : String(k)
      return {
        id: String(k),
        name: ex.name,
        line: ex.description,
        title: ex.description,
        group: '',
        thumb: id === null ? null : { src: thumbUrl('examples', id), srcSet: thumbSrcSet('examples', id) },
      }
    }),
    empty: 'Aucun exemple.',
  }

  const addCouche = (id: string) => {
    const fresh = newCouche(id)
    set([fresh, ...couches])
    props.onSelect(fresh.uid)
  }

  const rows = couches.map((c, i) => {
    const mode = MODES.find((m) => m.id === c.mode)
    return (
      <div
        key={c.uid}
        role="option"
        aria-selected={i === at}
        tabIndex={0}
        className={`outline-row${i === at ? ' selected' : ''}${c.visible ? '' : ' off'}`}
        onClick={() => props.onSelect(c.uid)}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'ArrowDown' && i < couches.length - 1) props.onSelect(couches[i + 1].uid)
          if (e.key === 'ArrowUp' && i > 0) props.onSelect(couches[i - 1].uid)
        }}
      >
        <button
          type="button"
          className="icon eye"
          onClick={(e) => {
            e.stopPropagation()
            set(couches.map((x, k) => (k === i ? { ...x, visible: !x.visible } : x)))
          }}
          title={c.visible ? 'Masquer cette couche' : 'Afficher cette couche'}
          aria-label={c.visible ? 'Masquer la couche' : 'Afficher la couche'}
          aria-pressed={c.visible}
        >
          <Icon name={c.visible ? 'eye' : 'eyeOff'} />
        </button>
        <button
          type="button"
          className={`icon lock${c.locked ? ' on' : ''}`}
          onClick={(e) => {
            e.stopPropagation()
            set(couches.map((x, k) => (k === i ? { ...x, locked: !x.locked } : x)))
          }}
          title={c.locked ? 'Verrouillée : le hasard la garde telle quelle. Cliquer pour la déverrouiller' : 'Verrouiller : le hasard la gardera telle quelle'}
          aria-label={c.locked ? 'Déverrouiller la couche' : 'Verrouiller la couche'}
          aria-pressed={Boolean(c.locked)}
        >
          <Icon name={c.locked ? 'lock' : 'unlock'} />
        </button>
        <Thumb thumb={effectThumb(c.effect.id, pics)} className="mini" />
        <span className="row-text">
          <span className="row-name">{nameOf(c.effect.id)}</span>
          <span className="row-sub">
            <span className={`mode-tag ${c.mode}`}>{mode?.label}</span>
            {c.modifiers.map((m) => modifiers.find((x) => x.id === m.id)?.name ?? m.id).join(' · ')}
          </span>
        </span>
        <MoreMenu
          title="Actions de la couche"
          actions={[
            {
              label: 'Dupliquer',
              onClick: () => {
                const copy = { ...c, uid: uid() }
                set([...couches.slice(0, i + 1), copy, ...couches.slice(i + 1)])
                props.onSelect(copy.uid)
              },
            },
            { label: 'Monter (par-dessus)', disabled: i === 0, onClick: () => set(move(couches, i, -1)) },
            { label: 'Descendre', disabled: i === couches.length - 1, onClick: () => set(move(couches, i, 1)) },
            {
              label: 'Supprimer',
              danger: true,
              onClick: () => {
                set(couches.filter((_, k) => k !== i))
                const next = couches[i + 1] ?? couches[i - 1]
                if (next) props.onSelect(next.uid)
              },
            },
          ]}
        />
      </div>
    )
  })

  return (
    <div className="composition">
      <div className="outline-head">
        <h2>Couches</h2>
        <button
          type="button"
          className="ghost small-add"
          onClick={(e) => setPicking({ kind: 'add', anchor: e.currentTarget, tab: 'effects' })}
          title="Une couche de plus, par-dessus les autres"
        >
          <Icon name="plus" size={13} /> Couche
        </button>
        {props.couches !== null && (
          <MoreMenu
            title="Actions des couches"
            actions={[{ label: 'Revenir au sketch seul, sans couches', onClick: () => props.onChange(null) }]}
          />
        )}
      </div>
      {couches.length === 0 ? (
        <p className="muted small outline-empty">Aucune couche : ajoutez un effet, ou partez d’un exemple.</p>
      ) : (
        <div className="outline" role="listbox" aria-label="Couches">
          {rows}
        </div>
      )}
      <div className="outline-actions">
        <button
          type="button"
          className="wide"
          onClick={(e) => setPicking({ kind: 'add', anchor: e.currentTarget, tab: 'examples' })}
          title="Remplacer les couches par une composition toute faite (Ctrl+Z revient en arrière)"
        >
          Partir d’un exemple…
        </button>
        <DiceButton
          onClick={() => {
            if (!drawing) void drawRandom()
          }}
          label="Relancer le hasard (R) : retire les couches non verrouillées, effets, modificateurs et réglages (Ctrl+Z revient en arrière)"
        />
      </div>
      <p className="help">
        Les couches s’empilent, la première de la liste par-dessus. Chacune trace un effet (ce sketch, un autre sketch
        du dossier, un effet intégré), le transforme par ses modificateurs dans l’ordre, puis trace, cache ou masque les
        couches du dessous. Ctrl+Z revient en arrière.
      </p>

      {couche && (
        <CoucheInspector
          key={couche.uid}
          couche={couche}
          spec={specOf(couche.effect.id)}
          name={nameOf(couche.effect.id)}
          thumb={effectThumb(couche.effect.id, pics)}
          modifiers={modifiers}
          thumbIndex={index}
          selfValues={props.selfValues}
          onSelfChange={props.onSelfChange}
          onChange={update}
          onChangeEffect={(anchor) => setPicking({ kind: 'change', anchor })}
          onAddModifier={(anchor) => setPicking({ kind: 'modifier', anchor })}
          openModifier={openModifier}
          onOpenModifier={setOpenModifier}
        />
      )}

      {picking && picking.kind !== 'modifier' && (
        <CardPicker
          anchor={picking.anchor}
          title={picking.kind === 'add' ? 'Ajouter une couche' : 'Changer l’effet de la couche'}
          tabs={picking.kind === 'add' ? [...effectTabs, exampleTab] : effectTabs}
          tab={picking.kind === 'add' ? picking.tab : couche?.effect.id.startsWith(SKETCH_PREFIX) ? 'sketches' : 'effects'}
          value={picking.kind === 'change' ? couche?.effect.id : undefined}
          onClose={() => setPicking(null)}
          onPick={(id, tab) => {
            if (tab === 'examples') {
              const ex = catalogue?.examples[Number(id)]
              if (!ex) return
              const next = ex.couches.map((c) => ({ ...c }))
              set(next)
              if (next[0]) props.onSelect(next[0].uid)
            } else if (picking.kind === 'add') {
              addCouche(id)
            } else if (couche && couche.effect.id !== id) {
              update({ ...couche, effect: { id, params: {} } })
            }
          }}
        />
      )}
      {picking?.kind === 'modifier' && couche && (
        <CardPicker
          anchor={picking.anchor}
          title="Ajouter un modificateur"
          tabs={[
            {
              id: 'modifiers',
              label: 'Modificateurs',
              items: modifiers.map((m) => item(m, modifierThumb(m.id, index))),
            },
          ]}
          width={520}
          small
          onClose={() => setPicking(null)}
          onPick={(id) => {
            update({ ...couche, modifiers: [...couche.modifiers, { id, params: {} }] })
            setOpenModifier(couche.modifiers.length)
          }}
        />
      )}
    </div>
  )
}

function CoucheInspector(props: {
  couche: Couche
  spec: EffectSpec | undefined
  name: string
  thumb: ThumbSource | null
  modifiers: EffectSpec[]
  thumbIndex: ThumbIndex | null
  selfValues: Record<string, ParamValue>
  onSelfChange: (values: Record<string, ParamValue>) => void
  onChange: (c: Couche) => void
  onChangeEffect: (anchor: HTMLElement) => void
  onAddModifier: (anchor: HTMLElement) => void
  openModifier: number | null
  onOpenModifier: (k: number | null) => void
}) {
  const { couche: c, spec } = props
  const isSelf = c.effect.id === SELF
  const values = isSelf ? props.selfValues : c.effect.params
  const setParam = (name: string, v: ParamValue) =>
    isSelf
      ? props.onSelfChange({ ...props.selfValues, [name]: v })
      : props.onChange({ ...c, effect: { ...c.effect, params: { ...c.effect.params, [name]: v } } })
  const setModifier = (k: number, step: Step) => props.onChange({ ...c, modifiers: c.modifiers.map((x, i) => (i === k ? step : x)) })
  const open = props.openModifier !== null && props.openModifier < c.modifiers.length ? props.openModifier : null
  const opened = open === null ? null : c.modifiers[open]
  const openedSpec = opened ? props.modifiers.find((x) => x.id === opened.id) : undefined

  return (
    <div className="inspector" aria-label={`Réglages de la couche ${props.name}`}>
      <button
        type="button"
        className="technique-change effect-change"
        onClick={(e) => props.onChangeEffect(e.currentTarget)}
        title="Changer l’effet de la couche"
      >
        <Thumb thumb={props.thumb} className="mini" />
        <span className="technique-name">{props.name}</span>
        <span className="chevron" aria-hidden="true" />
      </button>
      {spec && <p className="technique-desc">{spec.description}</p>}
      <Segmented
        label="Mode"
        value={c.mode}
        options={MODES.map((m) => ({
          id: m.id,
          label: m.label,
          icon: <Icon name={m.icon} />,
          hint: `${m.label} : ${m.help}`,
        }))}
        onChange={(mode) => props.onChange({ ...c, mode })}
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
          onChange={(v) => props.onChange({ ...c, gap: v })}
          help="La surface de la couche élargie de cet écart (négatif : rétrécie), pour laisser du blanc autour."
        />
      )}
      <ChoiceField
        label="Stylo"
        value={c.pen}
        min={0}
        choices={['Calque : selon l’effet', ...Array.from({ length: PENS }, (_, k) => `Calque ${k + 1}`)]}
        onChange={(v) => props.onChange({ ...c, pen: v })}
        help="Le calque (le stylo) de ses traits. Deux calques se tracent l’un après l’autre, avec deux stylos. Selon l’effet : les calques que l’effet donne lui-même."
      />
      {!isSelf && (
        <SeedField
          label="Graine de la couche"
          value={c.seed}
          max={MAX_SEED}
          onChange={(v) => props.onChange({ ...c, seed: v })}
          help="S’ajoute à la graine du sketch : deux couches du même effet diffèrent."
        />
      )}
      {spec && spec.params.length > 0 && (
        <GeneratorFields
          spec={{ id: spec.id, name: spec.name, description: '', params: spec.params }}
          values={values}
          mmPerPx={null}
          onChange={setParam}
        />
      )}

      <h3 className="inspector-sub">Modificateurs</h3>
      <div className="mod-chips">
        {c.modifiers.map((m, k) => (
          <button
            key={k}
            type="button"
            className={`mod-chip${k === open ? ' on' : ''}`}
            aria-expanded={k === open}
            onClick={() => props.onOpenModifier(k === open ? null : k)}
            title="Afficher ses réglages"
          >
            <span className="mod-order">{k + 1}</span>
            {props.modifiers.find((x) => x.id === m.id)?.name ?? m.id}
          </button>
        ))}
        <button
          type="button"
          className="mod-chip add"
          onClick={(e) => props.onAddModifier(e.currentTarget)}
          title="Transformer les traits de la couche : déformer, répéter, épaissir, encadrer…"
        >
          <Icon name="plus" size={13} /> Modificateur
        </button>
      </div>
      {opened && open !== null && (
        <div className="modifier">
          <div className="technique-head">
            <Thumb thumb={modifierThumb(opened.id, props.thumbIndex)} className="mini" />
            <strong className="technique-name">{openedSpec?.name ?? opened.id}</strong>
            <span className="icon-group">
              <button
                type="button"
                className="icon"
                disabled={open === 0}
                onClick={() => {
                  props.onChange({ ...c, modifiers: move(c.modifiers, open, -1) })
                  props.onOpenModifier(open - 1)
                }}
                title="Appliquer plus tôt"
                aria-label="Appliquer plus tôt"
              >
                <Icon name="arrowUp" />
              </button>
              <button
                type="button"
                className="icon"
                disabled={open === c.modifiers.length - 1}
                onClick={() => {
                  props.onChange({ ...c, modifiers: move(c.modifiers, open, 1) })
                  props.onOpenModifier(open + 1)
                }}
                title="Appliquer plus tard"
                aria-label="Appliquer plus tard"
              >
                <Icon name="arrowDown" />
              </button>
              <button
                type="button"
                className="icon danger"
                onClick={() => {
                  props.onChange({ ...c, modifiers: c.modifiers.filter((_, x) => x !== open) })
                  props.onOpenModifier(null)
                }}
                title="Retirer ce modificateur"
                aria-label="Retirer ce modificateur"
              >
                <Icon name="close" size={13} />
              </button>
            </span>
          </div>
          {openedSpec && (
            <>
              <p className="technique-desc">{openedSpec.description}</p>
              <GeneratorFields
                spec={{ id: openedSpec.id, name: openedSpec.name, description: '', params: openedSpec.params }}
                values={opened.params}
                mmPerPx={null}
                onChange={(name, v) => setModifier(open, { ...opened, params: { ...opened.params, [name]: v } })}
              />
            </>
          )}
        </div>
      )}
    </div>
  )
}
