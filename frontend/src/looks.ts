// A look: the settings that make a render, the machine aside (APE-5, APE-8). Presets and
// variants are looks; the variants grid marks the one in use.
import type { CleanupParams, Couche, Paper, ParamValue, Pen, Preset, SheetImage } from './api'
import { DEFAULT_CLEANUP } from './api'
import { boundCouches, boundImages } from './couches'

/** The settings that make a render, the machine aside. */
export interface Look {
  cleanup: CleanupParams
  images: Record<string, SheetImage>
  sketch: Record<string, ParamValue>
  paper?: Paper | null // PAP-1: the sheet it is on; a preset leaves it
  composition?: Couche[] | null // CMP-1, CMP-7
  pens?: Record<string, Pen> // STY-2: a preset brings the pens of its couches
}

export interface Variant {
  label: string
  look: Look
  note?: string // what adopting it changes besides its name, said in the toast
  preset?: string // the preset it applies
}

// placement belongs to the sheet, not to a preset: a preset never moves the drawing
const PLACEMENT: (keyof CleanupParams)[] = ['fit', 'margin', 'align', 'rotation', 'scale', 'offset_x', 'offset_y']

/** The cleanup a preset leads to. The placement always stays. A tuned cleanup (any value off
 * the defaults) stays too, so a preset never drops work silently; an untouched one takes the
 * preset's, tuned for its techniques. `kept` says which, for the toast. */
export function presetCleanup(current: CleanupParams, preset: CleanupParams): { cleanup: CleanupParams; kept: boolean } {
  const keys = Object.keys(DEFAULT_CLEANUP) as (keyof CleanupParams)[]
  const tuned = keys.some((k) => !PLACEMENT.includes(k) && current[k] !== DEFAULT_CLEANUP[k])
  if (tuned) return { cleanup: current, kept: true }
  const placement = Object.fromEntries(PLACEMENT.map((k) => [k, current[k]])) as Partial<CleanupParams>
  return { cleanup: { ...DEFAULT_CLEANUP, ...preset, ...placement }, kept: false }
}

/** The look a preset gives to the current one (APE-8, PRJ-2). */
export function presetVariant(look: Look, preset: Preset): Variant {
  const { cleanup, kept } = presetCleanup(look.cleanup, preset.cleanup)
  return {
    label: preset.name,
    preset: preset.name,
    note: kept ? 'nettoyage gardé' : 'nettoyage du préréglage',
    look: {
      ...look,
      cleanup,
      images: boundImages(preset.images, look.images, look.composition),
      composition: boundCouches(preset.composition, preset.images, look.composition),
      pens: { ...look.pens, ...preset.pens },
    },
  }
}

/** The same settings, whatever the order of their keys. */
function stable(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(stable).join(',')}]`
  if (v && typeof v === 'object') {
    const entries = Object.entries(v as Record<string, unknown>).filter(([, x]) => x !== undefined && x !== null)
    return `{${entries
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, x]) => `${k}:${stable(x)}`)
      .join(',')}}`
  }
  return JSON.stringify(v)
}

export function sameLook(a: Look, b: Look): boolean {
  return stable(a) === stable(b)
}
