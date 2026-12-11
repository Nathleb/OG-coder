// Types and calls of the backend API (ARC-1). Lengths are in mm, page space (Y down).

export interface CleanupParams {
  fit: boolean
  margin: number
  scale: number
  offset_x: number
  offset_y: number
  group_tolerance: number
  smooth: number
  simplify: number
  overlap_tolerance: number
  min_length: number
  merge_tolerance: number
  sort: boolean
  reloop: boolean
}

export const DEFAULT_CLEANUP: CleanupParams = {
  fit: false,
  margin: 10,
  scale: 100,
  offset_x: 0,
  offset_y: 0,
  group_tolerance: 0,
  smooth: 0,
  simplify: 0,
  overlap_tolerance: 0,
  min_length: 0,
  merge_tolerance: 0.05,
  sort: true,
  reloop: true,
}

export interface MachineProfile {
  id: string
  name: string
  width: number
  height: number
  pen_down: string
  pen_up: string
  servo_dwell: number
  feed: number
  travel_speed: number
}

export interface ImportResult {
  doc_id: string
  name: string
  kind: 'svg' | 'gcode'
  layers: number
  bounds: [number, number, number, number] | null
}

export interface LayerStats {
  id: number
  name: string
  traces: number
  lifts: number
  draw_length: number
  travel_length: number
  duration: number
  small: number
  out_of_sheet: number
}

export interface Stats {
  layers: LayerStats[]
  total: LayerStats
  lengths: number[]
}

export interface LayerGeometry {
  id: number
  name: string
  lines: number[][] // flat [x0, y0, x1, y1, ...]
}

export interface ProcessResult {
  sheet: [number, number]
  bounds: [number, number, number, number] | null // x min, y min, x max, y max, machine mm
  before: Stats
  after: Stats
  layers: LayerGeometry[]
  removed: LayerGeometry[]
}

export interface LiftCandidate {
  min_length: number
  group_tolerance: number
  lifts: number
  lost_length: number
  added_length: number
}

export interface LiftTargetResult {
  target: number
  best: LiftCandidate
  candidates: LiftCandidate[]
}

export interface GcodeIssue {
  line: number
  rule: string
  message: string
}

export interface ExportRefused {
  message: string
  issues: GcodeIssue[]
  total: number
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json()
    return typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
  } catch {
    return `${res.status} ${res.statusText}`
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init)
  if (!res.ok) throw new Error(await errorMessage(res))
  return (await res.json()) as T
}

function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return call<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}

export const api = {
  profiles: () => call<MachineProfile[]>('/api/profiles'),
  saveProfile: (p: MachineProfile) =>
    call<MachineProfile[]>('/api/profiles', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(p),
    }),
  deleteProfile: (id: string) =>
    call<MachineProfile[]>(`/api/profiles/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  importFile: (file: File, profileId: string) => {
    const form = new FormData()
    form.append('file', file)
    return call<ImportResult>(`/api/import?profile_id=${encodeURIComponent(profileId)}`, {
      method: 'POST',
      body: form,
    })
  },
  process: (docId: string, profileId: string, cleanup: CleanupParams, signal?: AbortSignal) =>
    post<ProcessResult>('/api/process', { doc_id: docId, profile_id: profileId, cleanup }, signal),
  liftTarget: (docId: string, profileId: string, cleanup: CleanupParams, target: number) =>
    post<LiftTargetResult>('/api/lift-target', {
      doc_id: docId,
      profile_id: profileId,
      cleanup,
      target,
    }),
}

export type ExportOutcome = { ok: true } | { ok: false; refused?: ExportRefused; error?: string }

/** Downloads the export, or returns why the validator refused it (EXP-5). */
export async function exportFile(
  kind: 'gcode' | 'svg',
  body: Record<string, unknown>,
): Promise<ExportOutcome> {
  const res = await fetch(`/api/export/${kind}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (res.status === 422) {
    const data = await res.json()
    if (data.issues) return { ok: false, refused: data as ExportRefused }
    return { ok: false, error: JSON.stringify(data.detail ?? data) }
  }
  if (!res.ok) return { ok: false, error: await errorMessage(res) }
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `export.${kind}`
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
  return { ok: true }
}
