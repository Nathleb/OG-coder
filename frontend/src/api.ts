// Types and calls of the backend API (ARC-1). Lengths are in mm, page space (Y down).

/** PLA-1: where the fit puts the drawing inside the margins. */
export type Align = 'tl' | 't' | 'tr' | 'l' | 'c' | 'r' | 'bl' | 'b' | 'br'

export interface CleanupParams {
  fit: boolean
  margin: number
  align: Align
  rotation: number // degrees, anticlockwise on the sheet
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
  align: 'c',
  rotation: 0,
  scale: 100,
  offset_x: 0,
  offset_y: 0,
  group_tolerance: 0,
  smooth: 0,
  simplify: 0.05, // NET-3: invisible next to a pen tip, it lightens the preview and the G-code
  overlap_tolerance: 0,
  min_length: 0,
  merge_tolerance: 0.05,
  sort: true,
  reloop: true,
}

export interface ImageParams {
  crop_left: number // %
  crop_top: number
  crop_right: number
  crop_bottom: number
  rotate: number // quarter turns clockwise
  mirror_x: boolean
  mirror_y: boolean
  resolution: number
  blur: number
  brightness: number
  contrast: number
  gamma: number
  invert: boolean
  clahe: number // local contrast, 0 is off
}

export const DEFAULT_IMAGE: ImageParams = {
  crop_left: 0,
  crop_top: 0,
  crop_right: 0,
  crop_bottom: 0,
  rotate: 0,
  mirror_x: false,
  mirror_y: false,
  resolution: 1500,
  blur: 0,
  brightness: 0,
  contrast: 0,
  gamma: 1,
  invert: false,
  clahe: 0,
}

export type ParamValue = number | boolean | string

/** A generator parameter, as the generator declares it (GEN-1). */
export interface ParamSpec {
  name: string
  label: string
  type: 'float' | 'int' | 'bool' | 'text'
  default: ParamValue
  min: number | null
  max: number | null
  step: number | null
  unit: string
  help: string
  choices?: string[] | null // named values of an int parameter, from min
  when?: Record<string, number[]> | null // shown only when these other settings have one of these values
  group?: string // the heading it is under
  editor?: string // a text edited by a tool of the interface ('motif')
}

export interface GeneratorSpec {
  id: string
  name: string
  description: string
  params: ParamSpec[]
}

export interface GeneratorChoice {
  id: string
  params: Record<string, ParamValue>
  locks?: string[] // the settings chance keeps
}

/** STY-2: the pen of an output layer as the preview draws it; unset, a colour of the palette
 * and the line width of the view. The computation does not use it. */
/** STY-1: a pen of the box, the user's real pens, shared by every project. */
export interface BoxPen {
  id: string
  name: string
  color: string // #rrggbb
  width: number // tip width, mm
}

/** STY-2: the pen of an output layer in a project: a copy of a pen of the box, or an ink of
 * its own (older projects, colours not matched to a pen). */
export interface Pen {
  box?: string | null // the id of a pen of the box
  name?: string | null
  color?: string | null // #rrggbb
  width?: number | null // tip width, mm
  hidden?: boolean // APE-3: left out of the preview, not of the export
}

/** CMP-6: what a Gris tracé couche draws: its grey in a zone, by one or more techniques. */
/** GEN-4, GEN-12: a part of an image, a band of grey and a colour. */
export interface Zone {
  darker_than: number // GEN-4, %
  lighter_than: number // %
  color?: string | null // GEN-12: keeps the pixels of this colour, #rrggbb
  tolerance?: number | null // CIELAB ΔE around it; null: the pixels nearest it of all couches
}

export const WHOLE_ZONE: Zone = { darker_than: 100, lighter_than: 0, color: null, tolerance: null }

export interface Trace extends Zone {
  generators: GeneratorChoice[]
}

/** What a zone keeps of its image, to see it before drawing in it. */
export interface ZoneView {
  histogram: number[] // share of the pixels in each grey, black first
  share: number // of the pixels in the zone
  mask: string // data URL: the zone clear, the rest dimmed
}

/** How a couche sees the grey of its image. */
export interface Shade {
  asset: string
  image: ImageParams
  contrast: number
  invert: boolean
}

/** An image on the sheet and its treatment; the couches that name it share them. */
export interface SheetImage {
  asset: string // its file; '' is the image of the document a preset is applied to
  name: string
  params: ImageParams
}

/** Everything the backend needs to recompute a document. */
/** PAP-1: the paper on the machine, mm. */
export interface Paper {
  width: number
  height: number
}

export interface Settings {
  profile_id: string
  paper?: Paper | null // null: the whole work area of the machine
  cleanup: CleanupParams
  images: Record<string, SheetImage> // by the key the couches name them with
  sketch: Record<string, ParamValue> // GNR-3: sketch parameters and the seed
  // CMP-1: the couches of the sheet; null draws the sketch alone
  composition?: Couche[] | null
  pens?: Record<string, Pen> // STY-2, APE-3: the pen of each output layer, by layer id
}

/** CMP-1: an effect or a modifier and its settings. */
export interface Step {
  // 'self', 'sketch:<file>.py', 'drawing' (the lines of a file, or made by hand) or a
  // built-in effect; a modifier id
  id: string
  params: Record<string, ParamValue>
  locks?: string[] // the settings chance keeps
}

/** CMP-10: a gesture that retouched a couche, in the couche's own space. */
export type RetouchTool = 'erase' | 'strokes' | 'lasso' | 'draw'
export interface Edit {
  tool: RetouchTool
  size: number // width of the brush, mm
  points: number[] // flat [x0, y0, x1, y1, ...]
}

export type CoucheMode = 'draw' | 'cover' | 'clip' | 'cut'

/** CMP-1: a couche of the composition, the first of the list on top. */
export interface Couche {
  uid: string
  name?: string // the name of its output layer, when set
  effect: Step
  mode: CoucheMode
  gap: number // mm, silhouette widened by this
  pen: number // 0: the layers of the effect
  seed: number
  visible: boolean
  locked?: boolean // CMP-5: a new draw at random keeps it
  modifiers: Step[]
  trace?: Trace | null // CMP-6: a Gris tracé couche's zone and techniques
  image?: string | null // the image it reads, a key of the document's images
  zone?: Zone | null // CMP-11: its lines kept to this part of its image
  asset?: string | null // the file of a drawing couche; null: made by hand
  edits?: Edit[] // CMP-10
  scale?: number // CMP-8: its size, %
  rotation?: number // degrees, anticlockwise
  dx?: number // its position after its modifiers, mm rightwards
  dy?: number // mm upwards
}

/** CMP-2, CMP-3: a built-in effect, a sketch of the folder, or a modifier. */
export interface EffectSpec {
  id: string
  name: string
  category: string
  description: string
  params: ParamSpec[]
  inks?: boolean // draws with several inks, a layer each
}

export interface CompositionExample {
  name: string
  description: string
  couches: Couche[]
}

export interface EffectCatalogue {
  effects: EffectSpec[]
  modifiers: EffectSpec[]
}

export interface MachineProfile {
  id: string
  name: string
  width: number
  height: number
  pen_down: string
  pen_up: string
  servo_max: number // highest S of M3 ($30)
  servo_dwell: number
  feed: number
  travel_speed: number
}

/** CMP-7: the couches a document opens with, or those of a file added to it. */
export interface Start {
  images: Record<string, SheetImage>
  composition: Couche[]
}

export interface ImportResult {
  doc_id: string
  name: string
  kind: 'sheet' | 'sketch' // a sketch: a sheet with a Python file of its own
  start: Start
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
  segments: number // G1 moves
  gcode_lines: number
}

export interface Stats {
  layers: LayerStats[]
  total: LayerStats
  lengths: number[]
}

export interface LayerGeometry {
  id: number
  name: string
  color?: string | null // GEN-12
  servo?: number | null // S of the pen down; null: the profile's
  feed?: number | null // drawing speed, mm/min; null: the profile's
  lines: number[][] // flat [x0, y0, x1, y1, ...]
}

/** PLA-1: the placement as the free size gives it, and the drawing frame's size on paper. */
export interface Placement {
  scale: number // %
  offset_x: number // mm
  offset_y: number // mm, upwards
  width: number // mm
  height: number
}

/** The image of a couche: processed, imported with the same framing, and its rect in mm,
 * page space, before it turns by `angle` (radians, page space) about the rect centre. */
export interface ImageView {
  couche: string
  image: string
  url: string
  original_url: string
  rect: [number, number, number, number]
  angle: number
}

export interface ProcessResult {
  sheet: [number, number]
  placement: Placement | null
  images: ImageView[] // the lowest first
  bounds: [number, number, number, number] | null // x min, y min, x max, y max, machine mm
  before: Stats
  after: Stats
  layers: LayerGeometry[]
  removed: LayerGeometry[]
  joined: LayerGeometry[] // lines the shown step made by joining others
  steps: StepSummary[]
  step: string // the step shown
  draft?: boolean // computed on a smaller image: a quick preview, the full one follows
  couches?: CoucheGhost[] // CMP-8: each couche's lines, light, for dragging it
  scale: [number, number] // the placement's complex scale: a shift d on the sheet is d / k before it
  shift: [number, number] // where it puts the origin, mm
  warnings?: string[] // OPT-5: the optimisation steps abandoned past their time budget
}

/** CMP-8: a couche's own lines placed on the sheet, simplified, before the couches above
 * cover or mask them. */
export interface CoucheGhost {
  uid: string
  layers: LayerGeometry[]
  // a point p of the couche's own space is at p * scale + shift on the sheet (complex)
  scale: [number, number]
  shift: [number, number]
}

/** APE-8: a small preview of the document under other settings. */
export interface VariantResult {
  sheet: [number, number]
  layers: LayerGeometry[]
  total: LayerStats
}

export interface ProjectInfo {
  slug: string
  name: string
  input: string
  updated: string // ISO date
  thumbnail: boolean
  sketch?: string | null // the sketch of the sketches folder the project follows
}

export interface OpenedProject {
  document: ImportResult
  settings: Settings
  name: string
}

/** PRJ-2: named settings: couches, the treatment of their images and their pens. */
export interface Preset {
  name: string
  cleanup: CleanupParams
  images: Record<string, SheetImage>
  composition: Couche[]
  pens?: Record<string, Pen>
}

export interface Progress {
  stage: string
  fraction: number | null
  elapsed: number // s
}

export interface StepSummary {
  id: string
  label: string
  traces: number
  small: number
  draw_length: number
  removed: number
  joined: number
  skipped?: boolean // OPT-5: abandoned past its time budget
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

/** What the validator would say of the G-code export (EXP-5), asked before exporting. */
export interface ExportCheck {
  issues: GcodeIssue[]
  total: number
  empty?: boolean // nothing to draw: the export is refused
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json()
    return typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
  } catch {
    return `${res.status} ${res.statusText}`
  }
}

/** An error answered by the server, with its HTTP status. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** The server no longer knows the open document: it keeps them in memory, so a restart of
 * the server loses them while a page is still open. */
export const isLostDocument = (e: unknown) =>
  e instanceof ApiError && e.status === 404 && e.message.startsWith('Document inconnu')

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init)
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res))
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

function upload<T>(path: string, file: File, profileId: string, paper: Paper | null): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  const size = paper ? `&width=${paper.width}&height=${paper.height}` : ''
  return call<T>(`${path}?profile_id=${encodeURIComponent(profileId)}${size}`, { method: 'POST', body: form })
}

/** A seed for a random draw. */
export const randomSeed = () => Math.floor(Math.random() * 1_000_000)

export const api = {
  profiles: () => call<MachineProfile[]>('/api/profiles'),
  generators: () => call<GeneratorSpec[]>('/api/generators'),
  effects: () => call<EffectCatalogue>('/api/effects'),
  /** CMP-5: a composition drawn at random from the effects and modifiers. */
  randomComposition: (seed: number) => call<CompositionExample>(`/api/compositions/random?seed=${seed}`),
  /** CMP-5: the couches drawn again, the locked ones kept; or only their settings. */
  rerollComposition: (seed: number, couches: Couche[], settingsOnly: boolean) =>
    post<Couche[]>('/api/compositions/reroll', { seed, couches, settings_only: settingsOnly }),
  projects: () => call<ProjectInfo[]>('/api/projects'),
  /** Creates a project (name, made unique by the server) or saves an existing one (slug). */
  saveProject: (
    docId: string,
    target: { name: string } | { slug: string },
    settings: Settings,
    thumbnail: string | null,
  ) => post<ProjectInfo>('/api/projects', { doc_id: docId, ...target, settings, thumbnail }),
  renameProject: (slug: string, name: string) =>
    post<ProjectInfo>(`/api/projects/${encodeURIComponent(slug)}/rename`, { name }),
  deleteProject: (slug: string) =>
    call<ProjectInfo[]>(`/api/projects/${encodeURIComponent(slug)}`, { method: 'DELETE' }),
  openProject: (slug: string) =>
    call<OpenedProject>(`/api/projects/${encodeURIComponent(slug)}/open`, { method: 'POST' }),
  thumbnailUrl: (p: ProjectInfo) => `/api/projects/${encodeURIComponent(p.slug)}/apercu.png?v=${encodeURIComponent(p.updated)}`,
  presets: () => call<Preset[]>('/api/presets'),
  savePreset: (preset: Preset) =>
    call<Preset[]>('/api/presets', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(preset),
    }),
  deletePreset: (name: string) =>
    call<Preset[]>(`/api/presets/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  progress: (docId: string) => call<Progress | null>(`/api/progress/${docId}`),
  cancel: (docId: string) => call<boolean>(`/api/cancel/${docId}`, { method: 'POST' }),
  pens: () => call<BoxPen[]>('/api/pens'),
  savePens: (pens: BoxPen[]) =>
    call<BoxPen[]>('/api/pens', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(pens),
    }),
  saveProfile: (p: MachineProfile) =>
    call<MachineProfile[]>('/api/profiles', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(p),
    }),
  deleteProfile: (id: string) =>
    call<MachineProfile[]>(`/api/profiles/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** A new sheet with the couche of this file. */
  importFile: (file: File, profileId: string, paper: Paper | null) => upload<ImportResult>('/api/import', file, profileId, paper),
  /** The couche of a file, to add to the open sheet. */
  addFile: (file: File, profileId: string, paper: Paper | null) => upload<Start>('/api/assets', file, profileId, paper),
  newSheet: (name: string, composition: Couche[]) => post<ImportResult>('/api/sheets', { name, composition }),
  /** CMP-9: these couches as one couche of plain lines, where they are drawn. */
  merge: (docId: string, settings: Settings, uids: string[], name: string) =>
    post<Couche>('/api/merge', { doc_id: docId, ...settings, uids, name }),
  /** `job`: a second computation of the document at once (the snapshot), not cancelling the first. */
  // removed: the lines the cleanup removed and joined, which only their overlay shows
  process: (
    docId: string,
    settings: Settings,
    step: string | null,
    signal?: AbortSignal,
    job = '',
    draft = false,
    removed = true,
  ) =>
    post<ProcessResult>(
      '/api/process',
      { doc_id: docId, ...settings, step, job, draft, show_removed: removed },
      signal,
    ),
  exportCheck: (docId: string, settings: Settings, split: boolean, signal?: AbortSignal) =>
    post<ExportCheck>('/api/export/check', { doc_id: docId, ...settings, split_layers: split }, signal),
  /** ENT-5: the imported image turned and mirrored, not cropped, to crop it on. */
  sourceUrl: (asset: string, image: ImageParams, size = 1600) =>
    `/api/source/${asset}.jpg?rotate=${image.rotate}&mirror_x=${image.mirror_x}&mirror_y=${image.mirror_y}&size=${size}`,
  zone: (shade: Shade, zone: Zone, colors: string[], signal?: AbortSignal) =>
    post<ZoneView>('/api/zone', { ...shade, zone, colors }, signal),
  pick: (shade: Shade, x: number, y: number) =>
    post<{ grey: number; color: string }>('/api/zone/pick', { ...shade, x, y }),
  palette: (asset: string, image: ImageParams, count: number) =>
    post<string[]>('/api/palette', { asset, image, count }),
  variant: (docId: string, settings: Settings, grid: string, signal?: AbortSignal) =>
    post<VariantResult>(`/api/variant?grid=${encodeURIComponent(grid)}`, { doc_id: docId, ...settings }, signal),
  cancelVariant: (docId: string, grid: string) =>
    call<boolean>(`/api/variant/${docId}/cancel?grid=${encodeURIComponent(grid)}`, { method: 'POST' }),
  liftTarget: (docId: string, settings: Settings, target: number) =>
    post<LiftTargetResult>('/api/lift-target', { doc_id: docId, ...settings, target }),
}

/** PRJ-4: an export kept in the notebook with its settings, a note and a photo. */
export interface NotebookEntry {
  id: string
  date: string // ISO, UTC
  document: string
  format: 'gcode' | 'svg'
  profile: string
  settings: Settings
  traces: number
  draw_length: number // mm
  duration: number // s
  note: string
  photo: string | null
  thumbnail: boolean
}

/** What a new sketch starts from: a blank file or a shader. */
export type SketchKind = 'blank' | 'shader'

/** GNR-2: a sketch file of the Sketches folder. */
export interface SketchFile {
  name: string
  updated: number
  title: string // its TITLE, else made from the file name
}

/** GNR-2, GNR-3: an open sketch; the version changes when its file is saved. */
export interface SketchInfo {
  path: string | null
  version: string
  params: ParamSpec[]
  error: string | null
}

export const sketches = {
  list: () => call<SketchFile[]>('/api/sketches'),
  create: (name: string, kind: SketchKind = 'blank') =>
    post<ImportResult>('/api/sketches', { name, shader: kind === 'shader' }),
  code: (docId: string) => call<{ code: string; version: string }>(`/api/sketch/${docId}/code`),
  saveCode: (docId: string, code: string) =>
    call<SketchInfo>(`/api/sketch/${docId}/code`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    }),
  open: (name: string) => call<ImportResult>(`/api/sketches/${encodeURIComponent(name)}/open`, { method: 'POST' }),
  /** The sketch drawn at its default settings; 404 when it fails or draws nothing. */
  thumbnailUrl: (name: string, updated?: number) =>
    `/api/sketches/${encodeURIComponent(name)}/thumbnail${updated === undefined ? '' : `?v=${updated}`}`,
  info: (docId: string) => call<SketchInfo>(`/api/sketch/${docId}`),
}

export const notebook = {
  list: () => call<NotebookEntry[]>('/api/notebook'),
  setNote: (id: string, note: string) =>
    call<NotebookEntry>(`/api/notebook/${encodeURIComponent(id)}/note`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    }),
  setPhoto: (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return call<NotebookEntry>(`/api/notebook/${encodeURIComponent(id)}/photo`, { method: 'POST', body: form })
  },
  remove: (id: string) => call<NotebookEntry[]>(`/api/notebook/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  fileUrl: (e: NotebookEntry, kind: 'photo' | 'thumbnail') =>
    `/api/notebook/${encodeURIComponent(e.id)}/${kind}?v=${encodeURIComponent(e.photo ?? e.date)}`,
}

export type ExportOutcome = { ok: true; name: string } | { ok: false; refused?: ExportRefused; error?: string }

/** Downloads the export, or returns why the validator refused it (EXP-5). */
export function exportFile(kind: 'gcode' | 'svg', body: Record<string, unknown>): Promise<ExportOutcome> {
  return download(`/api/export/${kind}`, body, `export.${kind}`)
}

/** The pressure test file of the machine profile: does the pressure change within a stroke? */
export function pressureTest(body: {
  profile_id: string
  s_min: number
  s_max: number
  feed: number
}): Promise<ExportOutcome> {
  return download('/api/calibration/pressure', body, 'essai_pression.gcode')
}

/** The file name of a download: its UTF-8 form (filename*, RFC 6266) first, « cœur » kept. */
function downloadName(disposition: string): string | null {
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
  if (utf8) {
    try {
      return decodeURIComponent(utf8)
    } catch {
      // a malformed escape: the ASCII name below
    }
  }
  return /filename="([^"]+)"/.exec(disposition)?.[1] ?? null
}

async function download(path: string, body: unknown, fallback: string): Promise<ExportOutcome> {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (res.status === 422) {
    const data = await res.json()
    if (data.issues) return { ok: false, refused: data as ExportRefused }
    return { ok: false, error: typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail ?? data) }
  }
  if (!res.ok) return { ok: false, error: await errorMessage(res) }
  const name = downloadName(res.headers.get('Content-Disposition') ?? '') ?? fallback
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
  return { ok: true, name }
}
