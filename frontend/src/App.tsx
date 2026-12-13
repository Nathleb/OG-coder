import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Group, Panel, Separator, useDefaultLayout } from 'react-resizable-panels'
import {
  api,
  DEFAULT_CLEANUP,
  DEFAULT_IMAGE,
  exportFile,
  notebook,
  sketches,
  type CleanupParams,
  type Couche,
  type EffectCatalogue,
  type ParamValue,
  type SketchKind,
  type SketchFile,
  type SketchInfo,
  type NotebookEntry,
  type GeneratorSpec,
  type ImageParams,
  type LayerSettings,
  type Preset,
  type ProjectInfo,
  type Progress,
  type Settings,
  type ExportRefused,
  type ImportResult,
  type LiftTargetResult,
  type MachineProfile,
  type ProcessResult,
} from './api'
import { Chip, NumberField } from './fields'
import { Histogram } from './Histogram'
import { defaults, newLayer } from './layerDefaults'
import { LayersEditor } from './layers'
import { NotebookPanel } from './notebook'
import { SketchCards, SketchGallery, SketchPanel } from './sketches'
import { duration, LAYER_COLORS, SMALL_LINE_MM } from './geometry'
import { Preview, type PreviewOptions } from './Preview'
import { CleanupSettings, ExportSettings, ImageSettings, LiftTarget, MachineSettings, PlacementSettings } from './panels'
import { PresetPanel, ProjectList, ProjectPanel, RecentProjects } from './projects'
import { Kpis, StatsTable, StepsTable } from './stats'
import { firstStep, stepsFor, viewFor, type Mode, type StepId } from './steps'
import { VariantsGrid, VariantsPanel, type Variant } from './variants'
import { captureThumbnail } from './thumbnail'
import { useHistory } from './useHistory'
import { Shortcuts } from './shortcuts'
import { useShortcuts } from './useShortcuts'
import { useFullscreen } from './useFullscreen'
import { ProgressBar } from './progressBar'

// CodeMirror is large: the editor loads the first time it opens
const CodeEditor = lazy(() => import('./codeEditor').then((m) => ({ default: m.CodeEditor })))

const ACCEPT = '.svg,.gcode,.nc,.ngc,.gc,.tap,.txt,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff'

export default function App() {
  const [profiles, setProfiles] = useState<MachineProfile[]>([])
  const [profileId, setProfileId] = useState<string>('')
  const [editProfile, setEditProfile] = useState<MachineProfile | null>(null)
  const [doc, setDoc] = useState<ImportResult | null>(null)
  const [cleanup, setCleanup] = useState<CleanupParams>(DEFAULT_CLEANUP)
  const [image, setImage] = useState<ImageParams>(DEFAULT_IMAGE)
  const [generators, setGenerators] = useState<GeneratorSpec[]>([])
  const [layers, setLayers] = useState<LayerSettings[]>([newLayer(1, undefined)])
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
    showSmall: true,
    showRemoved: true,
    imageOpacity: 0.35,
    imageOnly: false,
    originalImage: false,
  })
  const [viewStep, setViewStep] = useState<string | null>(null) // null: the result
  const [projects, setProjects] = useState<ProjectInfo[]>([])
  const [projectName, setProjectName] = useState('')
  const [projectMsg, setProjectMsg] = useState<string | null>(null)
  const [presets, setPresets] = useState<Preset[]>([])
  const [entries, setEntries] = useState<NotebookEntry[]>([])
  const [sketchFiles, setSketchFiles] = useState<SketchFile[]>([])
  const [sketchInfo, setSketchInfo] = useState<SketchInfo | null>(null)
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
  const [catalogue, setCatalogue] = useState<EffectCatalogue | null>(null) // CMP-2, CMP-3
  // APE-5: settings and result kept to compare with the current ones
  const [instant, setInstant] = useState<{
    docId: string
    cleanup: CleanupParams
    image: ImageParams
    layers: LayerSettings[]
    result: ProcessResult
  } | null>(null)
  const [compare, setCompare] = useState(true)
  const [mode, setMode] = useState<Mode>('file')
  const [step, setStep] = useState<StepId>('entry')
  const [machineOpen, setMachineOpen] = useState(false)
  const [variants, setVariants] = useState<Variant[] | null>(null) // APE-8
  // help under every setting, or folded behind its info button; kept between sessions
  const [showHelp, setShowHelp] = useState(() => localStorage.getItem('og-help') === '1')
  const [toast, setToast] = useState<{ id: number; text: string } | null>(null)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [fullscreen, setFullscreen] = useFullscreen()
  // the code editor of the workshop, open or not, kept between sessions
  const [codeOpen, setCodeOpenState] = useState(() => localStorage.getItem('og-code') === '1')
  const setCodeOpen = (open: boolean) => {
    localStorage.setItem('og-code', open ? '1' : '0')
    setCodeOpenState(open)
  }
  // sizes of the zones, kept between sessions
  const mainLayout = useDefaultLayout({ id: 'og-main', storage: localStorage })
  const workLayout = useDefaultLayout({ id: 'og-work', storage: localStorage })
  const compareLayout = useDefaultLayout({ id: 'og-compare', storage: localStorage })
  const codeLayout = useDefaultLayout({ id: 'og-code', storage: localStorage })

  // APE-7: each step shows its own output in the preview
  const goTo = useCallback((id: StepId) => {
    setStep(id)
    setViewStep(viewFor(id))
  }, [])
  const switchMode = (next: Mode) => {
    setMode(next)
    const keep = doc && (doc.kind === 'sketch') === (next === 'workshop')
    goTo(keep && doc ? firstStep(doc) : next === 'workshop' ? 'sketches' : 'entry')
  }

  const snapshot = useMemo(
    () => ({ cleanup, image, layers, sketch, composition }),
    [cleanup, image, layers, sketch, composition],
  )
  const restore = useCallback((snap: typeof snapshot) => {
    setCleanup(snap.cleanup)
    setImage(snap.image)
    setLayers(snap.layers)
    setSketch(snap.sketch)
    setComposition(snap.composition)
  }, [])
  const history = useHistory(snapshot, restore)
  const resetHistory = history.reset
  const [target, setTarget] = useState(500)
  const [lift, setLift] = useState<LiftTargetResult | null>(null)
  const [liftBusy, setLiftBusy] = useState(false)
  const [split, setSplit] = useState(false)
  const [refused, setRefused] = useState<ExportRefused | null>(null)
  const [exportMsg, setExportMsg] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => localStorage.setItem('og-help', showHelp ? '1' : '0'), [showHelp])
  const notify = useCallback((text: string) => setToast({ id: Date.now(), text }), [])
  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(null), 3300)
    return () => clearTimeout(timer)
  }, [toast])

  const shiftBy = (dx: number, dy: number) =>
    setCleanup((c) => ({
      ...c,
      offset_x: Math.round((c.offset_x + dx) * 100) / 100,
      offset_y: Math.round((c.offset_y + dy) * 100) / 100,
    }))

  const set = <K extends keyof CleanupParams>(key: K) => (v: CleanupParams[K]) =>
    setCleanup((c) => ({ ...c, [key]: v }))
  const setImg = <K extends keyof ImageParams>(key: K) => (v: ImageParams[K]) =>
    setImage((c) => ({ ...c, [key]: v }))

  useEffect(() => {
    api
      .profiles()
      .then((p) => {
        setProfiles(p)
        setProfileId(p[0]?.id ?? '')
      })
      .catch((e: Error) => setError(e.message))
    api.projects().then(setProjects).catch(() => setProjects([]))
    api.presets().then(setPresets).catch(() => setPresets([]))
    notebook.list().then(setEntries).catch(() => setEntries([]))
    sketches.list().then(setSketchFiles).catch(() => setSketchFiles([]))
    api
      .generators()
      .then((g) => {
        setGenerators(g)
        if (g[0]) setLayers([newLayer(1, g[0])])
      })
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
  const stem = (doc?.name ?? 'dessin').replace(/\.[^.]+$/, '') // EXP-4: PNG file name
  const settings: Settings = { profile_id: profileId, cleanup, image, layers, sketch, composition }
  const sketchVersion = sketchInfo?.version
  // size on the paper of one pixel of the working image, to show px settings in mm
  const mmPerPx =
    result?.image && doc?.size
      ? (result.image.rect[2] - result.image.rect[0]) /
        ((image.resolution * doc.size[0]) / Math.max(doc.size[0], doc.size[1]))
      : null

  // Every change of a setting recomputes the cleanup, debounced, cancelling the previous call.
  useEffect(() => {
    if (!doc || !profileId) return
    const timer = setTimeout(() => {
      abort.current?.abort()
      const ctrl = new AbortController()
      abort.current = ctrl
      setBusy(true)
      api
        .process(
          doc.doc_id,
          { profile_id: profileId, cleanup, image, layers, sketch, composition },
          viewStep === 'image' ? null : viewStep,
          ctrl.signal,
        )
        .then((r) => {
          setResult(r)
          setError(null)
          setRefused(null)
        })
        .catch((e: Error) => {
          if (e.name !== 'AbortError' && e.message !== 'Calcul annulé.') setError(e.message)
        })
        .finally(() => {
          if (abort.current === ctrl) {
            setBusy(false)
            setProgress(null)
          }
        })
    }, 200)
    return () => clearTimeout(timer)
    // sketchVersion: an edited sketch file recomputes (GNR-2)
  }, [doc, profileId, cleanup, image, layers, sketch, composition, sketchVersion, viewStep])

  // GNR-2: follow the sketch file; a new version reloads its parameters and recomputes
  useEffect(() => {
    if (doc?.kind !== 'sketch') return
    let stop = false
    const poll = () =>
      sketches
        .info(doc.doc_id)
        .then((info) => !stop && takeSketchInfo(info))
        .catch(() => undefined)
    void poll()
    const timer = setInterval(poll, 1000)
    return () => {
      stop = true
      clearInterval(timer)
    }
  }, [doc, takeSketchInfo])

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

  const importFrom = useCallback(
    async (load: () => Promise<ImportResult>, startWith: Couche[] | null = null) => {
      setError(null)
      setLift(null)
      setResult(null)
      setExportMsg(null)
      try {
        const res = await load()
        const sheet = profile ?? { width: 300, height: 210 }
        const b = res.bounds
        const outside = b !== null && (b[0] < 0 || b[1] < 0 || b[2] > sheet.width || b[3] > sheet.height)
        setCleanup((c) => ({ ...c, fit: res.kind === 'image' || (res.kind === 'svg' && outside) }))
        setPreview((p) => ({ ...p, visible: {} }))
        setMode(res.kind === 'sketch' ? 'workshop' : 'file')
        goTo(firstStep(res))
        setVariants(null)
        setProjectName(res.name.replace(/\.[^.]+$/, ''))
        setProjectMsg(null)
        setSketch({ seed: 1 })
        setComposition(startWith)
        setSketchInfo(null)
        resetHistory()
        setDoc(res)
        if (res.kind === 'sketch') sketches.list().then(setSketchFiles).catch(() => undefined)
      } catch (e) {
        setError((e as Error).message)
      }
    },
    [profile, resetHistory, goTo],
  )

  const openSketch = (name: string) => void importFrom(() => sketches.open(name))
  const createSketch = (name: string, kind: SketchKind) =>
    void importFrom(() => sketches.create(name, kind), kind === 'composition' ? [] : null)
  const setSketchImage = async (file: File | null) => {
    if (!doc) return
    try {
      setSketchInfo(file ? await sketches.setImage(doc.doc_id, file) : await sketches.dropImage(doc.doc_id))
      setSketch((v) => ({ ...v })) // recompute with or without the image
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const openProject = async (slug: string) => {
    setError(null)
    setLift(null)
    setExportMsg(null)
    try {
      const opened = await api.openProject(slug)
      const st = opened.settings
      if (st.profile_id && profiles.some((p) => p.id === st.profile_id)) setProfileId(st.profile_id)
      setCleanup(st.cleanup)
      setImage(st.image)
      setLayers(st.layers)
      setSketch(st.sketch ?? { seed: 1 })
      setComposition(st.composition ?? null)
      setSketchInfo(null)
      setPreview((p) => ({ ...p, visible: {} }))
      setMode(opened.document.kind === 'sketch' ? 'workshop' : 'file')
      goTo(firstStep(opened.document))
      setVariants(null)
      setProjectName(opened.name)
      setProjectMsg(null)
      resetHistory()
      setResult(null)
      setDoc(opened.document)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const saveProject = async () => {
    if (!doc) return
    try {
      const info = await api.saveProject(doc.doc_id, projectName.trim(), settings, captureThumbnail())
      setProjectMsg(`Enregistré dans ${info.slug}.`)
      notify(`Projet enregistré : ${info.slug}`)
      setProjects(await api.projects())
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const applySettings = (s: { cleanup: CleanupParams; image: ImageParams; layers: LayerSettings[] }) => {
    setCleanup(s.cleanup)
    setImage(s.image)
    setLayers(s.layers)
  }

  const adoptVariant = (v: Variant) => {
    setCleanup(v.look.cleanup)
    setImage(v.look.image)
    setLayers(v.look.layers)
    setSketch(v.look.sketch)
    setComposition(v.look.composition ?? null)
    setVariants(null)
  }

  const applyPreset = (preset: Preset) => {
    setCleanup(preset.cleanup)
    setImage(preset.image)
    setLayers(preset.layers)
  }

  const savePreset = async (name: string) => {
    try {
      setPresets(await api.savePreset({ name, builtin: false, cleanup, image, layers }))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const deletePreset = async (name: string) => {
    if (!confirm(`Supprimer le préréglage « ${name} » ?`)) return
    setPresets(await api.deletePreset(name))
  }

  // GEN-12: one layer per dominant colour, with the techniques of the first layer
  const separateColors = async (count: number) => {
    if (!doc) return
    try {
      const colors = await api.palette(doc.doc_id, image, count)
      const techniques = layers[0]?.generators ?? (generators[0] ? [defaults(generators[0])] : [])
      setLayers(
        colors.map((color, i) => ({
          name: `Couleur ${i + 1}`,
          darker_than: 100,
          lighter_than: 0,
          color,
          generators: techniques,
        })),
      )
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

  const doExport = async (kind: 'gcode' | 'svg') => {
    if (!doc) return
    setRefused(null)
    setExportMsg(null)
    const out = await exportFile(kind, {
      doc_id: doc.doc_id,
      ...settings,
      split_layers: split,
      thumbnail: captureThumbnail(),
    })
    if (out.ok) {
      setExportMsg(
        `${kind === 'gcode' ? 'G-code validé et téléchargé' : 'SVG téléchargé'}, inscrit au carnet.`,
      )
      notify(kind === 'gcode' ? 'G-code validé et téléchargé' : 'SVG téléchargé')
      notebook.list().then(setEntries).catch(() => undefined)
    }
    else if (out.refused) setRefused(out.refused)
    else setError(out.error ?? 'Export impossible')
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

  const steps = stepsFor(mode, doc, Boolean(sketchInfo?.has_image))
  const current = steps.find((s) => s.id === step && s.enabled) ? step : steps[0].id
  useShortcuts({
    step: (n) => {
      const target = steps[n]
      if (target?.enabled) goTo(target.id)
    },
    open: () => fileInput.current?.click(),
    help: () => setShowHelp((h) => !h),
    sheet: () => setShortcutsOpen((o) => !o),
    save: () => {
      if (doc && result && projectName.trim()) void saveProject()
    },
    code: () => {
      if (doc?.kind === 'sketch') setCodeOpen(!codeOpen)
    },
    fullscreen: () => {
      if (fullscreen || (result && !variants)) setFullscreen(!fullscreen)
    },
    escape: () => {
      setShortcutsOpen(false)
      setMachineOpen(false)
      setFullscreen(false)
    },
  })
  const preview1 = (
    <Preview
      result={result!}
      options={{ ...preview, imageOnly: viewStep === 'image' }}
      onMove={shiftBy}
      timing={timing}
      fileName={stem}
      title={shot && compare ? `En cours · ${result!.after.total.lifts} levées · ${duration(result!.after.total.duration)}` : undefined}
    />
  )

  // the preview with what floats over it: loading bar, progress, full-screen exit
  const previewZone = (
    <div className={`preview-zone${busy ? ' computing' : ''}`}>
      {busy && (
        <div className="preview-loader">
          <ProgressBar fraction={progress?.fraction} label="Calcul" />
        </div>
      )}
      {fullscreen && (
        <button className="fs-exit" onClick={() => setFullscreen(false)} title="Quitter le plein écran (F ou Échap)">
          <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
            <path d="M6 2v4H2M14 6h-4V2M10 14v-4h4M2 10h4v4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          Quitter
        </button>
      )}
      {busy && progress && progress.elapsed > 0.4 && (
        <div className="status-pill" role="status">
          <div className="status-text">
            <span className="status-stage">{progress.stage}</span>
            <span className="muted">
              {progress.fraction !== null && `${Math.round(progress.fraction * 100)} % · `}
              {progress.elapsed.toFixed(0)} s
            </span>
            <ProgressBar fraction={progress.fraction} label={progress.stage} />
          </div>
          <button onClick={cancelCompute}>Annuler</button>
        </div>
      )}
      {shot && compare ? (
        <Group orientation="horizontal" className="compare" id="og-compare" {...compareLayout}>
          <Panel id="snapshot" minSize="15%">
            <Preview
              result={shot.result}
              options={preview}
              timing={timing}
              title={`Instantané · ${shot.result.after.total.lifts} levées · ${duration(shot.result.after.total.duration)}`}
              role="snapshot"
              fileName={`${stem}_instantane`}
            />
          </Panel>
          <Separator className="resize-handle vertical" />
          <Panel id="current" minSize="15%">
            {preview1}
          </Panel>
        </Group>
      ) : (
        preview1
      )}
    </div>
  )

  return (
    <div
      className={`app${dragging ? ' dragging' : ''}${showHelp ? ' show-help' : ''}${busy ? ' busy' : ''}${fullscreen && result && !variants ? ' fullscreen' : ''}`}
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
        if (file) void importFrom(() => api.importFile(file, profileId))
      }}
    >
      <header className="topbar">
        <h1 className="brand">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path
              d="M4 19c3-9 6-13 9-10s2 7 7-4"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <circle cx="20" cy="5" r="2.2" fill="currentColor" />
          </svg>
          OG-coder
        </h1>
        <div className="segmented" role="tablist" aria-label="Mode">
          <button role="tab" aria-selected={mode === 'file'} className={mode === 'file' ? 'on' : ''} onClick={() => switchMode('file')}>
            Fichier
          </button>
          <button
            role="tab"
            aria-selected={mode === 'workshop'}
            className={mode === 'workshop' ? 'on' : ''}
            onClick={() => switchMode('workshop')}
          >
            Atelier génératif
          </button>
        </div>
        <nav className="stepper" aria-label="Étapes">
          {steps.map((s, i) => (
            <span key={s.id} className="row" style={{ gap: 0, flexWrap: 'nowrap' }}>
              {i > 0 && <span className="link-line" aria-hidden="true" />}
              <button
                className={s.id === current ? 'current' : ''}
                disabled={!s.enabled}
                onClick={() => goTo(s.id)}
                title={`${s.label} (touche ${i + 1})`}
                aria-current={s.id === current ? 'step' : undefined}
              >
                <span className="step-number">{i + 1}</span> {s.label}
              </button>
            </span>
          ))}
        </nav>
        <span className="doc-name">{doc && <span className="doc-chip" title={doc.name}>{doc.name}</span>}</span>
        <span className="undo">
          <button className="icon" disabled={!history.canUndo} onClick={history.undo} title="Annuler le dernier réglage (Ctrl+Z)">
            ↶
          </button>
          <button className="icon" disabled={!history.canRedo} onClick={history.redo} title="Rétablir (Ctrl+Y)">
            ↷
          </button>
        </span>
        <button
          className={`icon toggle-help${showHelp ? ' on' : ''}`}
          onClick={() => setShowHelp((h) => !h)}
          aria-pressed={showHelp}
          title="Afficher l'aide sous chaque réglage (touche H). Raccourcis : touche ?"
        >
          Aide
        </button>
        <button onClick={() => setMachineOpen(true)} title="Profil machine : zone utile, servo, vitesses">
          {profile?.name ?? 'Machine…'}
        </button>
        <div className={`busy-bar${busy ? ' on' : ''}`} aria-hidden="true" />
      </header>

      <input
        ref={fileInput}
        type="file"
        hidden
        accept={ACCEPT}
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) void importFrom(() => api.importFile(file, profileId))
          e.target.value = ''
        }}
      />
      {shortcutsOpen && <Shortcuts steps={steps.map((s) => s.label)} onClose={() => setShortcutsOpen(false)} />}
      {toast && (
        <div className="toast" key={toast.id} role="status">
          {toast.text}
        </div>
      )}

      {machineOpen && (
        <div className="modal-backdrop" onClick={() => setMachineOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="row modal-head">
              <h2>Profil machine</h2>
              <button onClick={() => setMachineOpen(false)}>Fermer</button>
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
          </div>
        </div>
      )}

      <Group orientation="horizontal" className="workspace" id="og-main" {...mainLayout}>
        <Panel id="side" defaultSize={340} minSize={220} maxSize="60%">
          <aside className="sidebar">
            {current === 'entry' && (
              <section>
                <h2>Entrée</h2>
                <label className="file-button">
                  Importer une image, un SVG ou un G-code
                  <input
                    type="file"
                    accept={ACCEPT}
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      if (file) void importFrom(() => api.importFile(file, profileId))
                      e.target.value = ''
                    }}
                  />
                </label>
                <p className="muted small">
                  ou glisser-déposer le fichier dans la fenêtre. Images : PNG, JPG, WebP, BMP, TIFF. Un fichier .py ouvre
                  l'atelier génératif.
                </p>
                {doc && (
                  <p className="small">
                    <strong>{doc.name}</strong> ·{' '}
                    {doc.kind === 'image' && doc.size
                      ? `image ${doc.size[0]} × ${doc.size[1]} px`
                      : `${doc.kind === 'svg' ? 'SVG' : 'G-code'} · ${doc.layers} calque${doc.layers > 1 ? 's' : ''}`}
                  </p>
                )}
                <h3>Projets</h3>
                <ProjectList projects={projects} onOpen={openProject} />
              </section>
            )}

            {current === 'sketches' && (
              <section>
                <h2>Sketches</h2>
                <SketchGallery files={sketchFiles} onOpen={openSketch} onCreate={createSketch} />
              </section>
            )}

            {current === 'sketch' && (
              <section>
                <h2>Sketch</h2>
                <SketchPanel
                  info={sketchInfo}
                  values={sketch}
                  onChange={setSketch}
                  onImage={setSketchImage}
                  editorOpen={codeOpen}
                  name={doc?.name ?? ''}
                  composition={composition}
                  onComposition={setComposition}
                  catalogue={catalogue}
                />
              </section>
            )}

            {current === 'image' && (
              <section>
                <h2>Image</h2>
                <ImageSettings image={image} setImage={setImage} setImg={setImg} />
              </section>
            )}

            {current === 'traces' && (
              <>
                <section>
                  <h2>Préréglages</h2>
                  <PresetPanel presets={presets} onApply={applyPreset} onSave={savePreset} onDelete={deletePreset} />
                </section>
                <section>
                  <h2>Calques et techniques</h2>
                  <LayersEditor
                    layers={layers}
                    onChange={setLayers}
                    generators={generators}
                    mmPerPx={mmPerPx}
                    onSeparate={separateColors}
                  />
                </section>
              </>
            )}

            {current === 'cleanup' && (
              <>
                <section>
                  <h2>Nettoyage</h2>
                  <CleanupSettings cleanup={cleanup} set={set} />
                </section>
                <section>
                  <h2>Objectif de levées</h2>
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
              </>
            )}

            {current === 'placement' && (
              <section>
                <h2>Placement</h2>
                <PlacementSettings
                  cleanup={cleanup}
                  set={set}
                  bounds={result?.bounds ?? null}
                  profile={profile}
                  shiftBy={shiftBy}
                />
              </section>
            )}

            {current === 'export' && (
              <>
                <section>
                  <h2>Export</h2>
                  <ExportSettings
                    split={split}
                    setSplit={setSplit}
                    doc={doc}
                    doExport={doExport}
                    exportMsg={exportMsg}
                    refused={refused}
                  />
                </section>
                <section>
                  <h2>Projet</h2>
                  <ProjectPanel
                    name={projectName}
                    onName={setProjectName}
                    onSave={saveProject}
                    canSave={result !== null}
                    message={projectMsg}
                    projects={projects}
                    onOpen={openProject}
                  />
                </section>
                <section>
                  <h2>Carnet</h2>
                  <NotebookPanel
                    entries={entries}
                    onEntries={setEntries}
                    onApply={(e) => applySettings(e.settings)}
                    onError={setError}
                  />
                </section>
              </>
            )}
            {doc && ['traces', 'sketch', 'image', 'cleanup'].includes(current) && (
              <section>
                <h2>Variantes</h2>
                <VariantsPanel
                  key={doc.doc_id}
                  look={{ cleanup, image, layers, sketch, composition }}
                  presets={presets}
                  generators={generators}
                  sketchParams={doc.kind === 'sketch' ? (sketchInfo?.params ?? []) : null}
                  hasImage={doc.kind === 'image' || Boolean(sketchInfo?.has_image)}
                  hasLayers={doc.kind === 'image'}
                  preferGroup={
                    current === 'image' ? 'Image' : current === 'cleanup' ? 'Nettoyage' : current === 'sketch' ? 'Sketch' : ''
                  }
                  onShow={setVariants}
                />
              </section>
            )}
          </aside>
        </Panel>
        <Separator className="resize-handle vertical" />
        <Panel id="work" minSize="30%">
          <main>
            {error && !(codeOpen && doc?.kind === 'sketch' && error.startsWith('Sketch')) && (
              <div className="error" role="alert">
                {error}
                <button className="icon" onClick={() => setError(null)} title="Fermer">
                  ✕
                </button>
              </div>
            )}
            {!result && (
              <div className="empty">
                {busy ? (
                  <div className="computing">
                    <span className="spinner" />
                    <div className="computing-text">
                      <strong>{progress ? progress.stage : 'Calcul en cours'}</strong>
                      <span className="muted small">
                        {progress
                          ? `${progress.fraction !== null ? `${Math.round(progress.fraction * 100)} % · ` : ''}${progress.elapsed.toFixed(0)} s`
                          : 'premier calcul du document'}
                      </span>
                      <ProgressBar fraction={progress?.fraction} label="Calcul" />
                    </div>
                  </div>
                ) : mode === 'file' ? (
                  <>
                    <label className="dropzone">
                      <svg viewBox="0 0 48 48" aria-hidden="true">
                        <path
                          d="M10 34c5-14 10-20 15-15s4 10 13-6"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2.5"
                          strokeLinecap="round"
                        />
                        <path d="M24 44V30m0 0-5 5m5-5 5 5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" opacity="0.5" />
                      </svg>
                      <strong>Déposez une image, un SVG ou un G-code</strong>
                      <span>ou cliquez pour choisir un fichier · PNG, JPG, WebP, BMP, TIFF</span>
                      <input
                        type="file"
                        accept={ACCEPT}
                        onChange={(e) => {
                          const file = e.target.files?.[0]
                          if (file) void importFrom(() => api.importFile(file, profileId))
                          e.target.value = ''
                        }}
                      />
                    </label>
                    <RecentProjects projects={projects} onOpen={openProject} />
                  </>
                ) : (
                  <>
                    <p>Choisissez un sketch, ou créez une feuille vide dans le panneau de gauche.</p>
                    <SketchCards files={sketchFiles} onOpen={openSketch} />
                  </>
                )}
              </div>
            )}
            {doc && variants && (
              <VariantsGrid
                docId={doc.doc_id}
                profileId={profileId}
                variants={variants}
                onAdopt={adoptVariant}
                onClose={() => setVariants(null)}
              />
            )}
            {result && !variants && (
              <>
            <div className="toolbar">
              {doc?.kind === 'sketch' && (
                <>
                  <Chip
                    label="Code"
                    hint="Éditer le code du sketch ici, à côté du dessin (touche E)"
                    on={codeOpen}
                    onChange={setCodeOpen}
                  />
                  <span className="sep" />
                </>
              )}
              {result.layers.length > 1 &&
                result.layers.map((l, i) => (
                  <Chip
                    key={l.id}
                    label={l.name}
                    dot={l.color ?? LAYER_COLORS[i % LAYER_COLORS.length]}
                    on={preview.visible[l.id] !== false}
                    onChange={(v) => setPreview((p) => ({ ...p, visible: { ...p.visible, [l.id]: v } }))}
                    hint={
                      'Afficher ou masquer ce calque' +
                      (l.servo != null ? ` · stylo baissé M3 S${l.servo}` : '') +
                      (l.feed != null ? ` · vitesse ${l.feed} mm/min` : '')
                    }
                  />
                ))}
              {result.layers.length > 1 && <span className="sep" />}
              <Chip label="Trajets à vide" dot="rgb(0, 120, 255)" hint="Déplacements stylo levé, en pointillés bleus, dans l'ordre de tracé" on={preview.showTravel} onChange={(v) => setPreview((p) => ({ ...p, showTravel: v }))} />
              <Chip label={`Tracés < ${SMALL_LINE_MM} mm`} dot="rgb(230, 0, 60)" hint="Petits tracés surlignés en rouge : ce sont eux qui multiplient les levées" on={preview.showSmall} onChange={(v) => setPreview((p) => ({ ...p, showSmall: v }))} />
              <Chip label="Changements" dot="rgb(255, 140, 0)" hint="En orange, ce qui a été supprimé (longueur minimale, superpositions) ; en vert, les tracés obtenus en en reliant plusieurs (regroupement, fusion), dans la vue par étape" on={preview.showRemoved} onChange={(v) => setPreview((p) => ({ ...p, showRemoved: v }))} />
              {result.image && (
                <Chip
                  label="Originale"
                  hint="PRE-6 : montre l'image importée au lieu de l'image traitée"
                  on={preview.originalImage}
                  onChange={(v) => setPreview((p) => ({ ...p, originalImage: v }))}
                />
              )}
              {result.image && (
                <label className="opacity" title="Transparence de l'image source sous les tracés">
                  Image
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
              <NumberField label="Trait" unit="mm" step={0.05} max={3} slider={false} hint="Largeur du trait dans l'aperçu : mettez celle de votre stylo pour juger la densité" value={preview.penWidth} onChange={(v) => setPreview((p) => ({ ...p, penWidth: v }))} />
              <span className="spacer" />
              <button className="icon" onClick={() => setFullscreen(true)} title="APE-9 : aperçu en plein écran (F, Échap pour revenir)" aria-label="Plein écran">
                <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
                  <path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
              <button
                disabled={!doc || busy}
                onClick={() => {
                  if (!doc) return
                  setInstant({ docId: doc.doc_id, cleanup, image, layers, result })
                  notify('Instantané gardé : il s’affiche à gauche du réglage en cours')
                }}
                title="APE-5 : garde ce réglage et son résultat pour les comparer côte à côte au réglage en cours"
              >
                Instantané
              </button>
              {shot && (
                <>
                  <Chip label="Comparer" hint="Instantané à gauche, réglage en cours à droite" on={compare} onChange={setCompare} />
                  <button onClick={() => applySettings(shot)} title="Revient aux réglages de l'instantané (Ctrl+Z pour annuler)">
                    Reprendre
                  </button>
                  <button className="icon danger" onClick={() => setInstant(null)} title="Oublier l'instantané">
                    ✕
                  </button>
                </>
              )}
            </div>
                <Group orientation="vertical" className="work-split" id="og-work" {...workLayout}>
                  <Panel id="preview" minSize={150}>
                    {doc?.kind === 'sketch' && codeOpen ? (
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
                  </Panel>
                  <Separator className="resize-handle horizontal" />
                  <Panel id="stats" defaultSize={240} minSize={40} collapsible collapsedSize={0}>
                    <div className="bottom">
                      <Kpis
                        before={result.before.total}
                        after={result.after.total}
                        alert={smallAlert}
                        onAlert={setSmallAlert}
                      />
                      <div>
                        <StepsTable
                          steps={result.steps}
                          shown={viewStep === 'image' ? 'image' : result.step}
                          hasImage={result.image !== null}
                          onShow={(id) => setViewStep(id === 'result' ? null : id)}
                        />
                        <details className="more">
                          <summary>Toutes les statistiques{result.after.layers.length > 1 ? ', par calque' : ''}</summary>
                          <StatsTable
                            before={result.before}
                            after={result.after}
                            alert={smallAlert}
                            feed={profile?.feed ?? 1500}
                            pens={Object.fromEntries(result.layers.map((l) => [l.id, l]))}
                          />
                        </details>
                      </div>
                      <Histogram before={result.before.lengths} after={result.after.lengths} minLength={cleanup.min_length} />
                    </div>
                  </Panel>
                </Group>
              </>
            )}
          </main>
        </Panel>
      </Group>
    </div>
  )
}
