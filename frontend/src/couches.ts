// Default settings of a technique, and the couches that draw an image (CMP-6, CMP-7).
import type { Couche, GeneratorChoice, GeneratorSpec, Trace } from './api'

export const FIELD = 'field' // the Gris tracé effect
export const IMAGE_SOURCE = 1 // its grey source that is the image
const LEVELS = 'levels'

export function defaults(spec: GeneratorSpec): GeneratorChoice {
  return { id: spec.id, params: Object.fromEntries(spec.params.map((p) => [p.name, p.default])) }
}

/** The open sketch as the one couche of its own composition, as the sketch alone draws. */
export const SELF_COUCHE: Couche = {
  uid: 'self',
  effect: { id: 'self', params: {} },
  mode: 'draw',
  gap: 1,
  pen: 0,
  seed: 0,
  visible: true,
  modifiers: [],
}

export function uid(): string {
  return Math.random().toString(36).slice(2, 10)
}

/** A Gris tracé couche of the image, over the whole image, on its own output layer. */
export function imageCouche(id: string, name: string, pen: number, trace: Trace): Couche {
  return {
    uid: id,
    name,
    effect: { id: FIELD, params: { field: IMAGE_SOURCE, margin: 0 } },
    mode: 'draw',
    gap: 1,
    pen,
    seed: 0,
    visible: true,
    modifiers: [],
    trace,
  }
}

/** The zone and techniques of a new Gris tracé couche: the first technique in an image,
 * the levels of the shaders elsewhere. */
export function newTrace(generators: GeneratorSpec[], inImage: boolean): Trace {
  const spec = inImage ? generators[0] : (generators.find((g) => g.id === LEVELS) ?? generators[0])
  // the catalogue not loaded yet: the technique by id, its settings left to their defaults
  const choice = spec ? defaults(spec) : { id: inImage ? 'centerline' : LEVELS, params: {} }
  return { darker_than: 100, lighter_than: 0, color: null, generators: [choice] }
}

/** CMP-7: what an image opens with, one Gris tracé couche of its image. */
export function imageCouches(generators: GeneratorSpec[]): Couche[] {
  return [imageCouche('image', 'Calque 1', 1, newTrace(generators, true))]
}

/** Whether a couche draws the image of an image document, on its pixels (ARC-7 applies). */
export function drawsImage(c: Couche): boolean {
  return c.effect.id === FIELD && Number(c.effect.params.field) === IMAGE_SOURCE
}

/** The first output layer no couche uses yet. */
export function nextPen(couches: Couche[]): number {
  return Math.max(0, ...couches.map((c) => c.pen)) + 1
}

/** The techniques of a couche in a few words: "Hachures tonales + Contours par seuil". */
export function traceSummary(trace: Trace, generators: GeneratorSpec[]): string {
  if (!trace.generators.length) return 'Aucune technique'
  return trace.generators.map((c) => generators.find((g) => g.id === c.id)?.name ?? c.id).join(' + ')
}
