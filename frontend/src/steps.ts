// Steps of the workflow, the same for every document: a sheet of couches, cleaned, laid out,
// exported. The sidebar shows one step at a time.
import type { Couche } from './api'
import { DRAWING } from './couches'

export type StepId = 'couches' | 'cleanup' | 'placement' | 'export'

export interface StepDef {
  id: StepId
  label: string
  short: string // shown when the top bar is narrow
}

export const STEPS: StepDef[] = [
  { id: 'couches', label: 'Couches', short: 'Couches' },
  { id: 'cleanup', label: 'Nettoyage', short: 'Nettoyage' },
  { id: 'placement', label: 'Mise en page', short: 'Page' },
  { id: 'export', label: 'Export', short: 'Export' },
]

/** The step a freshly opened document starts on: the lines of an SVG or a G-code alone are
 * there to be cleaned. */
export function firstStep(couches: Couche[] | null): StepId {
  return couches?.length === 1 && couches[0].effect.id === DRAWING && !couches[0].edits?.length ? 'cleanup' : 'couches'
}

/** APE-7: what the preview shows when a step opens; null is the cleaned drawing. */
export function viewFor(step: StepId): string | null {
  return step === 'couches' ? 'input' : null
}

/** Name of a view of the preview: the drawing, the processed image or a pipeline step. */
export function viewLabel(id: string, fallback: string): string {
  if (id === 'result') return 'Dessin'
  if (id === 'image') return 'Image traitée'
  if (id === 'input') return 'Tracés bruts'
  return fallback
}
