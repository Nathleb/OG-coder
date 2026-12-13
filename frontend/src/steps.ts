// Steps of the workflow: the kind of the open document decides them, and the sidebar shows
// one step at a time. Cleanup, layout and export are shared by every kind.
import type { ImportResult } from './api'

export type StepId = 'image' | 'traces' | 'sketch' | 'cleanup' | 'placement' | 'export'

export interface StepDef {
  id: StepId
  label: string
  short: string // shown when the top bar is narrow
}

const SHARED: StepDef[] = [
  { id: 'cleanup', label: 'Nettoyage', short: 'Nettoyage' },
  { id: 'placement', label: 'Mise en page', short: 'Page' },
  { id: 'export', label: 'Export', short: 'Export' },
]

export function stepsFor(doc: ImportResult): StepDef[] {
  if (doc.kind === 'image') {
    return [
      { id: 'image', label: 'Image', short: 'Image' },
      { id: 'traces', label: 'Tracés', short: 'Tracés' },
      ...SHARED,
    ]
  }
  if (doc.kind === 'sketch') return [{ id: 'sketch', label: 'Sketch', short: 'Sketch' }, ...SHARED]
  return SHARED // SVG and G-code are already lines
}

/** The step a freshly opened document starts on. */
export function firstStep(doc: ImportResult): StepId {
  if (doc.kind === 'sketch') return 'sketch'
  if (doc.kind === 'image') return 'traces'
  return 'cleanup'
}

/** APE-7: what the preview shows when a step opens; null is the cleaned drawing. */
export function viewFor(step: StepId): string | null {
  if (step === 'image') return 'image'
  if (step === 'traces' || step === 'sketch') return 'input'
  return null
}

/** Name of a view of the preview: the drawing, the processed image or a pipeline step. */
export function viewLabel(id: string, fallback: string): string {
  if (id === 'result') return 'Dessin'
  if (id === 'image') return 'Image traitée'
  if (id === 'input') return 'Tracés bruts'
  return fallback
}
