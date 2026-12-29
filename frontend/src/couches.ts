// What the couches of a sheet are made of (CMP-6 to CMP-10): their images, the defaults of a
// new couche, and which couches a merge takes.
import type { Couche, EffectSpec, GeneratorChoice, GeneratorSpec, Shade, SheetImage, Trace, Zone } from './api'

export const SELF = 'self' // the open sketch
export const SKETCH_PREFIX = 'sketch:' // another sketch of the folder
export const FIELD = 'field' // the Gris tracé effect
export const DRAWING = 'drawing' // the lines of a file, or made by hand
export const IMAGE_SOURCE = 1 // the grey source that is the couche's image
export const FOLLOW = 'follow' // the modifier that makes any effect follow the couche's image
const LEVELS = 'levels'

export function defaults(spec: GeneratorSpec): GeneratorChoice {
  return { id: spec.id, params: Object.fromEntries(spec.params.map((p) => [p.name, p.default])) }
}

export function uid(): string {
  return Math.random().toString(36).slice(2, 10)
}

/** A couche of an effect at its defaults. */
export function newCouche(effect: string): Couche {
  return { uid: uid(), effect: { id: effect, params: {} }, mode: 'draw', gap: 1, pen: 0, seed: 0, visible: true, modifiers: [] }
}

/** The open sketch as the one couche of its own composition, as the sketch alone draws. */
export const SELF_COUCHE: Couche = { ...newCouche(SELF), uid: 'self' }

/** An empty couche to draw on by hand (CMP-10). */
export function handCouche(pen: number): Couche {
  return { ...newCouche(DRAWING), name: 'Crayon', pen, asset: null }
}

/** The zone and techniques of a new Gris tracé couche: the first technique for an image, the
 * levels of the shaders for a computed grey. */
export function newTrace(generators: GeneratorSpec[], ofImage: boolean): Trace {
  const spec = ofImage ? generators[0] : (generators.find((g) => g.id === LEVELS) ?? generators[0])
  // the catalogue not loaded yet: the technique by id, its settings left to their defaults
  const choice = spec ? defaults(spec) : { id: ofImage ? 'centerline' : LEVELS, params: {} }
  return { darker_than: 100, lighter_than: 0, color: null, generators: [choice] }
}

/** Whether a couche traces its image, on its pixels (ARC-7 applies). */
export function drawsImage(c: Couche): boolean {
  return c.effect.id === FIELD && Boolean(c.image) && Number(c.effect.params.field) === IMAGE_SOURCE
}

/** Whether a couche with this effect reads an image, if it has one: a sketch may, an effect
 * does when the grey it follows is the image. */
export function readsImage(effect: { id: string; params: Couche['effect']['params'] }, spec: EffectSpec | undefined): boolean {
  if (effect.id === SELF || effect.id.startsWith(SKETCH_PREFIX)) return true
  const source = spec?.params.find((p) => p.name === 'field')
  return source !== undefined && Number(effect.params.field ?? source.default) === IMAGE_SOURCE
}

/** Whether a modifier of a couche follows its image. */
export function followsImage(c: Couche): boolean {
  return c.modifiers.some((m) => m.id === FOLLOW)
}

export const PENS = 'pens' // the modifier that shares a couche's lines out between pens

/** Whether a couche's lines go to the pens of a modifier, not to its own. */
export function sharesPens(c: Couche): boolean {
  return c.modifiers.some((m) => m.id === PENS)
}

/** A couche with one output layer replaced by another: its pen, and those of its modifiers. */
export function withLayer(c: Couche, from: number, to: number): Couche {
  const swap = (id: number) => (id === from ? to : id)
  const modifiers = c.modifiers.map((m) =>
    m.id === PENS && m.params.pens !== undefined
      ? { ...m, params: { ...m.params, pens: [...new Set(String(m.params.pens).split(',').map((v) => swap(Number(v))))].join(',') } }
      : m,
  )
  return { ...c, pen: swap(c.pen), modifiers }
}

/** How a couche sees the grey of its image: a Gris tracé with its own contrast and inversion. */
export function shadeOf(c: Couche, images: Record<string, SheetImage>): Shade | null {
  const image = c.image ? images[c.image] : undefined
  if (!image?.asset) return null
  const field = c.effect.id === FIELD
  return {
    asset: image.asset,
    image: image.params,
    contrast: field ? Number(c.effect.params.field_contrast ?? 1) : 1,
    invert: field ? Boolean(c.effect.params.field_invert) : false,
  }
}

/** CMP-5: what chance leaves alone: a locked couche, an image, the lines of a file. */
export function keptByChance(c: Couche): boolean {
  return Boolean(c.locked) || isOwn(c)
}

/** STY-2: the pen of a new couche: that of the couche selected, else of the first couche
 * with a pen; 0, the effect's own pens, when none has one. */
export function newPen(couches: Couche[], selected?: Couche): number {
  return selected?.pen || couches.find((c) => c.pen > 0)?.pen || 0
}

/** The techniques of a couche in a few words: "Hachures tonales + Contours par seuil". */
export function traceSummary(trace: Trace, generators: GeneratorSpec[]): string {
  if (!trace.generators.length) return 'Aucune technique'
  return trace.generators.map((c) => generators.find((g) => g.id === c.id)?.name ?? c.id).join(' + ')
}

/** Its transform, for a couche that takes the place of another. */
export function placeOf(c: Couche | undefined): Pick<Couche, 'dx' | 'dy' | 'scale' | 'rotation'> {
  return { dx: c?.dx ?? 0, dy: c?.dy ?? 0, scale: c?.scale ?? 100, rotation: c?.rotation ?? 0 }
}

/** What an example or a new draw leaves on the sheet: images, files, hand-drawn lines. */
export function isOwn(c: Couche): boolean {
  return Boolean(c.image) || c.effect.id === DRAWING
}

type Images = Record<string, SheetImage>

/** The images some couche reads: the others are left behind by couches since deleted. */
export function usedImages(images: Images, couches: Couche[] | null | undefined): Images {
  const used = new Set((couches ?? []).map((c) => c.image))
  return Object.fromEntries(Object.entries(images).filter(([key]) => used.has(key)))
}

/** The images of a preset or of an older export, the ones without a file bound to the image
 * already on the sheet. */
export function boundImages(images: Images, current: Images, couches: Couche[] | null | undefined): Images {
  const own = Object.values(usedImages(current, couches))[0]
  return Object.fromEntries(
    Object.entries(images).map(([key, image]) => [
      key,
      image.asset || !own ? image : { ...image, asset: own.asset, name: own.name },
    ]),
  )
}

/** What of the couches decides where the drawing lies: when it changes, a drawing fitted to
 * the sheet would jump. */
export function placeKey(couches: Couche[] | null): string {
  return JSON.stringify(
    (couches ?? []).map((c) => [
      c.uid, c.visible, c.effect.id, c.image, c.asset, c.modifiers.length > 0, c.dx, c.dy, c.scale, c.rotation,
    ]),
  )
}

/** The couches of a preset: those of an image take the place and size of the image already
 * on the sheet, so that a preset never moves it. */
export function boundCouches(couches: Couche[], images: Images, current: Couche[] | null | undefined): Couche[] {
  const own = (current ?? []).find((c) => c.image)
  if (!own) return couches
  return couches.map((c) => (c.image && !images[c.image]?.asset ? { ...c, ...placeOf(own) } : c))
}

// --- merging (CMP-9) ----------------------------------------------------------------------------

/** The couches to merge so that this one and the next below become one and the drawing stays
 * the same: both, or, when one of them hides or masks what is under it, all the way down.
 * Null when there is nothing below. */
export function mergeDown(couches: Couche[], id: string): Couche[] | null {
  const from = couches.slice(couches.findIndex((c) => c.uid === id)).filter((c) => c.visible)
  if (from.length < 2 || from[0].uid !== id) return null
  const pair = from.slice(0, 2)
  return pair.every((c) => c.mode === 'draw') ? pair : from
}

/** Whether a couche can become plain lines by itself: a mask would lose what it does. */
export function canFreeze(c: Couche): boolean {
  return c.visible && c.mode === 'draw' && (c.effect.id !== DRAWING || Boolean(c.edits?.length || c.modifiers.length))
}

/** The merged couche in the place of the topmost of those it was made of. */
export function withMerged(couches: Couche[], uids: string[], merged: Couche): Couche[] {
  const at = couches.findIndex((c) => uids.includes(c.uid))
  return couches.flatMap((c, i) => (i === at ? [merged] : uids.includes(c.uid) ? [] : [c]))
}

/** The couches of an image split by colour, in the place of the ones they come from. */
export function withSeparated(couches: Couche[], from: (c: Couche) => boolean, separated: Couche[]): Couche[] {
  const at = couches.findIndex(from)
  return couches.flatMap((c, i) => (i === at ? separated : from(c) ? [] : [c]))
}

// --- the zone of an image (GEN-4, GEN-12) ---

export type PickMode = 'grey' | 'color' // what the pipette takes

const BAND = 10 // %, each side of a grey picked
const TOLERANCE = 20 // ΔE, of a colour picked

/** The zone around a picked grey or colour. */
export function picked(zone: Zone, mode: PickMode, value: { grey: number; color: string }): Zone {
  if (mode === 'color') return { ...zone, color: value.color, tolerance: zone.tolerance ?? TOLERANCE }
  const lo = Math.max(0, Math.round(value.grey - BAND))
  const hi = Math.min(100, Math.round(value.grey + BAND))
  return { ...zone, lighter_than: lo, darker_than: Math.max(hi, lo + 1) }
}
