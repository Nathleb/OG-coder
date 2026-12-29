// The couches of a sheet (CMP-1, CMP-7), stacked like layers in a paint program. Each couche
// draws an image, an effect, a sketch, the lines of a file or lines made by hand, goes through
// its modifiers, and draws, covers or masks the couches below it. The outline lists the
// couches in compact rows, the inspector under it shows the settings of the selected one.
import { useRef, useState, type ReactNode } from 'react'
import { api, sketches, type Couche, type CoucheMode, type EffectCatalogue, type EffectSpec, type GeneratorSpec, type ImageParams, type ParamSpec, type ParamValue, type BoxPen, type Pen, type SheetImage, type SketchFile, type Step, WHOLE_ZONE } from './api'
import {
  canFreeze,
  DRAWING,
  drawsImage,
  FIELD,
  IMAGE_SOURCE,
  isOwn,
  keptByChance,
  mergeDown,
  newCouche,
  newPen,
  newTrace,
  readsImage,
  SELF,
  SELF_COUCHE,
  shadeOf,
  SKETCH_PREFIX,
  traceSummary,
  uid,
  usedImages,
  followsImage, PENS, sharesPens } from './couches'
import { DiceButton, NumberField, SeedField, Segmented } from './fields'
import { MoreMenu } from './floating'
import { PenPicker, PenSwatch } from './penPicker'
import { LAYER_COLORS } from './geometry'
import { CardPicker, Thumb, type PickItem, type ThumbSource } from './picker'
import { firstSentence, fr } from './text'
import { thumbSrcSet, thumbUrl, useThumbIndex, type ThumbIndex } from './thumbs'
import { ImageBlock } from './imageBlock'
import { unlocked } from './chance'
import { drawMotif } from './motif'
import { somePens } from './penBox'
import { PensField } from './pensField'
import { MotifEditor } from './motifEditor'
import { SurfaceField } from './surfaceField'
import { DrawAllButton, GeneratorFields, TraceEditor } from './trace'
import { ZoneEditor, type ZoneTools } from './zone'
import { Icon, type IconName } from './ui'

const SKETCHES_CATEGORY = 'Sketches'
const MAX_SEED = 99999
const COUCHE_FILES = 'image/*,.svg,.gcode,.nc,.ngc,.gc,.tap,.txt'
const MAX_SHIFT = 20000 // mm, as the server bounds it
const MAX_SCALE = 100000 // %

const MODES: { id: CoucheMode; label: string; icon: IconName; help: string }[] = [
  { id: 'draw', label: 'Tracer', icon: 'modeDraw', help: 'ses traits s’ajoutent à ceux du dessous.' },
  { id: 'cover', label: 'Cache', icon: 'modeCover', help: 'tracée, elle efface le dessous sous sa surface.' },
  { id: 'clip', label: 'Masque', icon: 'modeClip', help: 'non tracée, le dessous ne reste que dans sa surface.' },
  { id: 'cut', label: 'Évide', icon: 'modeCut', help: 'non tracée, le dessous disparaît dans sa surface.' },
]
const MODE_HELP =
  'La surface d’une couche : l’intérieur de ses formes fermées et l’épaisseur de ses traits (un texte : ses traits seuls), élargie de l’écart. ' +
  MODES.map((m) => `${m.label} : ${m.help}`).join(' ')

/** GEN-12: the colours the couches of an image share out, each pixel going to the nearest. */
function sharedColors(couches: Couche[], image: string | null | undefined): string[] {
  const zones = couches.filter((c) => image && c.image === image).map((c) => (c.effect.id === FIELD ? c.trace : c.zone))
  return [...new Set(zones.flatMap((z) => (z?.color && z.tolerance == null ? [z.color.toLowerCase()] : [])))]
}

/** What draws the couches that are lines rather than an effect. */
const DRAWING_SPEC: EffectSpec = {
  id: DRAWING,
  name: 'Dessin',
  category: '',
  description: 'Des traits à leur place : ceux d’un fichier, de couches fusionnées, ou tracés à la main avec le crayon.',
  params: [],
}

/** Whether a setting of a couche's effect acts: the scale of a computed grey does not when
 * the grey is the image. */
function shown(c: Couche, p: ParamSpec): boolean {
  return !(c.effect.id === FIELD && p.name === 'field_scale' && Number(c.effect.params.field) === IMAGE_SOURCE)
}

/** The colour of an output layer in the preview, as the preview picks it. */
function penColor(pen: number, pens: Record<string, Pen>, c: Couche): string {
  return pens[pen]?.color || c.trace?.color || LAYER_COLORS[(Math.max(pen, 1) - 1) % LAYER_COLORS.length]
}

/** CMP-8: whether a couche is moved from where its effect draws it. */
function moved(c: Couche): boolean {
  return Boolean(c.dx || c.dy || (c.scale ?? 100) !== 100 || c.rotation)
}

function placeText(c: Couche): string[] {
  return [
    ...(c.dx || c.dy ? [`déplacée ${fr(c.dx ?? 0, 1)} ; ${fr(c.dy ?? 0, 1)} mm`] : []),
    ...((c.scale ?? 100) !== 100 ? [`${fr(c.scale ?? 100, 1)} %`] : []),
    ...(c.rotation ? [`${fr(c.rotation, 1)}°`] : []),
  ]
}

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
  images: Record<string, SheetImage>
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

/** The picture of a couche: its image when it traces one, else what its effect draws. */
function coucheThumb(c: Couche, pics: Pictures): ThumbSource | null {
  if (c.effect.id === DRAWING) return null
  const image = drawsImage(c) && c.image ? pics.images[c.image] : undefined
  return image?.asset ? { src: api.sourceUrl(image.asset, image.params, 200), ink: false } : effectThumb(c.effect.id, pics)
}

function modifierThumb(id: string, index: ThumbIndex | null): ThumbSource | null {
  if (index && !index.modifiers.includes(id)) return null
  return { src: thumbUrl('modifiers', id), srcSet: thumbSrcSet('modifiers', id) }
}

function item(spec: EffectSpec, thumb: ThumbSource | null, group = spec.category): PickItem {
  return { id: spec.id, name: spec.name, line: firstSentence(spec.description), title: spec.description, group, thumb }
}

type Picking =
  | { kind: 'add'; anchor: HTMLElement }
  | { kind: 'change'; anchor: HTMLElement }
  | { kind: 'modifier'; anchor: HTMLElement }

/** The open sketch, as a couche of its own composition. */
export interface SelfSketch {
  file: string
  name: string
  params: ParamSpec[]
  values: Record<string, ParamValue>
  onChange: (values: Record<string, ParamValue>) => void
}

export function CompositionEditor(props: {
  couches: Couche[] | null // null: the sketch alone
  onChange: (couches: Couche[] | null) => void
  images: Record<string, SheetImage>
  onImage: (key: string, params: (p: ImageParams) => ImageParams) => void
  onAddFile: (file: File) => void // CMP-7: a couche of an image, an SVG or a G-code
  onImageFile: (couche: Couche, file: File) => void // another image for this couche
  onDraw: () => void // CMP-10: an empty couche, the pencil in hand
  onMerge: (couches: Couche[], all?: boolean) => void // CMP-9
  onReroll: () => void // CMP-5
  usedLayers: number[] // the output layers drawn on, a new pen takes another
  cropping: string | null // the image being cropped, by key
  onCrop: (key: string | null) => void
  onImageCopy: (key: string, image: SheetImage) => void
  catalogue: EffectCatalogue | null
  self: SelfSketch | null // null: a sheet without a sketch of its own
  sketchFiles: SketchFile[]
  selected: string | null // uid of the selected couche
  onSelect: (uid: string) => void
  generators: GeneratorSpec[] // the techniques of a Gris tracé couche (CMP-6)
  mmPerPx: (couche: Couche) => number | null // a pixel of its image on paper
  pens: Record<string, Pen> // STY-2: the pens of the output layers
  box: BoxPen[] // STY-1: the user's pens
  onChoosePen: (couche: string, pen: string) => void // a pen of the box, or 'effect'
  onInks: (pens: string[]) => number[] // CMP-12: the output layers of pens of the box
  onBox: (box: BoxPen[]) => void
  onSeparate: (couche: Couche, count: number) => Promise<void> // GEN-12
  onCompare: (couche: string, technique: number | null) => void // every technique on the image
  zoneTools: ZoneTools // GEN-4, GEN-12: the pipette and the zone over the image
}) {
  const { catalogue } = props
  const couches = props.couches ?? (props.self ? [SELF_COUCHE] : [])
  const images = usedImages(props.images, couches)
  const index = useThumbIndex()
  const pics: Pictures = { index, files: props.sketchFiles, self: props.self?.file ?? '', images }
  const file = useRef<HTMLInputElement>(null)
  const [picking, setPicking] = useState<Picking | null>(null)
  const [penPicking, setPenPicking] = useState<{ anchor: HTMLElement; uid: string } | null>(null)
  const penOf = penPicking ? couches.find((c) => c.uid === penPicking.uid) : undefined
  const [openModifier, setOpenModifier] = useState<number | null>(0)
  const effects = catalogue?.effects ?? []
  const modifiers = catalogue?.modifiers ?? []
  const set = (next: Couche[]) => props.onChange(next)
  const at = Math.max(0, couches.findIndex((c) => c.uid === props.selected))
  const couche = couches[at] as Couche | undefined
  const update = (c: Couche) => set(couches.map((x, k) => (k === at ? c : x)))

  const selfSpec: EffectSpec | null = props.self && {
    id: SELF,
    name: props.self.name,
    category: 'Ce sketch',
    description: 'Le dessin du fichier ouvert, avec ses réglages.',
    params: props.self.params,
  }
  const specOf = (id: string): EffectSpec | undefined =>
    id === SELF ? (selfSpec ?? undefined) : id === DRAWING ? DRAWING_SPEC : effects.find((e) => e.id === id)
  const nameOf = (id: string) => specOf(id)?.name ?? id.replace(SKETCH_PREFIX, '')
  const titleOf = (c: Couche) => c.name || nameOf(c.effect.id)

  const builtIn = effects.filter((e) => e.category !== SKETCHES_CATEGORY)
  const folder = effects.filter(
    (e) => e.category === SKETCHES_CATEGORY && e.id !== SKETCH_PREFIX + (props.self?.file ?? ''),
  )
  const own = selfSpec ? [item(selfSpec, effectThumb(SELF, pics))] : []
  const effectTabs = [
    {
      id: 'effects',
      label: 'Effets',
      items: [...own, ...builtIn.map((e) => item(e, effectThumb(e.id, pics)))],
    },
    {
      id: 'sketches',
      label: 'Effets codés (Python)',
      items: folder.map((e) => ({ ...item(e, effectThumb(e.id, pics), ''), line: '' })),
      empty: 'Aucun programme dans le dossier Sketches.',
    },
  ]
  /** A couche with this effect. What it can follow is the image of the couche, or the one
   * already on the sheet; a Gris tracé couche starts by tracing it. */
  const withEffect = (c: Couche, id: string): Couche => {
    const image = c.image ?? couche?.image ?? Object.keys(images)[0] ?? null
    if (id === FIELD) {
      const params: Record<string, ParamValue> = image ? { field: IMAGE_SOURCE, margin: 0 } : {}
      // its zone is in its trace: the zone of the effect it was goes
      return { ...c, effect: { id, params }, image, trace: newTrace(props.generators, image !== null), zone: null, asset: null }
    }
    const effect = { id, params: {} }
    const reads = id !== SELF && !id.startsWith(SKETCH_PREFIX) && readsImage(effect, specOf(id))
    return { ...c, effect, image: reads || c.zone || followsImage(c) ? image : null, trace: undefined, asset: null }
  }
  const addCouche = (id: string) => {
    // an effect with several inks keeps them, each on its layer
    const pen = specOf(id)?.inks ? 0 : newPen(couches, couche)
    const fresh = withEffect({ ...newCouche(id), pen }, id)
    set([fresh, ...couches])
    props.onSelect(fresh.uid)
  }
  const visible = couches.filter((c) => c.visible)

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
        {!isOwn(c) && (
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
        )}
        <button
          type="button"
          className="icon row-pen"
          onClick={(e) => {
            e.stopPropagation()
            if (!sharesPens(c)) return setPenPicking({ anchor: e.currentTarget, uid: c.uid })
            props.onSelect(c.uid)
            setOpenModifier(c.modifiers.findIndex((m) => m.id === PENS))
          }}
          title={`Stylo : ${sharesPens(c) ? 'ceux de son dégradé' : c.pen > 0 ? props.pens[c.pen]?.name || `calque ${c.pen}` : 'ceux de l’effet'}. Cliquer pour en changer`}
          aria-label={`Stylo de la couche ${titleOf(c)}`}
        >
          {c.pen > 0 && !sharesPens(c) ? <PenSwatch color={penColor(c.pen, props.pens, c)} width={props.pens[c.pen]?.width} /> : <PenSwatch own />}
        </button>
        {c.effect.id === DRAWING ? <span className="mini thumb own-lines" aria-hidden="true"><Icon name="pencil" /></span> : <Thumb thumb={coucheThumb(c, pics)} className="mini" />}
        <span className="row-text">
          <span className="row-name">{titleOf(c)}</span>
          <span className="row-sub">
            <span className={`mode-tag ${c.mode}`}>{mode?.label}</span>
            {[
              ...(c.trace ? [traceSummary(c.trace, props.generators)] : []),
              ...c.modifiers.map((m) => modifiers.find((x) => x.id === m.id)?.name ?? m.id),
              ...placeText(c),
              ...(c.edits?.length ? [`${c.edits.length} retouche${c.edits.length > 1 ? 's' : ''}`] : []),
            ].join(' · ')}
          </span>
        </span>
        <MoreMenu
          title="Actions de la couche"
          actions={[
            {
              label: 'Dupliquer',
              onClick: () => {
                const copy = { ...c, uid: uid(), name: c.name ? `${c.name} (copie)`.slice(0, 60) : '' } // the same pen
                set([...couches.slice(0, i + 1), copy, ...couches.slice(i + 1)])
                props.onSelect(copy.uid)
              },
            },
            { label: 'Monter (par-dessus)', disabled: i === 0, onClick: () => set(move(couches, i, -1)) },
            { label: 'Descendre', disabled: i === couches.length - 1, onClick: () => set(move(couches, i, 1)) },
            {
              label: 'Fusionner avec celle du dessous',
              disabled: mergeDown(couches, c.uid) === null,
              onClick: () => props.onMerge(mergeDown(couches, c.uid) ?? []),
            },
            { label: 'Figer en simples traits', disabled: !canFreeze(c), onClick: () => props.onMerge([c]) },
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
        <h2 data-tip="Une couche est un dessin posé sur la feuille : une image, un effet, un fichier. Elles s’empilent, la première de la liste par-dessus.">Couches</h2>
        <MoreMenu
          title="Actions des couches"
          actions={[
            { label: 'Tout fusionner en une couche de traits', disabled: visible.length < 2, onClick: () => props.onMerge(visible, true) },
            ...(props.couches !== null && props.self
              ? [{ label: 'Revenir au sketch seul, sans couches', onClick: () => props.onChange(null) }]
              : []),
          ]}
        />
      </div>
      <input
        ref={file}
        type="file"
        accept={COUCHE_FILES}
        hidden
        onChange={(e) => {
          const picked = e.target.files?.[0]
          if (picked) props.onAddFile(picked)
          e.target.value = ''
        }}
      />
      <div className="add-couche" role="group" aria-label="Ajouter une couche">
        <button type="button" onClick={() => file.current?.click()} title="Ajouter une image, un SVG ou un G-code (ou le déposer sur la fenêtre)">
          <Icon name="image" /> Image, SVG…
        </button>
        <button
          type="button"
          onClick={(e) => setPicking({ kind: 'add', anchor: e.currentTarget })}
          title="Ajouter un effet, ou un dessin programmé en Python"
        >
          <Icon name="plus" /> Effet
        </button>
        <button type="button" onClick={props.onDraw} title="Ajouter une couche vide et y tracer au crayon">
          <Icon name="pencil" /> Crayon
        </button>
      </div>
      {couches.length === 0 ? (
        <p className="muted small outline-empty">La feuille est vide : ajoutez une image, un effet ou un trait de crayon.</p>
      ) : (
        <div className="outline" role="listbox" aria-label="Couches">
          {rows}
        </div>
      )}
      <div className="outline-actions">
        {(couches.length === 0 || couches.some((c) => !keptByChance(c))) && (
          <DiceButton
            onClick={props.onReroll}
            label="Relancer le hasard (R) : retire les effets non verrouillés, leurs modificateurs et leurs réglages ; les images et les dessins restent (Ctrl+Z revient en arrière)"
          />
        )}
      </div>
      <p className="help">
        Les couches s’empilent, la première de la liste par-dessus. Chacune a sa source (une image, un effet, un
        sketch, un SVG, vos traits), ses modificateurs, sa taille et sa place, puis trace, cache ou masque les couches
        du dessous. Le menu ⋯ d’une couche la fusionne avec celle du dessous : il n’en reste que les traits, à leur
        place. La gomme et le crayon sont au-dessus du dessin (touche G). Ctrl+Z revient en arrière.
      </p>

      {couche && (
        <CoucheInspector
          key={couche.uid}
          couche={couche}
          spec={specOf(couche.effect.id)}
          name={nameOf(couche.effect.id)}
          thumb={effectThumb(couche.effect.id, pics)}
          images={images}
          sharedBy={couches.filter((c) => c.image && c.image === couche.image).length}
          onImage={props.onImage}
          onImageCopy={props.onImageCopy}
          onImageFile={(f) => props.onImageFile(couche, f)}
          cropping={props.cropping}
          onCrop={props.onCrop}
          onSeparate={(count) => props.onSeparate(couche, count)}
          modifiers={modifiers}
          thumbIndex={index}
          self={props.self}
          generators={props.generators}
          mmPerPx={drawsImage(couche) ? props.mmPerPx(couche) : null}
          pens={props.pens}
          box={props.box}
          onBox={props.onBox}
          onInks={props.onInks}
          onOpenPen={(anchor) => setPenPicking({ anchor, uid: couche.uid })}
          onCompare={drawsImage(couche) ? (t) => props.onCompare(couche.uid, t) : undefined}
          zoneTools={props.zoneTools}
          colors={sharedColors(couches, couche.image)}
          onChange={update}
          onChangeEffect={(anchor) => setPicking({ kind: 'change', anchor })}
          onAddModifier={(anchor) => setPicking({ kind: 'modifier', anchor })}
          openModifier={openModifier}
          onOpenModifier={setOpenModifier}
        />
      )}

      {penPicking && penOf && (
        <PenPicker
          anchor={penPicking.anchor}
          box={props.box}
          current={penOf.pen > 0 ? (props.pens[penOf.pen]?.box ?? null) : 'effect'}
          effect={penOf.effect.id !== FIELD}
          onPick={(pen) => {
            props.onChoosePen(penOf.uid, pen)
            setPenPicking(null)
          }}
          onBox={props.onBox}
          onClose={() => setPenPicking(null)}
        />
      )}
      {picking && picking.kind !== 'modifier' && (
        <CardPicker
          anchor={picking.anchor}
          title={picking.kind === 'add' ? 'Ajouter une couche' : 'Changer l’effet de la couche'}
          tabs={effectTabs}
          tab={picking.kind === 'change' && couche?.effect.id.startsWith(SKETCH_PREFIX) ? 'sketches' : 'effects'}
          value={picking.kind === 'change' ? couche?.effect.id : undefined}
          onClose={() => setPicking(null)}
          onPick={(id) => {
            if (picking.kind === 'add') {
              addCouche(id)
            } else if (couche && couche.effect.id !== id) {
              update(withEffect(couche, id))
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
            const params: Couche['effect']['params'] = {}
            if (id === PENS) {
              // the couche's own pen first, then others of the box
              const own = props.pens[couche.pen]?.box
              const others = somePens(props.box, props.box.length).filter((b) => b !== own)
              params.pens = props.onInks([...(own ? [own] : []), ...others].slice(0, 3)).join(',')
            }
            const next = { ...couche, modifiers: [...couche.modifiers, { id, params }] }
            // one that follows an image takes the one on the sheet
            if (followsImage(next)) next.image = couche.image ?? Object.keys(images)[0] ?? null
            update(next)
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
  self: SelfSketch | null
  images: Record<string, SheetImage>
  sharedBy: number
  onImage: (key: string, params: (p: ImageParams) => ImageParams) => void
  onImageCopy: (key: string, image: SheetImage) => void
  onImageFile: (file: File) => void
  cropping: string | null
  onCrop: (key: string | null) => void
  onSeparate: (count: number) => Promise<void>
  zoneTools: ZoneTools
  colors: string[] // the colours the couches of its image share out (GEN-12)
  generators: GeneratorSpec[]
  mmPerPx: number | null
  pens: Record<string, Pen>
  box: BoxPen[]
  onBox: (box: BoxPen[]) => void
  onInks: (pens: string[]) => number[]
  onOpenPen: (anchor: HTMLElement) => void
  onCompare?: (technique: number | null) => void
  onChange: (c: Couche) => void
  onChangeEffect: (anchor: HTMLElement) => void
  onAddModifier: (anchor: HTMLElement) => void
  openModifier: number | null
  onOpenModifier: (k: number | null) => void
}) {
  const { couche: c, spec } = props
  const self = c.effect.id === SELF ? props.self : null
  const values = self ? self.values : c.effect.params
  const setParam = (name: string, v: ParamValue) => {
    if (self) return self.onChange({ ...self.values, [name]: v })
    const next = { ...c, effect: { ...c.effect, params: { ...c.effect.params, [name]: v } } }
    // a grey that becomes the image takes the one on the sheet, one that no longer is leaves it
    if (name === 'field' && Number(v) === IMAGE_SOURCE) next.image = c.image ?? Object.keys(props.images)[0] ?? null
    else if (name === 'field' && !c.trace?.color && !followsImage(c)) next.image = null
    props.onChange(next)
  }
  // the dice of the effect: never the grey it follows (a framing), so no image to take
  const setParams = (drawn: Record<string, ParamValue>) => {
    if (self) return self.onChange({ ...self.values, ...drawn })
    props.onChange({ ...c, effect: { ...c.effect, params: { ...c.effect.params, ...drawn } } })
  }
  // a composed pattern is drawn as a whole: its elements, and a tile of a size that suits them
  const composed = spec?.params.some((p) => p.editor === 'motif')
  const setLocks = (locks: string[]) => props.onChange({ ...c, effect: { ...c.effect, locks } })
  const drawing = c.effect.id === DRAWING
  const isSketch = c.effect.id === SELF || c.effect.id.startsWith(SKETCH_PREFIX)
  const reads = readsImage(c.effect, spec)
  const follows = followsImage(c)
  const field = c.effect.id === FIELD
  const shade = shadeOf(c, props.images)
  const zoneProps = { couche: c.uid, shade, colors: props.colors, tools: props.zoneTools }
  const zoned = !field && !drawing && Boolean(c.zone)
  // a couche that traces its image does it on its pixels: no seed of its own
  const ofImage = drawsImage(c)
  const pen = c.pen > 0 ? (props.pens[c.pen] ?? {}) : null
  const setModifier = (k: number, step: Step) => props.onChange({ ...c, modifiers: c.modifiers.map((x, i) => (i === k ? step : x)) })
  const open = props.openModifier !== null && props.openModifier < c.modifiers.length ? props.openModifier : null
  const opened = open === null ? null : c.modifiers[open]
  const openedSpec = opened ? props.modifiers.find((x) => x.id === opened.id) : undefined

  return (
    <div className="inspector" aria-label={`Réglages de la couche ${c.name || props.name}`}>
      <div className="inspector-name">
        {c.pen > 0 && <span className="layer-dot" style={{ background: penColor(c.pen, props.pens, c) }} aria-hidden="true" />}
        <input
          className="layer-name"
          value={c.name ?? ''}
          placeholder={props.name}
          onChange={(e) => props.onChange({ ...c, name: e.target.value })}
          aria-label="Nom de la couche"
          title="Le nom de la couche, et de son calque quand elle a son propre calque"
        />
      </div>
      {!drawing && (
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
      )}
      {spec && <p className="technique-desc">{spec.description}</p>}
      {(reads || zoned || follows) && (
        <ImageBlock
          couche={c}
          images={props.images}
          sharedBy={props.sharedBy}
          required={!isSketch || zoned || follows}
          onChange={props.onChange}
          onCopy={props.onImageCopy}
          onParams={props.onImage}
          onFile={props.onImageFile}
          cropping={props.cropping}
          onCrop={props.onCrop}
          onSeparate={props.onSeparate}
        />
      )}
      <h3 className="inspector-sub" data-tip="Comment la couche s’ajoute à celles du dessous, et avec quel stylo.">Tracé</h3>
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
      <div className="field pen-field">
        <span data-tip="Le stylo qui trace cette couche. Les couches du même stylo sont tracées ensemble.">Stylo</span>
        <button
          type="button"
          className="pen-button"
          onClick={(e) => (sharesPens(c) ? props.onOpenModifier(c.modifiers.findIndex((m) => m.id === PENS)) : props.onOpenPen(e.currentTarget))}
          title="Le stylo de ses traits, pris dans votre boîte. Les couches du même stylo sont tracées ensemble, un changement de stylo entre deux stylos."
        >
          {c.pen > 0 && !sharesPens(c) ? (
            <PenSwatch color={penColor(c.pen, props.pens, c)} width={pen?.width} />
          ) : (
            <PenSwatch own />
          )}
          <span className="pen-name">{sharesPens(c) ? 'Dégradé de stylos' : c.pen > 0 ? pen?.name || `Calque ${c.pen}` : 'Stylos de l’effet'}</span>
          <span className="chevron" aria-hidden="true" />
        </button>
      </div>
      {!self && !ofImage && !drawing && (
        <SeedField
          label="Graine de la couche"
          value={c.seed}
          max={MAX_SEED}
          onChange={(v) => props.onChange({ ...c, seed: v })}
          help="S’ajoute à la graine de la feuille : deux couches du même effet diffèrent."
        />
      )}
      {spec && spec.params.length > 0 && (
        <>
          <div className="chance-head">
            <h3 className="inspector-sub" data-tip="Ce qui change le dessin de cet effet. Le dé tire une valeur au hasard, le cadenas la protège du hasard.">Réglages</h3>
            <DrawAllButton
              text="Tout au hasard"
              params={spec.params.filter((p) => shown(c, p))}
              locks={c.effect.locks}
              values={values}
              onDraw={(drawn) => setParams(composed ? { ...drawn, ...unlocked(drawMotif(props.onInks(somePens(props.box, 3))), c.effect.locks) } : drawn)}
            />
          </div>
          <GeneratorFields
            spec={{ id: spec.id, name: spec.name, description: '', params: spec.params.filter((p) => shown(c, p)) }}
            values={values}
            mmPerPx={null}
            onChange={setParam}
            locks={c.effect.locks}
            onLocks={setLocks}
            editors={Object.fromEntries([
              ...spec.params
                .filter((p) => p.editor === 'surface')
                .map((p) => [
                  p.name,
                  (tools: ReactNode) => (
                    <SurfaceField spec={p} value={Number(values[p.name] ?? p.default)} onChange={(v) => setParam(p.name, v)} tools={tools} />
                  ),
                ]),
              ...spec.params
                .filter((p) => p.editor === 'motif')
                .map((p) => [
                  p.name,
                  () => <MotifEditor
                    key={c.uid}
                    value={String(values[p.name] ?? p.default)}
                    tile={['tile_w', 'tile_h'].map((n) =>
                      Number(values[n] ?? spec.params.find((q) => q.name === n)?.default),
                    ) as [number, number]}
                    pens={props.pens}
                    box={props.box}
                    onBox={props.onBox}
                    onInks={props.onInks}
                    onChange={(v) => setParam(p.name, v)}
                    onStart={setParams}
                  />,
                ]),
            ])}
          />
        </>
      )}
      {c.effect.id === FIELD && (
        <TraceEditor
          trace={c.trace ?? newTrace(props.generators, ofImage)}
          onChange={(trace) => props.onChange({ ...c, trace })}
          generators={props.generators}
          mmPerPx={props.mmPerPx}
          zone={{ ...zoneProps, tones: ofImage }}
          onCompare={props.onCompare}
        />
      )}
      {!field && !drawing && (
        <>
          <h3 className="inspector-sub" data-tip="Ne garder les traits de la couche que dans certains gris ou une couleur d’une image.">Zone de l’image</h3>
          {c.zone ? (
            <>
              <ZoneEditor
                {...zoneProps}
                tones
                zone={c.zone}
                onChange={(zone) => props.onChange({ ...c, zone })}
                help="La couche ne garde ses traits que dans ces gris de son image, du noir (0 %) au blanc (100 %), et dans sa couleur si elle en a une ; c’est aussi sa surface pour les modes. La pipette les prend sur l’image."
              />
              <button
                type="button"
                className="ghost"
                onClick={() => props.onChange({ ...c, zone: null, image: reads || follows ? c.image : null })}
                title="La couche trace de nouveau partout"
              >
                Retirer la zone
              </button>
            </>
          ) : (
            <button
              type="button"
              className="ghost add wide"
              onClick={() =>
                props.onChange({ ...c, zone: WHOLE_ZONE, image: c.image ?? Object.keys(props.images)[0] ?? null })
              }
              title="Ne garder les traits de cette couche que dans certains gris ou une couleur d’une image"
            >
              <Icon name="plus" /> Limiter à une zone d’une image
            </button>
          )}
        </>
      )}

      <h3 className="inspector-sub" data-tip="Où est la couche sur la feuille. Les autres couches ne bougent pas.">Place et taille</h3>
      <div className="couche-position">
        <NumberField
          label="Position X (→)"
          unit="mm"
          step={0.5}
          min={-MAX_SHIFT}
          max={MAX_SHIFT}
          slider={false}
          value={c.dx ?? 0}
          onChange={(v) => props.onChange({ ...c, dx: v })}
          help="Déplace la couche vers la droite sur la feuille, après ses modificateurs ; sa surface (cache, masque) et son image la suivent. Le reste de la composition ne bouge pas. Dans l’aperçu : le bouton « Déplacer la couche » de la barre d’outils, ou Alt + glisser."
        />
        <NumberField
          label="Position Y (↑)"
          unit="mm"
          step={0.5}
          min={-MAX_SHIFT}
          max={MAX_SHIFT}
          slider={false}
          value={c.dy ?? 0}
          onChange={(v) => props.onChange({ ...c, dy: v })}
          help="Déplace la couche vers le haut de la feuille ; une valeur négative la déplace vers le bas."
        />
        <NumberField
          label="Taille"
          unit="%"
          step={1}
          min={1}
          max={MAX_SCALE}
          slider={false}
          value={c.scale ?? 100}
          onChange={(v) => props.onChange({ ...c, scale: v })}
          help={
            ofImage
              ? 'La taille de l’image et de ses traits ; 100 % : l’image aussi grande que la feuille le permet.'
              : 'Agrandit ou réduit les traits de la couche autour du centre de la feuille (un dessin : autour de son propre centre).'
          }
        />
        <NumberField
          label="Rotation (↺)"
          unit="°"
          step={5}
          min={-360}
          max={360}
          slider={false}
          value={c.rotation ?? 0}
          onChange={(v) => props.onChange({ ...c, rotation: v })}
          help="Tourne la couche dans le sens inverse des aiguilles d’une montre, son image avec elle."
        />
        {moved(c) && (
          <button
            type="button"
            className="ghost"
            onClick={() => props.onChange({ ...c, dx: 0, dy: 0, scale: 100, rotation: 0 })}
            title="Remettre la couche là où son effet la trace"
          >
            <Icon name="restore" size={13} /> Remettre en place
          </button>
        )}
      </div>
      {c.edits && c.edits.length > 0 && (
        <>
          <h3 className="inspector-sub" data-tip="Les coups de gomme et de crayon donnés sur cette couche. Ils la suivent quand elle bouge.">Retouches à la main</h3>
          <div className="retouches">
            <span className="muted small">
              {c.edits.length} coup{c.edits.length > 1 ? 's' : ''} de gomme ou de crayon
            </span>
            <button type="button" onClick={() => props.onChange({ ...c, edits: c.edits?.slice(0, -1) })} title="Retirer la dernière retouche de cette couche">
              Retirer la dernière
            </button>
            <button type="button" className="danger" onClick={() => props.onChange({ ...c, edits: [] })} title="Retirer toutes les retouches de cette couche">
              Toutes
            </button>
          </div>
        </>
      )}

      <h3 className="inspector-sub" data-tip="Des opérations appliquées aux traits de la couche, l’une après l’autre : déformer, répéter, remplir…">Modificateurs</h3>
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
              {openedSpec && (
                <DrawAllButton
                  params={openedSpec.params}
                  locks={opened.locks}
                  onDraw={(drawn) => {
                    const params = { ...opened.params, ...drawn }
                    if (opened.id === PENS && !opened.locks?.includes('pens')) params.pens = props.onInks(somePens(props.box, 3)).join(',')
                    setModifier(open, { ...opened, params })
                  }}
                />
              )}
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
                locks={opened.locks}
                onLocks={(locks) => setModifier(open, { ...opened, locks })}
                editors={Object.fromEntries(
                  openedSpec.params
                    .filter((p) => p.editor === 'pens')
                    .map((p) => [
                      p.name,
                      (tools: ReactNode) => (
                        <PensField
                          label={p.label}
                          help={p.help}
                          value={String(opened.params[p.name] ?? p.default)}
                          pens={props.pens}
                          box={props.box}
                          onBox={props.onBox}
                          onInks={props.onInks}
                          onChange={(v) => setModifier(open, { ...opened, params: { ...opened.params, [p.name]: v } })}
                          tools={tools}
                        />
                      ),
                    ]),
                )}
              />
            </>
          )}
        </div>
      )}
    </div>
  )
}
