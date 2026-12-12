// Steps of the workflow (spec, "Flux de travail"): the sidebar shows one step at a time.
// The generative workshop is a mode of its own, with its own first steps; cleanup,
// placement and export are shared.
import type { ImportResult } from './api'

export type Mode = 'file' | 'workshop'
export type StepId = 'entry' | 'image' | 'traces' | 'sketches' | 'sketch' | 'cleanup' | 'placement' | 'export'

export interface StepDef {
  id: StepId
  label: string
  enabled: boolean
}

export function stepsFor(mode: Mode, doc: ImportResult | null, sketchImage: boolean): StepDef[] {
  const isImage = doc?.kind === 'image'
  const isSketch = doc?.kind === 'sketch'
  const shared: StepDef[] = [
    { id: 'cleanup', label: 'Nettoyage', enabled: doc !== null },
    { id: 'placement', label: 'Placement', enabled: doc !== null },
    { id: 'export', label: 'Export', enabled: doc !== null },
  ]
  if (mode === 'workshop') {
    return [
      { id: 'sketches', label: 'Sketches', enabled: true },
      { id: 'sketch', label: 'Sketch', enabled: isSketch },
      { id: 'image', label: 'Image', enabled: isSketch && sketchImage },
      ...shared.map((s) => ({ ...s, enabled: s.enabled && isSketch })),
    ]
  }
  // SVG and G-code enter directly at the cleanup (spec: steps 2 to 4 do not apply to them)
  return [
    { id: 'entry', label: 'Entrée', enabled: true },
    { id: 'image', label: 'Image', enabled: isImage },
    { id: 'traces', label: 'Tracés', enabled: isImage },
    ...shared.map((s) => ({ ...s, enabled: s.enabled && !isSketch })),
  ]
}

/** The step a freshly opened document starts on. */
export function firstStep(doc: ImportResult): StepId {
  if (doc.kind === 'sketch') return 'sketch'
  if (doc.kind === 'image') return 'traces'
  return 'cleanup'
}

/** APE-7: what the preview shows for a step; null is the cleaned result. */
export function viewFor(step: StepId): string | null {
  if (step === 'image') return 'image'
  if (step === 'traces' || step === 'sketch') return 'input'
  return null
}
