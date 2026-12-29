import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Group, Panel, Separator, useDefaultLayout } from 'react-resizable-panels'
import {
  api,
  DEFAULT_CLEANUP,
  exportFile,
  notebook,
  randomSeed,
  isLostDocument,
  sketches,
  type Align,
  type CleanupParams,
  type Couche,
  type EffectCatalogue,
  type Paper,
  type ParamValue,
  type SketchKind,
  type SketchFile,
  type SketchInfo,
  type NotebookEntry,
  type GeneratorSpec,
  type ImageParams,
  type SheetImage,
  type ZoneView,
  WHOLE_ZONE,
  type Start,
  type BoxPen,
  type Pen,
  type Preset,
  type ProjectInfo,
  type Progress,
  type Settings,
  type ExportCheck,
  type ExportRefused,
  type ImportResult,
  type LiftTargetResult,
  type MachineProfile,
  type ProcessResult,
} from './api'
import { Check, Chip, NumberField } from './fields'
import { withoutLocks } from './chance'
import { CouchesPanel } from './couchesPanel'
import {
  boundCouches,
  boundImages,
  defaults,
  DRAWING,
  drawsImage,
  FIELD,
  picked,
  type PickMode,
  shadeOf,
  handCouche,
  keptByChance,
  newPen,
  newTrace,
  placeKey,
  placeOf,
  SELF,
  SELF_COUCHE,
  usedImages,
  uid,
  withMerged,
  withSeparated, sharesPens, withLayer } from './couches'
import { NotebookPanel } from './notebook'
import type { ZoneTools } from './zone'
import { DEFAULT_BRUSH, retouched, type Brush } from './retouch'
import { RetouchBar } from './retouchBar'
import { sketchTitle } from './text'
import { SHORT_OVERLAY } from './geometry'
import { Tooltips } from './tips'
import { PaperField } from './paper'
import { LayerPens } from './pens'
import { freeLayers, layerOfPen, MAX_LAYER, nearestPen, penCopy, shuffled, synced, withPens } from './penBox'
import { Preview, type PreviewHandle, type PreviewOptions, type View } from './Preview'
import { CleanupSettings, LiftTarget, MachineSettings } from './panels'
import { CompareHeader } from './compare'
import { CropEditor } from './crop'
import { ExportPanel } from './exportPanel'
import { LayoutSettings } from './layout'
import { Toast, type ToastAction, type ToastMessage } from './toast'
import { CALIBRATION_SKETCH, Home } from './home'
import { DetailsDrawer, StatusBar } from './statusBar'
import { firstStep, STEPS, viewFor, viewLabel, type StepId } from './steps'
import { TopBar, type SaveState } from './topbar'
import { presetVariant, type Look, type Variant } from './looks'
import { VariantsGrid, VariantsPanel } from './variants'
import { captureThumbnail } from './thumbnail'
import { useHistory } from './useHistory'
import { Shortcuts } from './shortcuts'
import { useShortcuts } from './useShortcuts'
import { useFullscreen } from './useFullscreen'
import { useTheme } from './useTheme'
import { ProgressBar } from './progressBar'
import { Icon, Popover } from './ui'

// CodeMirror is large: the editor loads the first time it opens
const CodeEditor = lazy(() => import('./codeEditor').then((m) => ({ default: m.CodeEditor })))

const ACCEPT = '.svg,.gcode,.nc,.ngc,.gc,.tap,.txt,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff'
const LAST_PROJECT = 'og-last-project' // the project reopened on reload
const SAVE_PAUSE_MS = 1000 // settings save after this pause
const SLOW_MS = 2500 // a full computation this long gets a quick preview first (ARC-7)

const CHANCE_LAYERS = [1, 2, 3, 4, 5, 6, 7, 8] // CMP-5: more than a composition drawn at random has
const NEW_SHEET: Partial<CleanupParams> = { fit: false, scale: 100, rotation: 0, offset_x: 0, offset_y: 0 }

const stemOf = (name: string) => name.replace(/\.[^.]+$/, '')
const NEW_SKETCH: Record<SketchKind, string> = { blank: 'sketch', shader: 'shader' }

export default function App() {
  const [profiles, setProfiles] = useState<MachineProfile[]>([])
  const [profileId, setProfileId] = useState<string>('')
  const [editProfile, setEditProfile] = useState<MachineProfile | null>(null)
  const [doc, setDoc] = useState<ImportResult | null>(null)
  const [cleanup, setCleanup] = useState<CleanupParams>(DEFAULT_CLEANUP)
  const [images, setImages] = useState<Record<string, SheetImage>>({}) // CMP-7: by key
  const [generators, setGenerators] = useState<GeneratorSpec[]>([])
  const [result, setResult] = useState<ProcessResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [progress, setProgress] = useState<Progress | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const [smallAlert, setSmallAlert] = useState(100)
  const [preview, setPreview] = useState<PreviewOptions>({
    visible: {},
    penWidth: 0.3,
    showTravel: false,
    showSmall: false, // the short traces overlay hides the drawing: off until asked
    showRemoved: false, // the changes overlay tints the drawing: off until asked
    imageOpacity: 0.35,
    imageOnly: false,
    originalImage: false,
  })
  const [viewStep, setViewStep] = useState<string | null>(null) // null: the cleaned drawing
  const [projects, setProjects] = useState<ProjectInfo[]>([])
  const [project, setProject] = useState<{ slug: string; name: string } | null>(null)
  const [save, setSave] = useState<SaveState>({ kind: 'idle' })
  const [restoring, setRestoring] = useState(() => localStorage.getItem(LAST_PROJECT) !== null)
  const [presets, setPresets] = useState<Preset[]>([])
  const [entries, setEntries] = useState<NotebookEntry[]>([])
  const [sketchFiles, setSketchFiles] = useState<SketchFile[]>([])
  const [sketchInfo, setSketchInfo] = useState<SketchInfo | null>(null)
  // the title of a sketch file: its TITLE, with accents, else made from the file name
  const titles = useRef(new Map<string, string>())
  useEffect(() => {
    titles.current = new Map(sketchFiles.map((f) => [f.name, f.title]))
  }, [sketchFiles])
  const titleOf = (file: string) => sketchFiles.find((f) => f.name === file)?.title ?? sketchTitle(file)
  // a sketch that fails to load keeps the settings of its last good version on screen, so
  // the sidebar does not jump while the code is being typed
  const takeSketchInfo = useCallback(
    (info: SketchInfo) =>
      setSketchInfo((old) => {
        if (old && old.version === info.version && old.error === info.error) return old
        return info.error && !info.params.length && old ? { ...info, params: old.params } : info
      }),
    [],
  )
  const [sketch, setSketch] = useState<Record<string, ParamValue>>({ seed: 1 }) // GNR-3
  const [composition, setComposition] = useState<Couche[] | null>(null) // CMP-1
  // STY-2, APE-3: the pen and the visibility of each output layer, by id
  const [sheetPaper, setSheetPaper] = useState<Paper | null>(null) // PAP-1; null: the whole machine
  const [ownPens, setPens] = useState<Record<string, Pen>>({}) // as chosen: see `pens`
  // the selected couche of the outline, kept across recomputes and steps
  const [selectedCouche, setSelectedCouche] = useState<string | null>(null)
  const [box, setBox] = useState<BoxPen[]>([]) // STY-1: the user's pens
  const [chosenPreset, setChosenPreset] = useState('')
  const [catalogue, setCatalogue] = useState<EffectCatalogue | null>(null) // CMP-2, CMP-3
  // APE-5: settings kept to compare with the current ones, and their results by view
  const [instant, setInstant] = useState<{
    docId: string
    at: number // when it was taken
    look: Look
    results: Record<string, ProcessResult> // by profile and view
  } | null>(null)
  const [compare, setCompare] = useState(true)
  const [compareView, setCompareView] = useState<View | null>(null) // zoom and pan of both sides
  const [cropping, setCropping] = useState<string | null>(null) // ENT-5: the image being cropped, by key
  const [brush, setBrush] = useState<Brush>(DEFAULT_BRUSH) // CMP-10
  const [retouching, setRetouching] = useState(false) // the brush is in hand
  const [step, setStep] = useState<StepId>('cleanup')
  const [machineOpen, setMachineOpen] = useState(false)
  const [variants, setVariants] = useState<Variant[] | null>(null) // APE-8
  // help under every setting, or folded behind its info button; kept between sessions
  const [showHelp, setShowHelp] = useState(() => localStorage.getItem('og-help') === '1')
  const [toast, setToast] = useState<ToastMessage | null>(null)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [fullscreen, setFullscreen] = useFullscreen()
  const { paper, theme, choose: choosePaper } = useTheme()
  const [moveMode, setMoveMode] = useState(false)
  const [moveCouche, setMoveCouche] = useState(false) // CMP-8: dragging moves the selected couche
  const [simulate, setSimulate] = useState(false)
  const [settled, setSettled] = useState(0) // when the settings of the result were sent
  // GEN-4, GEN-12: the pipette in hand, the zone over the image, and the zone of each couche
  const [zonePick, setZonePick] = useState<{ couche: string; mode: PickMode } | null>(null)
  const [zoneShown, setZoneShown] = useState(false)
  const [zoneMasks, setZoneMasks] = useState<Record<string, string>>({})
  const onZoneView = useCallback(
    (uid: string, view: ZoneView | null) =>
      setZoneMasks((all) => {
        const next = { ...all }
        if (view) next[uid] = view.mask
        else delete next[uid]
        return next
      }),
    [],
  )
  const previewHandle = useRef<PreviewHandle>(null)
  // the details drawer under the preview, open or not, kept between sessions
  const [detailsOpen, setDetailsOpenState] = useState(() => localStorage.getItem('og-details') === '1')
  const setDetailsOpen = (open: boolean) => {
    localStorage.setItem('og-details', open ? '1' : '0')
    setDetailsOpenState(open)
  }
  // the code editor of the workshop, open or not, kept between sessions
  const [codeOpen, setCodeOpenState] = useState(() => localStorage.getItem('og-code') === '1')
  const setCodeOpen = (open: boolean) => {
    localStorage.setItem('og-code', open ? '1' : '0')
    setCodeOpenState(open)
  }
  // sizes of the zones, kept between sessions
  const mainLayout = useDefaultLayout({ id: 'og-main', storage: localStorage })
  const compareLayout = useDefaultLayout({ id: 'og-compare', storage: localStorage })
  const codeLayout = useDefaultLayout({ id: 'og-code', storage: localStorage })

  // APE-7: each step opens on its own output in the preview; the Vue menu changes it
  const goTo = useCallback((id: StepId) => {
    setStep(id)
    setViewStep(viewFor(id))
    setCropping(null) // the crop editor, the brush and the pipette belong to the couches
    setRetouching(false)
    setZonePick(null)
  }, [])

  const snapshot = useMemo(
    () => ({ cleanup, images, sketch, composition, paper: sheetPaper, pens: ownPens }),
    [cleanup, images, sketch, composition, sheetPaper, ownPens],
  )
  const restore = useCallback((snap: Omit<typeof snapshot, 'pens' | 'paper'> & Pick<Look, 'pens' | 'paper'>) => {
    setCleanup(snap.cleanup)
    setImages(snap.images)
    setSketch(snap.sketch)
    setComposition(snap.composition)
    if (snap.paper !== undefined) setSheetPaper(snap.paper)
    if (snap.pens) setPens(snap.pens)
  }, [])
  const history = useHistory(snapshot, restore)
  const resetHistory = history.reset
  const [target, setTarget] = useState(500)
  const [lift, setLift] = useState<LiftTargetResult | null>(null)
  const [liftBusy, setLiftBusy] = useState(false)
  const [split, setSplit] = useState(false)
  const [refused, setRefused] = useState<ExportRefused | null>(null)
  const [exporting, setExporting] = useState(false)
  const [check, setCheck] = useState<{ key: string; value: ExportCheck } | null>(null)
  const carnetRef = useRef<HTMLElement>(null)
  const abort = useRef<AbortController | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => localStorage.setItem('og-help', showHelp ? '1' : '0'), [showHelp])
  const notify = useCallback(
    (text: string, actions?: ToastAction[]) => setToast({ id: Date.now(), text, actions }),
    [],
  )
  const closeToast = useCallback(() => setToast(null), [])
  const closeCrop = useCallback(() => setCropping(null), [])

  // PLA-1: leaving the fit mode keeps the drawing where it is, as a free size and offsets
  const placementNow = useRef<ProcessResult['placement']>(null)
  useEffect(() => {
    placementNow.current = result?.placement ?? null
  }, [result])
  const round2 = (v: number) => Math.round(v * 100) / 100 || 0 // never -0
  const freeOf = (c: CleanupParams): CleanupParams => {
    const p = placementNow.current
    if (!c.fit || !p) return c
    return { ...c, fit: false, scale: round2(p.scale), offset_x: round2(p.offset_x), offset_y: round2(p.offset_y) }
  }
  /** Size or offsets typed: the free mode, from where the drawing is. */
  const setFree = (patch: Partial<CleanupParams>) => setCleanup((c) => ({ ...freeOf(c), ...patch }))
  const setFit = (fit: boolean) =>
    setCleanup((c) => (fit ? { ...c, fit: true, scale: 100, offset_x: 0, offset_y: 0 } : freeOf(c)))
  const shiftBy = (dx: number, dy: number) =>
    setCleanup((c) => {
      const f = freeOf(c)
      return { ...f, offset_x: round2(f.offset_x + dx), offset_y: round2(f.offset_y + dy) }
    })

  /** The couches changed; a fitted drawing leaves the fit where it is, instead of jumping to
   * the new extent of what it shows. */
  const changeCouches = (next: Couche[] | null) => {
    if (placeKey(next) !== placeKey(composition)) setCleanup(freeOf)
    setComposition(next)
  }
  // the couches as the outline shows them: a sketch alone is the one couche of its sheet
  const sheetCouches = composition ?? (doc?.kind === 'sketch' ? [SELF_COUCHE] : [])

  /** CMP-8: a couche dragged in the preview, by mm of the composition (Y up). */
  const moveCoucheBy = (id: string, dx: number, dy: number) =>
    changeCouches(
      sheetCouches.map((c) =>
        c.uid === id ? { ...c, dx: round2((c.dx ?? 0) + dx), dy: round2((c.dy ?? 0) + dy) } : c,
      ),
    )

  const set = <K extends keyof CleanupParams>(key: K) => (v: CleanupParams[K]) =>
    setCleanup((c) => ({ ...c, [key]: v }))
  const setImageParams = (key: string, f: (p: ImageParams) => ImageParams) =>
    setImages((all) => (all[key] ? { ...all, [key]: { ...all[key], params: f(all[key].params) } } : all))

  useEffect(() => {
    api
      .profiles()
      .then((p) => {
        setProfiles(p)
        setProfileId(p[0]?.id ?? '')
      })
      .catch((e: Error) => {
        setError(e.message)
        setRestoring(false)
      })
    api.projects().then(setProjects).catch(() => setProjects([]))
    api.presets().then(setPresets).catch(() => setPresets([]))
    notebook.list().then(setEntries).catch(() => setEntries([]))
    sketches.list().then(setSketchFiles).catch(() => setSketchFiles([]))
    api
      .pens()
      .then((b) => {
        setBox(b)
        setPens((ps) => synced(ps, b)) // a project restored before the box came
      })
      .catch(() => setBox([]))
    api
      .generators()
      .then(setGenerators)
      .catch((e: Error) => setError(e.message))
  }, [])

  // CMP-2: the effects a couche can draw, the sketches of the folder among them
  useEffect(() => {
    api
      .effects()
      .then(setCatalogue)
      .catch(() => setCatalogue(null))
  }, [sketchFiles])

  const profile = profiles.find((p) => p.id === profileId)
  const timing = useMemo(
    () => (profile ? { feed: profile.feed, travel: profile.travel_speed, dwell: profile.servo_dwell } : undefined),
    [profile],
  )
  const shot = instant && instant.docId === doc?.doc_id ? instant : null
  // APE-5: both sides show the same view, the snapshot computed again for it when needed
  const stepParam = viewStep === 'image' ? null : viewStep
  const shotKey = `${profileId}|${stepParam ?? 'result'}`
  const shotResult = shot?.results[shotKey] ?? null
  const comparing = Boolean(shot && compare)
  // STY-2: a layer an effect gives has a pen of the box too, never an ink the user does not
  // have. Not one with a colour of its own (a file) nor one a sketch sets the pressure of. It
  // is worked out from the drawing, not a change of the user's: undo knows nothing of it.
  const pens = useMemo(() => {
    const plain = (result?.layers ?? []).filter((la) => !la.color && la.servo == null && la.feed == null)
    return withPens(ownPens, plain.map((la) => la.id), box)
  }, [ownPens, result, box])
  const settings: Settings = useMemo(
    () => ({ profile_id: profileId, paper: sheetPaper, cleanup, images: usedImages(images, composition), sketch, composition, pens }),
    [profileId, sheetPaper, cleanup, images, sketch, composition, pens],
  )
  // what the computation reads: the pens and the preview's hidden layers change no line
  // pens and locks change nothing that is computed
  const computeKey = useMemo(() => JSON.stringify({ ...settings, pens: undefined }, withoutLocks), [settings])
  // stable while only a pen or a visibility changes, so that recomputes nothing
  const computeSettings = useMemo(() => JSON.parse(computeKey) as Settings, [computeKey])
  // STY-2, APE-3: each output layer has its pen and its visibility by id, saved with the
  // project; a couche keeps its output layer when it moves
  const layerPens = useMemo<Record<number, Pen>>(
    () => Object.fromEntries(Object.entries(pens).map(([id, pen]) => [Number(id), pen])),
    [pens],
  )
  const layerVisible = useMemo<Record<number, boolean>>(
    () => Object.fromEntries(Object.entries(pens).map(([id, pen]) => [Number(id), !pen.hidden])),
    [pens],
  )
  const setLayerVisible = (id: number, on: boolean) =>
    setPens((ps) => ({ ...ps, [id]: { ...ps[id], hidden: !on } }))
  // the same object while nothing it holds changes: the preview redraws only then
  const previewOptions = useMemo(
    () => ({ ...preview, visible: layerVisible, pens: layerPens, imageOnly: viewStep === 'image' }),
    [preview, layerVisible, layerPens, viewStep],
  )
  const sketchVersion = sketchInfo?.version
  const fileStem = project?.name ?? (doc ? stemOf(doc.name) : 'dessin') // EXP-4: PNG file name
  /** Size on the paper of one pixel of the image of a couche, to show px settings in mm. */
  const mmPerPx = (c: Couche): number | null => {
    const view = result?.images.find((im) => im.couche === c.uid)
    const params = c.image ? images[c.image]?.params : undefined
    if (!view || !params) return null
    const [x0, y0, x1, y1] = view.rect
    return Math.max(x1 - x0, y1 - y0) / params.resolution
  }

  useEffect(() => {
    document.title = project ? `${project.name} · OG-coder` : 'OG-coder'
  }, [project])

  // The server keeps the open documents in memory: restarted while this page stays open, it
  // no longer knows them. The project is opened again on the server, and the page keeps its
  // settings and its history; it only takes the new document.
  const recovering = useRef(false)
  const recover = useCallback(async () => {
    if (!project || recovering.current) return
    recovering.current = true
    try {
      const opened = await api.openProject(project.slug)
      setDoc(opened.document)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      recovering.current = false
    }
  }, [project])

  // ARC-7: a change of what traces an image is computed at full size at once. When the last
  // such computation was slow, a quick preview on smaller images comes first, and the full size
  // follows by itself.
  const traced = (composition ?? []).some((c) => c.visible && drawsImage(c))
  const lastSource = useRef('') // the images and couches of the last full result
  const showRemoved = preview.showRemoved // its lines are sent only while their overlay is on
  const sourceCost = useRef(0) // ms, of the last full result of new images or couches

  // Every change of a setting recomputes the cleanup, debounced, cancelling the previous call.
  useEffect(() => {
    if (!doc || !profileId) return
    const timer = setTimeout(() => {
      abort.current?.abort()
      const ctrl = new AbortController()
      abort.current = ctrl
      setBusy(true)
      const step = viewStep === 'image' ? null : viewStep
      const source = `${doc.doc_id}:${JSON.stringify([computeSettings.images, computeSettings.composition])}`
      const fresh = source !== lastSource.current
      const run = async (draft: boolean): Promise<void> => {
        const sent = performance.now()
        const r = await api.process(doc.doc_id, computeSettings, step, ctrl.signal, '', draft, showRemoved)
        if (abort.current !== ctrl) return
        setResult(r)
        setSettled(sent)
        setError(null)
        setRefused(null)
        if (r.draft) return run(false)
        if (fresh) sourceCost.current = performance.now() - sent
        lastSource.current = source
      }
      run(traced && fresh && sourceCost.current > SLOW_MS)
        .catch((e: Error) => {
          if (isLostDocument(e)) void recover()
          else if (e.name !== 'AbortError' && e.message !== 'Calcul annulé.') setError(e.message)
        })
        .finally(() => {
          if (abort.current === ctrl) {
            setBusy(false)
            setProgress(null)
          }
        })
    }, 200)
    return () => clearTimeout(timer)
    // sketchVersion: an edited sketch file recomputes (GNR-2); a pen change recomputes nothing
  }, [doc, profileId, computeSettings, sketchVersion, viewStep, traced, recover, showRemoved])

  // GNR-2: follow the sketch file; a new version reloads its parameters and recomputes
  useEffect(() => {
    if (doc?.kind !== 'sketch') return
    let stop = false
    const poll = () =>
      sketches
        .info(doc.doc_id)
        .then((info) => !stop && takeSketchInfo(info))
        .catch((e) => {
          if (!stop && isLostDocument(e)) void recover()
        })
    void poll()
    const timer = setInterval(poll, 1000)
    return () => {
      stop = true
      clearInterval(timer)
    }
  }, [doc, takeSketchInfo, recover])

  // Long computations show where they are (ARC-3, GEN-5).
  useEffect(() => {
    if (!busy || !doc) return
    const timer = setInterval(() => {
      api
        .progress(doc.doc_id)
        .then(setProgress)
        .catch(() => setProgress(null))
    }, 300)
    return () => clearInterval(timer)
  }, [busy, doc])

  const cancelCompute = () => {
    if (!doc) return
    abort.current?.abort()
    void api.cancel(doc.doc_id)
    setBusy(false)
    setProgress(null)
  }

  // --- automatic saving: every open document is a project ----------------------------------
  const settingsKey = useMemo(() => `${JSON.stringify(settings)}|${sketchVersion ?? ''}`, [settings, sketchVersion])
  const hasResult = result !== null
  const latest = useRef({ doc, project, settings, key: settingsKey, hasResult })
  useEffect(() => {
    latest.current = { doc, project, settings, key: settingsKey, hasResult }
  })
  const savedKey = useRef('') // settings of the last save; a save with a thumbnail ends in |r
  const creating = useRef<string | null>(null) // the document whose project is being created
  const newName = useRef<string | null>(null) // the name of the next project, else the file's

  /** Saves the open document now if its settings changed; creates its project the first time. */
  const persist = useCallback(async () => {
    const { doc, project, settings, key, hasResult } = latest.current
    if (!doc) return
    const full = key + (hasResult ? '|r' : '')
    if (project && full === savedKey.current) return
    if (!project && creating.current === doc.doc_id) return
    setSave({ kind: 'saving' })
    const thumbnail = hasResult ? captureThumbnail() : null
    try {
      if (project) {
        await api.saveProject(doc.doc_id, { slug: project.slug }, settings, thumbnail)
      } else {
        creating.current = doc.doc_id
        const name =
          newName.current ?? (doc.kind === 'sketch' ? (titles.current.get(doc.name) ?? sketchTitle(doc.name)) : stemOf(doc.name))
        const info = await api.saveProject(doc.doc_id, { name }, settings, thumbnail)
        if (latest.current.doc?.doc_id !== doc.doc_id) return // closed meanwhile
        setProject({ slug: info.slug, name: info.name })
        localStorage.setItem(LAST_PROJECT, info.slug)
      }
      savedKey.current = full
      setSave({ kind: 'saved' })
    } catch (e) {
      creating.current = null
      // a lost document is opened again, and the new one saves
      if (isLostDocument(e)) void recover()
      else setSave({ kind: 'error', message: (e as Error).message })
    }
  }, [recover])

  // a pause in the settings saves them, once the drawing they give is on screen (its thumbnail)
  useEffect(() => {
    if (!doc || busy) return
    const timer = setTimeout(() => void persist(), project ? SAVE_PAUSE_MS : 0)
    return () => clearTimeout(timer)
  }, [doc, busy, settingsKey, hasResult, project, persist])

  const forgetDocument = () => {
    setProject(null)
    setSave({ kind: 'idle' })
    savedKey.current = ''
    creating.current = null
  }

  const importFrom = useCallback(
    async (load: () => Promise<ImportResult>, name: string | null = null, chance = false) => {
      await persist()
      setError(null)
      setLift(null)
      try {
        const res = await load()
        setResult(null)
        setCleanup((c) => ({ ...c, ...NEW_SHEET }))
        setPreview((p) => ({ ...p, visible: {} }))
        const couches = res.kind === 'sheet' ? res.start.composition : null
        goTo(firstStep(couches))
        setVariants(null)
        setSimulate(false)
        setSketch({ seed: 1 })
        setImages(res.start.images)
        setComposition(couches)
        setPens(chance ? withPens({}, CHANCE_LAYERS, shuffled(box)) : withPens({}, (couches ?? []).map((c) => c.pen), box))
        setSelectedCouche(couches?.[0]?.uid ?? null)
        setChosenPreset('')
        setSketchInfo(null)
        resetHistory()
        setProject(null)
        setSave({ kind: 'idle' })
        savedKey.current = ''
        creating.current = null
        newName.current = name
        setDoc(res)
        if (res.kind === 'sketch') sketches.list().then(setSketchFiles).catch(() => undefined)
      } catch (e) {
        setError((e as Error).message)
      }
    },
    [resetHistory, goTo, persist, box],
  )

  const openProject = useCallback(
    async (slug: string, quiet = false) => {
      await persist()
      setError(null)
      setLift(null)
      try {
        const opened = await api.openProject(slug)
        const st = opened.settings
        if (st.profile_id && profiles.some((p) => p.id === st.profile_id)) setProfileId(st.profile_id)
        setSheetPaper(st.paper ?? null)
        setCleanup(st.cleanup)
        setImages(st.images)
        setSketch(st.sketch ?? { seed: 1 })
        const couches = st.composition ?? (opened.document.kind === 'sheet' ? [] : null)
        setComposition(couches)
        setPens(synced(st.pens ?? {}, box)) // the pens of the box as they are now
        setSelectedCouche(couches?.[0]?.uid ?? null)
        setChosenPreset('')
        setSketchInfo(null)
        setPreview((p) => ({ ...p, visible: {} }))
        goTo(firstStep(couches))
        setVariants(null)
        setSimulate(false)
        resetHistory()
        setResult(null)
        setProject({ slug, name: opened.name })
        setSave({ kind: 'saved' })
        savedKey.current = ''
        creating.current = null
        localStorage.setItem(LAST_PROJECT, slug)
        setDoc(opened.document)
      } catch (e) {
        if (quiet) localStorage.removeItem(LAST_PROJECT)
        else setError((e as Error).message)
      }
    },
    [profiles, resetHistory, goTo, persist, box],
  )

  // the last open project comes back on reload, once the profiles are known
  const profilesLoaded = profiles.length > 0
  const restoreStarted = useRef(false)
  useEffect(() => {
    if (!profilesLoaded || !restoring || restoreStarted.current) return
    restoreStarted.current = true
    const slug = localStorage.getItem(LAST_PROJECT)
    void Promise.resolve()
      .then(() => (slug ? openProject(slug, true) : undefined))
      .finally(() => setRestoring(false))
  }, [profilesLoaded, restoring, openProject])

  const goHome = async () => {
    await persist()
    abort.current?.abort()
    setBusy(false)
    setProgress(null)
    setDoc(null)
    setResult(null)
    setVariants(null)
    setSimulate(false)
    setMoveMode(false)
    setRetouching(false)
    setFullscreen(false)
    forgetDocument()
    localStorage.removeItem(LAST_PROJECT)
    api.projects().then(setProjects).catch(() => undefined)
    sketches.list().then(setSketchFiles).catch(() => undefined)
  }

  const renameProject = async (name: string) => {
    if (!project) return
    try {
      const info = await api.renameProject(project.slug, name)
      setProject({ slug: info.slug, name: info.name })
      localStorage.setItem(LAST_PROJECT, info.slug)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const deleteProject = async (p: ProjectInfo) => {
    if (!confirm(`Supprimer le projet « ${p.name} » et son dossier ? Le fichier d'origine n'est pas touché.`)) return
    try {
      setProjects(await api.deleteProject(p.slug))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const openFile = (file: File) => void importFrom(() => api.importFile(file, profileId, sheetPaper))
  /** A sketch of the folder reopens its project when it has one, with its seed and couches. */
  const openSketch = (name: string) => {
    const known = projects.find((p) => p.sketch === name)
    if (known) void openProject(known.slug)
    else void importFrom(() => sketches.open(name))
  }
  const createSketch = (kind: SketchKind) =>
    void importFrom(() => sketches.create(NEW_SKETCH[kind], kind))
  const createSheet = () => void importFrom(() => api.newSheet('Feuille', []), 'Feuille')
  /** CMP-5: a new sheet of a composition drawn at random. */
  const openRandom = async () => {
    try {
      const drawn = await api.randomComposition(randomSeed())
      void importFrom(() => api.newSheet(drawn.name, drawn.couches), drawn.name, true)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  // --- couches of the open sheet (CMP-7, CMP-9, CMP-10) -----------------------------------------
  const setLayers = (next: Couche[], select?: string | null) => {
    changeCouches(next)
    setPens((ps) => withPens(ps, next.map((c) => c.pen), box)) // STY-2: a new layer gets a pen
    if (select) setSelectedCouche(select)
  }
  // STY-2: the output layers drawn on; a pen of the box new to the sheet takes another one
  const usedLayers = [...sheetCouches.map((c) => c.pen), ...(result?.layers ?? []).map((la) => la.id)].filter((id) => id > 0)
  /** The pen of a new couche: the one the selected couche draws with, as the user goes on. */
  const defaultPen = () => newPen(sheetCouches, sheetCouches.find((c) => c.uid === selectedCouche))
  /** STY-1: the box edited, saved for every project, and the copies of the open one with it. */
  const changeBox = (next: BoxPen[]) => {
    setBox(next)
    setPens((ps) => synced(ps, next))
    api.savePens(next).catch((e: Error) => setError(e.message))
  }
  /** STY-2: a pen of the box for a couche ('effect': the pens its effect gives). The couches
   * with the same pen share its output layer. */
  const choosePen = (couche: string, pick: string) => {
    if (pick === 'effect') return setLayers(sheetCouches.map((c) => (c.uid === couche ? { ...c, pen: 0 } : c)))
    const pen = box.find((p) => p.id === pick)
    if (!pen) return
    const layer = layerOfPen(pen.id, pens, usedLayers)
    if (!layer) return setError('Une feuille trace avec 24 stylos au plus.')
    setPens({ ...pens, [layer]: { ...pens[layer], ...penCopy(pen) } })
    setLayers(sheetCouches.map((c) => (c.uid === couche ? { ...c, pen: layer } : c)))
  }
  /** STY-2: another pen of the box for an output layer, so for every couche on it. When that
   * pen already has a layer, the couches go there: they are drawn together. */
  const chooseLayerPen = (layer: number, pick: string) => {
    const pen = box.find((p) => p.id === pick)
    if (!pen) return
    const other = Object.entries(pens).find(([id, p]) => p.box === pen.id && Number(id) !== layer)
    const swapped = other ? sheetCouches.map((c) => withLayer(c, layer, Number(other[0]))) : []
    if (swapped.some((c, i) => JSON.stringify(c) !== JSON.stringify(sheetCouches[i]))) setLayers(swapped)
    else setPens({ ...pens, [layer]: { ...pens[layer], ...penCopy(pen) } })
  }
  /** CMP-12: the output layers of these pens of the box, for the elements of a pattern. */
  const inksFor = (picks: string[]): number[] => {
    const next = { ...pens }
    const inks: number[] = []
    for (const id of picks) {
      const pen = box.find((p) => p.id === id)
      if (!pen) continue
      const kept = [...usedLayers, ...inks]
      // every layer has had a pen: take one that nothing draws with any more
      const layer = layerOfPen(id, next, kept) || freeLayers(1, kept)[0]
      if (!layer) {
        setError(`Une feuille trace avec ${MAX_LAYER} stylos au plus.`)
        continue
      }
      next[layer] = { ...next[layer], ...penCopy(pen) }
      inks.push(layer)
    }
    setPens(next)
    return inks
  }
  /** CMP-7: a file becomes a couche on top of the others, its image under a key of its own. */
  const addFile = async (file: File) => {
    if (!doc) return
    try {
      const start: Start = await api.addFile(file, profileId, sheetPaper)
      const couche = start.composition[0]
      const key = `image-${uid()}`
      const image = couche.image ? start.images[couche.image] : null
      if (image) setImages((all) => ({ ...all, [key]: image }))
      const added = { ...couche, uid: uid(), image: image ? key : null, pen: couche.pen ? defaultPen() || couche.pen : 0 }
      setLayers([added, ...sheetCouches], added.uid)
      goTo('couches')
      notify(`« ${file.name} » ajouté sur la feuille`)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  /** Another image for the couches that read this one, their treatment kept but the crop. */
  const replaceImage = async (couche: Couche, file: File) => {
    try {
      const fresh = Object.values((await api.addFile(file, profileId, sheetPaper)).images)[0]
      if (!fresh) return setError(`« ${file.name} » n'est pas une image.`)
      const key = couche.image && images[couche.image] ? couche.image : `image-${uid()}`
      const params = images[key]?.params ?? fresh.params
      setImages((all) => ({
        ...all,
        [key]: { ...fresh, params: { ...params, crop_left: 0, crop_top: 0, crop_right: 0, crop_bottom: 0 } },
      }))
      setLayers(sheetCouches.map((c) => (c.uid === couche.uid ? { ...c, image: key } : c)))
    } catch (e) {
      setError((e as Error).message)
    }
  }
  /** CMP-9: these couches become one couche of plain lines, in the place of the topmost. */
  const mergeCouches = async (chosen: Couche[], all = false) => {
    if (!doc || !chosen.length) return
    const uids = chosen.map((c) => c.uid)
    abort.current?.abort()
    const ctrl = new AbortController()
    abort.current = ctrl // the merge takes the place of the computation in progress
    setBusy(true)
    try {
      const name = chosen.length === 1 ? coucheName(chosen[0]).slice(0, 60) : 'Fusion'
      const merged = await api.merge(doc.doc_id, { ...settings, composition: sheetCouches }, uids, name)
      if (latest.current.doc?.doc_id !== doc.doc_id) return
      history.commit() // the merge is a step of its own for Ctrl+Z
      setLayers(withMerged(sheetCouches, uids, merged), merged.uid)
      const undo = { label: 'Annuler', run: history.undo }
      if (chosen.length === 1) notify('Couche figée : il n’en reste que les traits, à leur place', [undo])
      else if (chosen.length > 2 && !all) {
        notify(`${chosen.length} couches fusionnées : un cache ou un masque agit sur tout ce qui est dessous`, [undo])
      } else notify(`${chosen.length} couches fusionnées en une`, [undo])
    } catch (e) {
      if ((e as Error).message !== 'Calcul annulé.') setError((e as Error).message)
    } finally {
      if (abort.current === ctrl) {
        setBusy(false)
        setProgress(null)
      }
    }
  }
  /** CMP-10: a gesture of the eraser or the pencil, one step of the history each. */
  const retouch = (points: number[]) => {
    if (!result) return
    const done = retouched(sheetCouches, selected, result, brush, points)
    if (!done) {
      return notify(
        brush.all || brush.tool === 'draw'
          ? 'Rien à retoucher ici : le dessin se calcule encore, ou aucune couche n’est tracée.'
          : `« ${activeCoucheName} » n’est pas tracée : choisissez une autre couche, ou gommez « Tout ».`,
      )
    }
    history.commit()
    setLayers(done.couches, done.select)
  }
  /** The pipette clicked on the image of its couche: its zone around that grey or colour. */
  const pickZone = async (u: number, v: number) => {
    const pick = zonePick
    const couche = sheetCouches.find((c) => c.uid === pick?.couche)
    const shade = couche && shadeOf(couche, images)
    if (!pick || !couche || !shade) return
    setZonePick(null)
    try {
      const value = await api.pick(shade, u, v)
      history.commit()
      const next =
        couche.effect.id === FIELD && couche.trace
          ? { ...couche, trace: { ...couche.trace, ...picked(couche.trace, pick.mode, value) } }
          : { ...couche, zone: picked(couche.zone ?? WHOLE_ZONE, pick.mode, value) }
      setLayers(sheetCouches.map((c) => (c.uid === couche.uid ? next : c)))
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const zoneTools: ZoneTools = {
    picking: zonePick,
    onPick: (couche, mode) => {
      setZonePick(mode ? { couche, mode } : null)
      if (mode) setRetouching(false)
    },
    shown: zoneShown,
    onShown: setZoneShown,
    onView: onZoneView,
  }

  const takeBrush = (tool: Brush['tool'] | null) => {
    setZonePick(null)
    setRetouching(tool !== null)
    if (tool) setBrush((b) => ({ ...b, tool }))
    setMoveMode(false)
    setMoveCouche(false)
    setSimulate(false)
    setCompare(false)
  }
  const drawByHand = () => {
    const own = handCouche(defaultPen() || 1)
    setLayers([own, ...sheetCouches], own.uid)
    takeBrush('draw')
  }

  /** PRJ-4: the settings of an export of the notebook, on its machine profile when it still
   * exists; its couches with their images, pens and seed too, unless they draw a sketch the
   * open document does not have. */
  const applyEntry = (e: NotebookEntry) => {
    const s = e.settings
    const machine = profiles.find((p) => p.id === s.profile_id) ?? profiles.find((p) => p.name === e.profile)
    if (machine) setProfileId(machine.id)
    else notify(`Le profil machine « ${e.profile} » n'existe plus : la mise en page reste sur le profil en cours.`)
    setSheetPaper(s.paper ?? null)
    setCleanup(s.cleanup)
    const couches = s.composition ?? null
    const ofSketch = couches === null || couches.some((c) => c.effect.id === SELF)
    if (ofSketch && (!isSketch || !/\.py$/i.test(e.document))) return
    setImages(boundImages(s.images, images, composition))
    setComposition(couches && boundCouches(couches, s.images, composition))
    setPens(synced(s.pens ?? {}, box))
    setSketch(s.sketch ?? {}) // GNR-3: the seed and the settings of the sketch
  }

  /** Puts a whole look in place, with a toast that can put the previous one back. */
  const takeLook = (look: Look, text: string, preset?: string) => {
    const before = snapshot
    const presetBefore = chosenPreset
    restore({ ...look, composition: look.composition ?? null })
    if (preset !== undefined) setChosenPreset(preset)
    notify(text, [
      {
        label: 'Annuler',
        run: () => {
          restore(before)
          setChosenPreset(presetBefore)
        },
      },
    ])
  }

  // CMP-5, GNR-3: chance drawn again. A composition draws its couches again, the locked ones
  // kept (or only their settings); a sketch alone takes a new seed. Ctrl+Z goes back.
  /** The pens of couches drawn again: others of the box, but for the layers of those kept. */
  const chancePens = (before: Couche[]) => {
    const kept = before.filter(keptByChance)
    if (kept.some((c) => !c.pen || sharesPens(c))) return pens // it draws on layers of its own, which are not known
    return withPens(Object.fromEntries(kept.filter((c) => pens[c.pen]).map((c) => [c.pen, pens[c.pen]])), CHANCE_LAYERS, shuffled(box))
  }
  const reroll = async (settingsOnly: boolean) => {
    if (!canReroll) return
    if (composition === null) {
      setSketch((p) => ({ ...p, seed: randomSeed() }))
      return
    }
    try {
      changeCouches(await api.rerollComposition(randomSeed(), composition, settingsOnly))
      if (!settingsOnly) setPens(chancePens(composition))
    } catch (e) {
      setError((e as Error).message)
    }
  }
  /** Nine draws side by side in the variants grid; a click adopts one. */
  const rerollBoard = async (settingsOnly: boolean) => {
    if (!canReroll) return
    try {
      const seeds = Array.from({ length: 9 }, () => randomSeed())
      const board: Variant[] =
        composition === null
          ? seeds.map((seed) => ({ label: `Graine ${seed}`, look: { ...snapshot, sketch: { ...sketch, seed } } }))
          : (await Promise.all(seeds.map((seed) => api.rerollComposition(seed, composition, settingsOnly)))).map(
              (couches, i) => ({
                label: `Tirage ${i + 1}`,
                look: { ...snapshot, composition: couches, pens: settingsOnly ? pens : chancePens(composition) },
                note: settingsOnly ? 'réglages tirés au hasard' : 'couches tirées au hasard',
              }),
            )
      setVariants(board)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const adoptVariant = (v: Variant) => {
    takeLook(v.look, `Variante adoptée : ${v.label}${v.note ? ` · ${v.note}` : ''}`, v.preset)
    setVariants(null)
  }

  // APE-8, PRJ-2: a preset keeps the placement, and a tuned cleanup (see presetVariant)
  const applyPreset = (preset: Preset) => {
    const v = presetVariant(snapshot, preset)
    const missing = Object.values(v.look.images).some((im) => !im.asset)
    const more = missing ? ' · choisissez l’image de ses couches' : ''
    takeLook(v.look, `Préréglage appliqué : ${preset.name} · ${v.note}${more}`, preset.name)
  }

  const savePreset = async (name: string) => {
    // the open sketch belongs to its document; the image of the selected couche, or the first,
    // is left open, to be the one of the sheet the preset is applied to
    const couches = (composition ?? []).filter((c) => c.effect.id !== SELF)
    if (!couches.length) return notify('Rien à enregistrer : un préréglage garde des couches, et la feuille n’en a pas.')
    const used = usedImages(images, couches)
    const free = (selected?.image && used[selected.image] ? used[selected.image] : Object.values(used)[0])?.asset
    const kept = Object.fromEntries(
      Object.entries(used).map(([k, im]) => [k, im.asset === free ? { ...im, asset: '', name: '' } : im]),
    )
    try {
      setPresets(await api.savePreset({ name, cleanup, images: kept, composition: couches, pens }))
      setChosenPreset(name)
      notify(`Préréglage « ${name} » enregistré`)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const deletePreset = async (name: string) => {
    if (!confirm(`Supprimer le préréglage « ${name} » ?`)) return
    setPresets(await api.deletePreset(name))
    setChosenPreset('')
  }

  // the variants grid with every technique in place of one (or added) in a couche of the image
  const compareTechniques = (uid: string, technique: number | null) => {
    setVariants(
      generators.map((g) => ({
        label: g.name,
        look: {
          ...snapshot,
          composition: (composition ?? []).map((c) => {
            if (c.uid !== uid || !c.trace) return c
            const list = c.trace.generators
            const next =
              technique === null ? [...list, defaults(g)] : list.map((x, k) => (k === technique ? defaults(g) : x))
            return { ...c, trace: { ...c.trace, generators: next } }
          }),
        },
      })),
    )
  }

  // GEN-12: the couches that trace this image become one couche per dominant colour, with the
  // techniques of the one chosen, at its place, each on its own output layer in its colour
  const separateColors = async (couche: Couche, count: number) => {
    const image = couche.image ? images[couche.image] : undefined
    if (!image) return
    try {
      const colors = await api.palette(image.asset, image.params, count)
      const same = (c: Couche) => drawsImage(c) && c.image === couche.image
      const others = sheetCouches.filter((c) => !same(c))
      // GEN-12: each colour drawn by the pen of the box nearest it, else on a layer of its own,
      // in its colour, its pen to choose
      const taken = [...others.map((c) => c.pen), ...Object.entries(pens).filter(([, p]) => p.box).map(([id]) => Number(id))]
      const free = freeLayers(colors.length, taken)
      const added: Record<number, Pen> = {}
      const layers = colors.map((color) => {
        const near = nearestPen(color, box)
        const layer = near ? layerOfPen(near.id, { ...pens, ...added }, taken) : (free.shift() ?? 0)
        if (layer) added[layer] = near ? penCopy(near) : { color }
        if (layer) taken.push(layer)
        return layer
      })
      const trace = couche.trace ?? newTrace(generators, true)
      const separated = colors.map((color, i): Couche => ({
        ...couche,
        ...placeOf(couche),
        uid: uid(),
        name: `Couleur ${i + 1}`,
        pen: layers[i],
        trace: { ...trace, darker_than: 100, lighter_than: 0, color, tolerance: null }, // shared out
      }))
      setLayers(withSeparated(sheetCouches, same, separated), separated[0]?.uid)
      setPens((ps) => ({ ...ps, ...Object.fromEntries(Object.entries(added).map(([id, p]) => [id, { ...ps[id], ...p }])) }))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const runLiftTarget = async () => {
    if (!doc) return
    setLiftBusy(true)
    try {
      setLift(await api.liftTarget(doc.doc_id, settings, target))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLiftBusy(false)
    }
  }

  const openCarnet = () => {
    goTo('export')
    // the carnet is under the export settings: show it once the step is on screen
    setTimeout(() => carnetRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60)
  }

  const doExport = async (kind: 'gcode' | 'svg') => {
    if (!doc) return
    setRefused(null)
    setExporting(true)
    try {
      const out = await exportFile(kind, {
        doc_id: doc.doc_id,
        ...settings,
        split_layers: split,
        thumbnail: captureThumbnail(),
      })
      if (out.ok) {
        notify(`${kind === 'gcode' ? 'G-code enregistré' : 'SVG enregistré'} : ${out.name} · Ajouté au carnet`, [
          { label: 'Ouvrir le carnet', run: openCarnet },
        ])
        notebook.list().then(setEntries).catch(() => undefined)
      } else if (out.refused) setRefused(out.refused)
      else setError(out.error ?? 'Export impossible')
    } finally {
      setExporting(false)
    }
  }


  const saveProfile = async () => {
    if (!editProfile) return
    try {
      const list = await api.saveProfile(editProfile)
      setProfiles(list)
      setProfileId(editProfile.id)
      setEditProfile(null)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const deleteProfile = async () => {
    if (!profile || !confirm(`Supprimer le profil « ${profile.name} » ?`)) return
    const list = await api.deleteProfile(profile.id)
    setProfiles(list)
    setProfileId(list[0]?.id ?? '')
  }

  const steps = doc ? STEPS : []
  const current = steps.find((s) => s.id === step) ? step : (steps[0]?.id ?? null)
  const isSketch = doc?.kind === 'sketch'
  // CMP-5: a seed to draw again, or effects chance may change
  const canReroll = composition === null ? isSketch : composition.length === 0 || composition.some((c) => !keptByChance(c))
  const showsPreview = result !== null && !variants

  // EXP-5: the export step asks the validator first, so the button can say why it waits
  const checkKey = doc && current === 'export' && result ? `${doc.doc_id}|${settingsKey}|${split}` : null
  useEffect(() => {
    if (!checkKey || !doc || busy) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      api
        .exportCheck(doc.doc_id, settings, split, ctrl.signal)
        .then((value) => setCheck({ key: checkKey, value }))
        .catch(() => undefined)
    }, 150)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [checkKey, doc, busy, settings, split])
  const exportCheck = check && check.key === checkKey ? check.value : null

  const shotAt = shot?.at
  const shotLook = shot?.look
  const shotReady = Boolean(shotResult)
  useEffect(() => {
    if (!comparing || !doc || !shotLook || shotReady || !profileId) return
    const ctrl = new AbortController()
    api
      .process(doc.doc_id, { ...shotLook, profile_id: profileId }, stepParam, ctrl.signal, 'snapshot')
      .then((r) =>
        setInstant((i) => (i && i.at === shotAt ? { ...i, results: { ...i.results, [shotKey]: r } } : i)),
      )
      .catch(() => undefined)
    return () => ctrl.abort()
  }, [comparing, doc, shotLook, shotAt, shotReady, shotKey, stepParam, profileId])
  useShortcuts({
    step: (n) => {
      const target = steps[n]
      if (target) goTo(target.id)
    },
    open: () => fileInput.current?.click(),
    help: () => setShowHelp((h) => !h),
    sheet: () => setShortcutsOpen((o) => !o),
    save: () => {
      if (!doc) return
      savedKey.current = '' // saves even when nothing changed
      void persist().then(() => notify('Projet enregistré'))
    },
    code: () => {
      if (isSketch) setCodeOpen(!codeOpen)
    },
    details: () => {
      if (result) setDetailsOpen(!detailsOpen)
    },
    fullscreen: () => {
      if (fullscreen || showsPreview) setFullscreen(!fullscreen)
    },
    reroll: (settingsOnly) => void reroll(settingsOnly),
    erase: () => {
      if (result && !variants) takeBrush(retouching ? null : 'erase')
    },
    escape: () => {
      setShortcutsOpen(false)
      setMachineOpen(false)
      if (zonePick) setZonePick(null)
      else if (retouching) takeBrush(null)
      else setFullscreen(false)
    },
  })

  // --- the preview and its toolbar ---------------------------------------------------------
  const viewOptions = result
    ? [
        { id: 'result', label: 'Dessin' },
        ...(result.images.length ? [{ id: 'image', label: 'Image traitée' }] : []),
        ...result.steps.filter((s) => s.id !== 'result').map((s) => ({ id: s.id, label: viewLabel(s.id, s.label) })),
      ]
    : []
  const viewValue = viewStep ?? 'result'
  if (result && !viewOptions.some((o) => o.id === viewValue)) {
    viewOptions.push({ id: viewValue, label: viewLabel(viewValue, viewValue) })
  }

  // CMP-8: the couche the outline shows selected, which the preview can drag
  const selected = sheetCouches.find((c) => c.uid === selectedCouche) ?? sheetCouches[0]
  const activeCouche = selected?.uid ?? null
  const coucheName = (c: Couche) =>
    c.name ||
    (c.effect.id === SELF
      ? titleOf(doc?.name ?? '')
      : c.effect.id === DRAWING
        ? 'Dessin'
        : (catalogue?.effects.find((e) => e.id === c.effect.id)?.name ?? c.effect.id))
  const activeCoucheName = selected ? coucheName(selected) : ''

  const preview1 = result && (
    <Preview
      result={result}
      options={previewOptions}
      onMove={shiftBy}
      timing={timing}
      fileName={fileStem}
      handle={previewHandle}
      moveMode={moveMode}
      couche={activeCouche}
      onMoveCouche={moveCoucheBy}
      moveCouche={moveCouche && activeCouche !== null}
      simulate={simulate}
      onSimulateEnd={() => setSimulate(false)}
      brush={retouching ? brush : null}
      zone={
        current === 'couches' && zoneShown && activeCouche && zoneMasks[activeCouche]
          ? { couche: activeCouche, url: zoneMasks[activeCouche] }
          : null
      }
      pick={zonePick?.couche ?? null}
      onPick={(u, v) => void pickZone(u, v)}
      onStroke={retouch}
      settled={settled}
      theme={theme}
      view={comparing ? compareView : undefined}
      onView={comparing ? setCompareView : undefined}
      header={
        comparing ? (
          <CompareHeader label="Maintenant" result={result} other={shotResult}>
            <button onClick={() => setCompare(false)} title="Revenir à l'aperçu seul ; l'instantané reste gardé">
              <Icon name="close" size={12} /> Fermer
            </button>
          </CompareHeader>
        ) : undefined
      }
    />
  )

  const toolbar = result && (
    <div className="view-toolbar" role="toolbar" aria-label="Aperçu">
      <label className="view-select" title="Ce que montre l'aperçu : le dessin, l'image traitée ou la sortie d'une étape du calcul">
        <span>Vue</span>
        <select value={viewValue} onChange={(e) => setViewStep(e.target.value === 'result' ? null : e.target.value)}>
          {viewOptions.map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
      {result.images.length > 0 && viewStep !== 'image' && (
        <label className="opacity" title="Opacité de l'image sous les tracés">
          <span>Image</span>
          <input
            type="range"
            className="slider"
            min={0}
            max={1}
            step={0.05}
            value={preview.imageOpacity}
            style={{ '--fill': `${preview.imageOpacity * 100}%` } as React.CSSProperties}
            onChange={(e) => setPreview((p) => ({ ...p, imageOpacity: e.target.valueAsNumber }))}
          />
        </label>
      )}
      <span className="tool-group chips">
        <Chip
          label="À vide"
          dot="rgb(0, 120, 255)"
          hint="Déplacements stylo levé, en pointillés bleus, dans l'ordre de tracé"
          on={preview.showTravel}
          onChange={(v) => setPreview((p) => ({ ...p, showTravel: v }))}
        />
        <Chip
          label={
            <>
              Courts <span className="chip-count">{result.after.total.small.toLocaleString('fr-FR')}</span>
            </>
          }
          dot={SHORT_OVERLAY}
          hint="Entoure en magenta les tracés de moins de 2 mm : ce sont eux qui multiplient les levées"
          on={preview.showSmall}
          onChange={(v) => setPreview((p) => ({ ...p, showSmall: v }))}
        />
        <Chip
          label="Changements"
          dot="rgb(255, 140, 0)"
          hint="Dans la vue d'une étape du nettoyage : en orange ce qu'elle a supprimé, en vert les tracés qu'elle a reliés"
          on={preview.showRemoved}
          onChange={(v) => setPreview((p) => ({ ...p, showRemoved: v }))}
        />
        <Popover button={<Icon name="more" />} title="Autres options d'affichage, et la feuille en PNG" buttonClassName="icon" className="view-more">
          {(close) => (
            <>
              {result.images.length > 0 && viewStep !== 'image' && (
                <label className="opacity-in-menu">
                  <span>Opacité de l'image</span>
                  <input
                    type="range"
                    className="slider"
                    min={0}
                    max={1}
                    step={0.05}
                    value={preview.imageOpacity}
                    style={{ '--fill': `${preview.imageOpacity * 100}%` } as React.CSSProperties}
                    onChange={(e) => setPreview((p) => ({ ...p, imageOpacity: e.target.valueAsNumber }))}
                  />
                </label>
              )}
              <NumberField
                label="Largeur du trait"
                unit="mm"
                step={0.05}
                max={3}
                slider={false}
                hint="Largeur du trait dans l'aperçu : mettez celle de votre stylo pour juger la densité"
                value={preview.penWidth}
                onChange={(v) => setPreview((p) => ({ ...p, penWidth: v }))}
              />
              {result.images.length > 0 && (
                <Check
                  label="Image importée, sans les réglages" help="Montre l’image telle qu’elle a été ouverte, sous le dessin."
                  checked={preview.originalImage}
                  onChange={(v) => setPreview((p) => ({ ...p, originalImage: v }))}
                />
              )}
              {result.layers.length > 0 && (
                <>
                  <h3>Calques et stylos</h3>
                  <LayerPens
                    layers={result.layers}
                    pens={layerPens}
                    visible={layerVisible}
                    box={box}
                    onPen={chooseLayerPen}
                    onBox={changeBox}
                    onVisible={setLayerVisible}
                  />
                </>
              )}
              <button
                className="menu-item"
                onClick={() => {
                  close()
                  previewHandle.current?.savePng()
                }}
                title="La feuille en PNG d'environ 250 ppp, sans les repères d'aide"
              >
                Télécharger la feuille en PNG
              </button>
            </>
          )}
        </Popover>
      </span>
      <span className="spacer" />
      <span className="tool-group">
        <button className="icon" onClick={() => previewHandle.current?.fit()} title="Voir toute la feuille" aria-label="Ajuster">
          <Icon name="fit" />
        </button>
        <button className="icon text" onClick={() => previewHandle.current?.scaleOne()} title="Échelle 1 : 1 mm à l'écran vaut 1 mm sur le papier">
          1:1
        </button>
        <button
          className={`icon${moveMode ? ' on' : ''}`}
          onClick={() => {
            setMoveMode((m) => !m)
            setRetouching(false)
            setMoveCouche(false)
          }}
          aria-pressed={moveMode}
          title="Déplacer le dessin sur la feuille en le glissant (ou Maj + glisser)"
          aria-label="Déplacer le dessin"
        >
          <Icon name="move" />
        </button>
        {activeCouche !== null && (
          <button
            className={`icon${moveCouche ? ' on' : ''}`}
            onClick={() => {
              setMoveCouche((m) => !m)
              setRetouching(false)
              setMoveMode(false)
            }}
            aria-pressed={moveCouche}
            title={`Déplacer la couche « ${activeCoucheName} » en la glissant (ou Alt + glisser) ; le reste de la composition ne bouge pas`}
            aria-label="Déplacer la couche"
          >
            <Icon name="moveCouche" />
          </button>
        )}
        <button
          className={`icon text${retouching ? ' on' : ''}`}
          onClick={() => takeBrush(retouching ? null : 'erase')}
          aria-pressed={retouching}
          title="Retoucher à la main : gomme, lasso, crayon (G)"
          aria-label="Retoucher"
        >
          <Icon name="eraser" />
        </button>
        <button
          className={`icon${simulate ? ' on' : ''}`}
          disabled={!timing}
          onClick={() => {
            setSimulate((s) => !s)
            setRetouching(false)
          }}
          aria-pressed={simulate}
          title="Simuler : rejoue le tracé dans l'ordre réel, aux vitesses de la machine"
          aria-label="Simuler"
        >
          <Icon name="play" />
        </button>
      </span>
      <span className="tool-group">
        <button
          className="icon"
          disabled={!doc || busy}
          onClick={() => {
            if (!doc || !result) return
            setInstant({ docId: doc.doc_id, at: Date.now(), look: snapshot, results: { [shotKey]: result } })
            setCompare(true)
            setCompareView(null)
            notify('Instantané gardé : il s’affiche à gauche du réglage en cours')
          }}
          title="Instantané : garde ce réglage et son résultat pour les comparer côte à côte aux suivants"
          aria-label="Instantané"
        >
          <Icon name="camera" />
        </button>
        {shot && (
          <button
            className={`icon${compare ? ' on' : ''}`}
            onClick={() => setCompare((c) => !c)}
            aria-pressed={compare}
            title="Comparer : l'instantané à gauche, le réglage en cours à droite"
            aria-label="Comparer"
          >
            <Icon name="compare" />
          </button>
        )}
        {canReroll && (
          <span className="reroll">
            <button
              className="text-button"
              onClick={() => void reroll(false)}
              title={
                composition === null
                  ? 'Relancer le hasard (R) : une nouvelle graine'
                  : 'Relancer le hasard (R) : de nouvelles couches à la place des couches non verrouillées. Ctrl+Z revient en arrière'
              }
            >
              <Icon name="dice" /> <span className="label">Relancer</span>
            </button>
            <Popover
              button={<Icon name="chevronDown" size={12} />}
              title="Autres façons de relancer le hasard"
              buttonClassName="icon"
              align="right"
              className="reroll-menu"
            >
              {(close) => (
                <>
                  {composition !== null && (
                    <button
                      className="menu-item"
                      onClick={() => {
                        close()
                        void reroll(true)
                      }}
                    >
                      Relancer les réglages seulement <kbd>Maj</kbd> <kbd>R</kbd>
                    </button>
                  )}
                  <button
                    className="menu-item"
                    onClick={() => {
                      close()
                      void rerollBoard(false)
                    }}
                  >
                    Planche de 9 tirages
                  </button>
                  {composition !== null && (
                    <button
                      className="menu-item"
                      onClick={() => {
                        close()
                        void rerollBoard(true)
                      }}
                    >
                      Planche de 9 réglages
                    </button>
                  )}
                </>
              )}
            </Popover>
          </span>
        )}
        <Popover
          button={<Icon name="grid" />}
          title="Variantes : plusieurs rendus du document côte à côte"
          buttonClassName="icon"
          align="right"
          className="variants-pop"
        >
          {(close) => (
            <VariantsPanel
              key={doc!.doc_id}
              look={snapshot}
              presets={presets}
              generators={generators}
              sketchParams={isSketch ? (sketchInfo?.params ?? []) : null}
              preferGroup={current === 'cleanup' ? 'Nettoyage' : isSketch && current === 'couches' ? 'Sketch' : ''}
              onShow={(v) => {
                close()
                setVariants(v)
              }}
            />
          )}
        </Popover>
      </span>
      <span className="tool-group">
        <button
          className="icon"
          onClick={() => setFullscreen(!fullscreen)}
          title={fullscreen ? 'Quitter le plein écran (F ou Échap)' : 'Plein écran (F)'}
          aria-label="Plein écran"
        >
          <Icon name={fullscreen ? 'exitFit' : 'fullscreen'} />
        </button>
        {isSketch && current !== 'couches' && (
          <button
            className={`text-button${codeOpen ? ' on' : ''}`}
            onClick={() => setCodeOpen(!codeOpen)}
            aria-pressed={codeOpen}
            title="Éditer le code du sketch à côté du dessin (touche E)"
          >
            <Icon name="code" /> Code
          </button>
        )}
      </span>
    </div>
  )

  // the preview with what floats over it: the computation pill
  const previewZone = (
    <div className={`preview-zone${busy && result ? ' computing' : ''}`}>
      {result ? (
        shot && compare ? (
          <Group orientation="horizontal" className="compare" id="og-compare" {...compareLayout}>
            <Panel id="snapshot" minSize="15%">
              {shotResult ? (
                <Preview
                  result={shotResult}
                  options={previewOptions}
                  timing={timing}
                  view={compareView}
                  onView={setCompareView}
                  header={
                    <CompareHeader
                      label={`Instantané · ${new Date(shot.at).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`}
                      result={shotResult}
                    >
                      <button
                        onClick={() => takeLook(shot.look, 'Réglages de l’instantané repris')}
                        title="Remettre les réglages de l'instantané"
                      >
                        <Icon name="restore" size={13} /> Reprendre
                      </button>
                      <button
                        className="icon"
                        onClick={() => setInstant(null)}
                        title="Oublier l'instantané"
                        aria-label="Oublier l'instantané"
                      >
                        <Icon name="trash" size={13} />
                      </button>
                    </CompareHeader>
                  }
                  role="snapshot"
                  fileName={`${fileStem}_instantane`}
                  theme={theme}
                />
              ) : (
                <div className="preview compare-wait">
                  <div className="preview-toolbar preview-title">
                    <CompareHeader label="Instantané" result={null} />
                  </div>
                  <div className="preview-empty">
                    <span className="spinner" /> <span className="muted">Instantané dans cette vue…</span>
                  </div>
                </div>
              )}
            </Panel>
            <Separator className="resize-handle vertical" />
            <Panel id="current" minSize="15%">
              {preview1}
            </Panel>
          </Group>
        ) : (
          preview1
        )
      ) : (
        <div className="preview-empty">{!busy && error && <span className="muted">Pas de dessin à montrer.</span>}</div>
      )}
      {busy && (
        <div className={`compute-pill${result ? '' : ' first'}`} role="status">
          <span className="spinner" />
          <span className="compute-text">
            Calcul{progress?.stage ? ` : ${progress.stage}` : '…'}
            {progress?.fraction != null && <strong> {Math.round(progress.fraction * 100)} %</strong>}
          </span>
          <button className="link" onClick={cancelCompute}>
            Annuler
          </button>
          <ProgressBar fraction={progress?.fraction} label="Calcul" />
        </div>
      )}
    </div>
  )

  const errorBanner = error && !(codeOpen && isSketch && error.startsWith('Sketch')) && (
    <div className="error" role="alert">
      {error}
      <button className="icon" onClick={() => setError(null)} title="Fermer" aria-label="Fermer">
        ✕
      </button>
    </div>
  )

  const addsCouche = doc !== null // a file dropped on an open sheet joins it
  const stepTitle = steps.find((s) => s.id === current)?.label

  return (
    <div
      className={`app${dragging ? ' dragging' : ''}${showHelp ? ' show-help' : ''}${busy ? ' busy' : ''}${fullscreen && showsPreview ? ' fullscreen' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false)
      }}
      onDrop={(e) => {
        e.preventDefault()
        setDragging(false)
        const file = e.dataTransfer.files[0]
        if (!file) return
        if (addsCouche && !/\.py$/i.test(file.name)) void addFile(file)
        else openFile(file)
      }}
      data-drop={addsCouche ? 'Déposez pour ajouter une couche à la feuille' : 'Déposez le fichier pour l’ouvrir'}
    >
      <Tooltips />
      <TopBar
        busy={busy}
        onHome={() => void goHome()}
        doc={
          doc
            ? {
                name: project?.name ?? (isSketch ? titleOf(doc.name) : stemOf(doc.name)),
                canRename: project !== null,
                onRename: (name) => void renameProject(name),
                save,
              }
            : null
        }
        steps={steps}
        current={current}
        onStep={goTo}
        canUndo={history.canUndo}
        canRedo={history.canRedo}
        onUndo={history.undo}
        onRedo={history.redo}
        machineName={profile?.name ?? '…'}
        onMachine={() => setMachineOpen(true)}
        onHelp={() => setShortcutsOpen(true)}
        paper={paper}
        onPaper={choosePaper}
      />

      <input
        ref={fileInput}
        type="file"
        hidden
        accept={ACCEPT}
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) openFile(file)
          e.target.value = ''
        }}
      />
      {shortcutsOpen && (
        <Shortcuts
          steps={steps.map((s) => s.label)}
          showHelp={showHelp}
          onShowHelp={setShowHelp}
          onClose={() => setShortcutsOpen(false)}
        />
      )}
      {toast && <Toast key={toast.id} toast={toast} onClose={closeToast} />}

      {machineOpen && (
        <div className="modal-backdrop" onClick={() => setMachineOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Machine">
            <div className="row modal-head">
              <h2>Machine</h2>
              <button className="icon" onClick={() => setMachineOpen(false)} title="Fermer (Échap)" aria-label="Fermer">
                ✕
              </button>
            </div>
            <MachineSettings
              profileId={profileId}
              setProfileId={setProfileId}
              profiles={profiles}
              profile={profile}
              editProfile={editProfile}
              setEditProfile={setEditProfile}
              saveProfile={saveProfile}
              deleteProfile={deleteProfile}
            />
            <div className="modal-foot">
              <button
                onClick={() => {
                  setMachineOpen(false)
                  openSketch(CALIBRATION_SKETCH)
                }}
                title="Une feuille d'essai pour régler le stylo et vérifier les dimensions"
              >
                <Icon name="target" /> Ouvrir la mire de calibration
              </button>
            </div>
          </div>
        </div>
      )}

      {!doc ? (
        <main className="home-main">
          {errorBanner}
          {restoring ? (
            <div className="restoring muted">
              <span className="spinner" /> Ouverture du dernier projet…
            </div>
          ) : (
            <Home
              accept={ACCEPT}
              projects={projects}
              sketchFiles={sketchFiles}
              onFile={openFile}
              onOpenProject={(slug) => void openProject(slug)}
              onDeleteProject={(p) => void deleteProject(p)}
              onOpenSketch={openSketch}
              onNewSheet={createSheet}
              onNewSketch={createSketch}
              onRandom={() => void openRandom()}
            />
          )}
        </main>
      ) : (
        <Group orientation="horizontal" className="workspace" id="og-main" {...mainLayout}>
          <Panel id="side" defaultSize={320} minSize={290} maxSize="50%">
            <aside className="sidebar">
              {stepTitle && current !== 'couches' && <h1 className="step-title">{stepTitle}</h1>}
              {current === 'couches' && (
                <CouchesPanel
                  head={{
                    presets,
                    generators,
                    chosen: chosenPreset,
                    onApply: applyPreset,
                    onSave: (name) => void savePreset(name),
                    onDelete: (name) => void deletePreset(name),
                  }}
                  sketch={
                    isSketch
                      ? {
                          info: sketchInfo,
                          file: doc.name,
                          title: titleOf(doc.name),
                          editorOpen: codeOpen,
                          onEditor: () => setCodeOpen(!codeOpen),
                        }
                      : null
                  }
                  values={sketch}
                  onValues={setSketch}
                  editor={{
                    couches: composition,
                    onChange: changeCouches,
                    images,
                    onImage: setImageParams,
                    onImageCopy: (key, image) => setImages((all) => ({ ...all, [key]: image })),
                    onImageFile: (couche, file) => void replaceImage(couche, file),
                    onAddFile: (file) => void addFile(file),
                    onDraw: drawByHand,
                    onMerge: (chosen, all) => void mergeCouches(chosen, all),
                    onReroll: () => void reroll(false),
                    usedLayers,
                    cropping,
                    onCrop: setCropping,
                    catalogue,
                    sketchFiles,
                    selected: activeCouche,
                    onSelect: setSelectedCouche,
                    generators,
                    mmPerPx,
                    pens,
                    box,
                    onChoosePen: choosePen,
                    onInks: inksFor,
                    onBox: changeBox,
                    onSeparate: separateColors,
                    onCompare: compareTechniques,
                    zoneTools,
                  }}
                  penList={
                    result && result.layers.length > 0 ? (
                      <LayerPens
                        layers={result.layers}
                        pens={layerPens}
                        visible={layerVisible}
                        box={box}
                        onPen={chooseLayerPen}
                        onBox={changeBox}
                        onVisible={setLayerVisible}
                      />
                    ) : null
                  }
                />
              )}

              {current === 'cleanup' && (
                <>
                  <section className="lift-target">
                    <h2 data-tip="Une levée : le stylo se lève, se déplace et se repose. Moins il y en a, plus le tracé est rapide.">Objectif de levées</h2>
                    <LiftTarget
                      target={target}
                      setTarget={setTarget}
                      doc={doc}
                      liftBusy={liftBusy}
                      runLiftTarget={runLiftTarget}
                      lift={lift}
                      setCleanup={setCleanup}
                    />
                  </section>
                  <CleanupSettings cleanup={cleanup} set={set} />
                </>
              )}

              {current === 'placement' && (
                <>
                  {profile && <PaperField paper={sheetPaper} machine={profile} onChange={setSheetPaper} />}
                  <LayoutSettings
                    cleanup={cleanup}
                    result={result}
                    profile={profile}
                    onFit={setFit}
                    onMargin={set('margin')}
                    onAlign={(a: Align) => setCleanup((c) => ({ ...c, align: a }))}
                    onRotation={set('rotation')}
                    onFree={setFree}
                    onShift={shiftBy}
                  />
                </>
              )}

              {current === 'export' && (
                <>
                  <ExportPanel
                    result={result}
                    busy={busy}
                    profile={profile}
                    margin={cleanup.margin}
                    minLength={cleanup.min_length}
                    smallAlert={smallAlert}
                    check={exportCheck}
                    split={split}
                    setSplit={setSplit}
                    onShift={shiftBy}
                    onFit={() => setFit(true)}
                    onMinLength={(v) => {
                      set('min_length')(v)
                      notify(`Longueur minimale réglée à ${v.toLocaleString('fr-FR')} mm (Nettoyage)`)
                    }}
                    onProfile={() => setMachineOpen(true)}
                    hidden={(result?.layers ?? []).filter((la) => layerPens[la.id]?.hidden && la.lines.length > 0)}
                    onShowLayers={(ids) => ids.forEach((id) => setLayerVisible(id, true))}
                    doExport={(kind) => void doExport(kind)}
                    exporting={exporting}
                    refused={refused}
                  />
                  <section ref={carnetRef}>
                    <h2 data-tip="Chaque export y est noté avec ses réglages. Vous pouvez y joindre une note et une photo du tracé.">Carnet</h2>
                    <NotebookPanel
                      entries={entries}
                      onEntries={setEntries}
                      onApply={applyEntry}
                      onError={setError}
                    />
                  </section>
                </>
              )}
            </aside>
          </Panel>
          <Separator className="resize-handle vertical" />
          <Panel id="work" minSize="30%">
            <main className="work">
              {errorBanner}
              <div className="view-area">
                {cropping && images[cropping] ? (
                  <CropEditor
                    asset={images[cropping].asset}
                    image={images[cropping].params}
                    onCrop={(c) => setImageParams(cropping, (p) => ({ ...p, ...c }))}
                    onClose={closeCrop}
                  />
                ) : variants ? (
                  <VariantsGrid
                    docId={doc.doc_id}
                    profileId={profileId}
                    current={snapshot}
                    variants={variants}
                    box={box}
                    onAdopt={adoptVariant}
                    onClose={() => setVariants(null)}
                  />
                ) : (
                  <>
                    {toolbar}
                    {retouching && result && (
                      <RetouchBar brush={brush} onChange={setBrush} couche={activeCoucheName} onClose={() => takeBrush(null)} />
                    )}
                    <div className="view-body">
                      {isSketch && codeOpen && !fullscreen ? (
                        <Group orientation="horizontal" className="code-split" id="og-code" {...codeLayout}>
                          <Panel id="code" defaultSize="42%" minSize="22%">
                            <Suspense
                              fallback={
                                <div className="code-panel code-loading">
                                  <span className="muted small">Ouverture de l'éditeur…</span>
                                  <ProgressBar fraction={null} label="Chargement de l'éditeur" />
                                </div>
                              }
                            >
                              <CodeEditor
                                key={doc.doc_id}
                                docId={doc.doc_id}
                                fileName={doc.name}
                                version={sketchInfo?.version}
                                error={sketchInfo?.error ?? (error?.startsWith('Sketch') ? error : null)}
                                busy={busy}
                                generators={generators}
                                onSaved={takeSketchInfo}
                                onClose={() => setCodeOpen(false)}
                              />
                            </Suspense>
                          </Panel>
                          <Separator className="resize-handle vertical" />
                          <Panel id="drawing" minSize="25%">
                            {previewZone}
                          </Panel>
                        </Group>
                      ) : (
                        previewZone
                      )}
                    </div>
                  </>
                )}
                {detailsOpen && result && (
                  <DetailsDrawer
                    result={result}
                    shown={viewStep ?? result.step}
                    alert={smallAlert}
                    onAlert={setSmallAlert}
                    feed={profile?.feed ?? 1500}
                    minLength={cleanup.min_length}
                  />
                )}
                <StatusBar
                  result={result}
                  stale={busy}
                  open={detailsOpen}
                  onToggle={() => setDetailsOpen(!detailsOpen)}
                  alert={smallAlert}
                />
              </div>
            </main>
          </Panel>
        </Group>
      )}
    </div>
  )
}
