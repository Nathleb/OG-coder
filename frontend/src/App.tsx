import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  api,
  DEFAULT_CLEANUP,
  DEFAULT_IMAGE,
  exportFile,
  notebook,
  sketches,
  type CleanupParams,
  type ParamValue,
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
  type StepSummary,
  type ExportRefused,
  type ImportResult,
  type LiftTargetResult,
  type MachineProfile,
  type ProcessResult,
  type Stats,
} from './api'
import { Check, NumberField } from './fields'
import { Histogram } from './Histogram'
import { defaults, newLayer } from './layerDefaults'
import { LayersEditor } from './layers'
import { NotebookPanel } from './notebook'
import { SketchGallery, SketchPanel } from './sketches'
import { duration, LAYER_COLORS, SMALL_LINE_MM } from './geometry'
import { Preview, type PreviewOptions } from './Preview'
import { PresetPanel, ProjectPanel, RecentProjects } from './projects'
import { captureThumbnail } from './thumbnail'
import { useHistory } from './useHistory'

const ACCEPT = '.svg,.gcode,.nc,.ngc,.gc,.tap,.txt,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff'

function mm(v: number): string {
  return v >= 1000 ? `${(v / 1000).toFixed(2)} m` : `${v.toFixed(0)} mm`
}

function StatsTable({ before, after, alert, feed }: { before: Stats; after: Stats; alert: number; feed: number }) {
  // G1 moves the controller must take in per second while drawing: high values strain the link
  const rate = (s: Stats['total']) => (s.draw_length > 0 ? s.segments / (s.draw_length / (feed / 60)) : 0)
  const rows: [string, (s: Stats['total']) => string, boolean?][] = [
    ['Tracés et levées', (s) => s.lifts.toString()],
    [`Tracés < ${SMALL_LINE_MM} mm`, (s) => s.small.toString(), true],
    ['Longueur tracée', (s) => mm(s.draw_length)],
    ['Longueur à vide', (s) => mm(s.travel_length)],
    ['Durée estimée', (s) => duration(s.duration)],
    ['Tracés hors feuille', (s) => s.out_of_sheet.toString()],
    ['Lignes G-code', (s) => s.gcode_lines.toLocaleString('fr-FR')],
    ['Segments G1 par seconde', (s) => Math.round(rate(s)).toString()],
  ]
  const multi = after.layers.length > 1
  return (
    <table className="stats">
      <thead>
        <tr>
          <th />
          <th>Avant</th>
          <th>Après</th>
          {multi && after.layers.map((l) => <th key={l.id}>{l.name}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, f, isSmall]) => (
          <tr key={label}>
            <th>{label}</th>
            <td>{f(before.total)}</td>
            <td
              className={
                (isSmall && after.total.small > alert) ||
                (label.startsWith('Tracés hors') && after.total.out_of_sheet > 0)
                  ? 'alert'
                  : ''
              }
            >
              {f(after.total)}
            </td>
            {multi && after.layers.map((l) => <td key={l.id}>{f(l)}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Drawing extent on the sheet (PLA-3), with a shortcut to bring it back inside. */
function Placement(props: {
  bounds: [number, number, number, number]
  width: number
  height: number
  onShift: (dx: number, dy: number) => void
}) {
  const [x0, y0, x1, y1] = props.bounds
  const { width: w, height: h } = props
  const outside = x0 < 0 || y0 < 0 || x1 > w || y1 > h
  const fits = x1 - x0 <= w && y1 - y0 <= h
  // round away from zero to 0.01 mm, so the rounded shift still lands inside the sheet
  const up = (v: number) => (Math.sign(v) * Math.ceil(Math.abs(v) * 100)) / 100
  const into = (lo: number, hi: number, max: number) => up(lo < 0 ? -lo : hi > max ? max - hi : 0)
  return (
    <div className={`small placement${outside ? ' alert' : ''}`}>
      <p>
        X {x0.toFixed(1)} à {x1.toFixed(1)} mm · Y {y0.toFixed(1)} à {y1.toFixed(1)} mm
        {outside && ' · hors de la feuille'}
      </p>
      {outside && fits && (
        <button onClick={() => props.onShift(into(x0, x1, w), into(y0, y1, h))}>Ramener dans la feuille</button>
      )}
      {outside && !fits && <p>Le dessin est plus grand que la feuille : réduisez la taille ou ajustez à la feuille.</p>}
    </div>
  )
}

/** One row per pipeline step, with what it changed; a click shows that step (APE-7). */
function StepsTable(props: {
  steps: StepSummary[]
  shown: string
  hasImage: boolean
  onShow: (id: string) => void
}) {
  return (
    <table className="steps">
      <caption>Étapes : cliquez pour afficher la sortie d'une étape</caption>
      <thead>
        <tr>
          <th>Étape</th>
          <th>Tracés</th>
          <th>&lt; {SMALL_LINE_MM} mm</th>
          <th>Longueur</th>
          <th>Changement</th>
        </tr>
      </thead>
      <tbody>
        {props.hasImage && (
          <tr className={props.shown === 'image' ? 'shown' : ''} onClick={() => props.onShow('image')}>
            <th>Image pré-traitée</th>
            <td colSpan={4} className="muted">
              niveaux de gris après les réglages d'image
            </td>
          </tr>
        )}
        {props.steps.map((st, i) => {
          const prev = props.steps[i - 1]
          const delta = prev ? st.traces - prev.traces : 0
          return (
            <tr key={st.id} className={props.shown === st.id ? 'shown' : ''} onClick={() => props.onShow(st.id)}>
              <th>{st.label}</th>
              <td>{st.traces}</td>
              <td>{st.small}</td>
              <td>{mm(st.draw_length)}</td>
              <td>
                {st.removed > 0 && <span className="removed-text">−{st.removed} supprimés </span>}
                {st.joined > 0 && <span className="joined-text">{st.joined} reliés </span>}
                {prev && delta !== 0 && <span className="muted">({delta > 0 ? '+' : ''}{delta})</span>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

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
  const [sketch, setSketch] = useState<Record<string, ParamValue>>({ seed: 1 }) // GNR-3
  // APE-5: settings and result kept to compare with the current ones
  const [instant, setInstant] = useState<{
    docId: string
    cleanup: CleanupParams
    image: ImageParams
    layers: LayerSettings[]
    result: ProcessResult
  } | null>(null)
  const [compare, setCompare] = useState(true)

  const snapshot = useMemo(() => ({ cleanup, image, layers, sketch }), [cleanup, image, layers, sketch])
  const restore = useCallback((snap: typeof snapshot) => {
    setCleanup(snap.cleanup)
    setImage(snap.image)
    setLayers(snap.layers)
    setSketch(snap.sketch)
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

  const profile = profiles.find((p) => p.id === profileId)
  const timing = useMemo(
    () => (profile ? { feed: profile.feed, travel: profile.travel_speed, dwell: profile.servo_dwell } : undefined),
    [profile],
  )
  const shot = instant && instant.docId === doc?.doc_id ? instant : null
  const stem = (doc?.name ?? 'dessin').replace(/\.[^.]+$/, '') // EXP-4: PNG file name
  const settings: Settings = { profile_id: profileId, cleanup, image, layers, sketch }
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
          { profile_id: profileId, cleanup, image, layers, sketch },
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
  }, [doc, profileId, cleanup, image, layers, sketch, sketchVersion, viewStep])

  // GNR-2: follow the sketch file; a new version reloads its parameters and recomputes
  useEffect(() => {
    if (doc?.kind !== 'sketch') return
    let stop = false
    const poll = () =>
      sketches
        .info(doc.doc_id)
        .then((info) => !stop && setSketchInfo((old) => (old && old.version === info.version ? old : info)))
        .catch(() => undefined)
    void poll()
    const timer = setInterval(poll, 1000)
    return () => {
      stop = true
      clearInterval(timer)
    }
  }, [doc])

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
    async (load: () => Promise<ImportResult>) => {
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
        setViewStep(null)
        setProjectName(res.name.replace(/\.[^.]+$/, ''))
        setProjectMsg(null)
        setSketch({ seed: 1 })
        setSketchInfo(null)
        resetHistory()
        setDoc(res)
        if (res.kind === 'sketch') sketches.list().then(setSketchFiles).catch(() => undefined)
      } catch (e) {
        setError((e as Error).message)
      }
    },
    [profile, resetHistory],
  )

  const openSketch = (name: string) => void importFrom(() => sketches.open(name))
  const createSketch = (name: string) => void importFrom(() => sketches.create(name))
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
      setSketchInfo(null)
      setPreview((p) => ({ ...p, visible: {} }))
      setViewStep(null)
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

  return (
    <div
      className={`app${dragging ? ' dragging' : ''}`}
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
      <aside className="sidebar">
        <header>
          <div className="row title-row">
            <h1>OG-coder</h1>
            <span className="undo">
              <button disabled={!history.canUndo} onClick={history.undo} title="Annuler le dernier réglage (Ctrl+Z)">
                ↶
              </button>
              <button disabled={!history.canRedo} onClick={history.redo} title="Rétablir (Ctrl+Y)">
                ↷
              </button>
            </span>
          </div>
        </header>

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
          <p className="muted small">ou glisser-déposer le fichier dans la fenêtre. Images : PNG, JPG, WebP, BMP, TIFF.</p>
          {doc && (
            <p className="small">
              <strong>{doc.name}</strong> ·{' '}
              {doc.kind === 'image' && doc.size
                ? `image ${doc.size[0]} × ${doc.size[1]} px`
                : doc.kind === 'sketch'
                  ? 'sketch'
                  : `${doc.kind === 'svg' ? 'SVG' : 'G-code'} · ${doc.layers} calque${doc.layers > 1 ? 's' : ''}`}
            </p>
          )}
        </section>

        {doc && (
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
        )}

        <section>
          <h2>Préréglages</h2>
          <PresetPanel presets={presets} onApply={applyPreset} onSave={savePreset} onDelete={deletePreset} />
        </section>

        <section>
          <h2>Profil machine</h2>
          <div className="row">
            <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <button onClick={() => profile && setEditProfile({ ...profile })}>Modifier</button>
          </div>
          {editProfile && (
            <div className="profile-editor">
              <label className="field">
                <span>Identifiant</span>
                <input
                  value={editProfile.id}
                  onChange={(e) => setEditProfile({ ...editProfile, id: e.target.value })}
                />
              </label>
              <label className="field">
                <span>Nom</span>
                <input
                  value={editProfile.name}
                  onChange={(e) => setEditProfile({ ...editProfile, name: e.target.value })}
                />
              </label>
              <NumberField label="Zone utile X" unit="mm" step={1} value={editProfile.width} onChange={(v) => setEditProfile({ ...editProfile, width: v })} />
              <NumberField label="Zone utile Y" unit="mm" step={1} value={editProfile.height} onChange={(v) => setEditProfile({ ...editProfile, height: v })} />
              <label className="field">
                <span>Stylo baissé</span>
                <input value={editProfile.pen_down} onChange={(e) => setEditProfile({ ...editProfile, pen_down: e.target.value })} />
              </label>
              <label className="field">
                <span>Stylo levé</span>
                <input value={editProfile.pen_up} onChange={(e) => setEditProfile({ ...editProfile, pen_up: e.target.value })} />
              </label>
              <NumberField label="Temporisation servo" unit="s" step={0.05} value={editProfile.servo_dwell} onChange={(v) => setEditProfile({ ...editProfile, servo_dwell: v })} />
              <NumberField label="Vitesse de tracé" unit="mm/min" step={100} value={editProfile.feed} onChange={(v) => setEditProfile({ ...editProfile, feed: v })} />
              <NumberField label="Vitesse à vide ($110)" unit="mm/min" step={100} value={editProfile.travel_speed} onChange={(v) => setEditProfile({ ...editProfile, travel_speed: v })} />
              <p className="muted small">Un nouvel identifiant crée un nouveau profil.</p>
              <div className="row">
                <button className="primary" onClick={saveProfile}>
                  Enregistrer
                </button>
                <button onClick={() => setEditProfile(null)}>Annuler</button>
                <button className="danger" onClick={deleteProfile}>
                  Supprimer
                </button>
              </div>
            </div>
          )}
        </section>

        <section>
          <h2>Atelier génératif</h2>
          <SketchGallery files={sketchFiles} onOpen={openSketch} onCreate={createSketch} />
        </section>

        {doc?.kind === 'sketch' && (
          <section>
            <h2>Sketch</h2>
            <SketchPanel info={sketchInfo} values={sketch} onChange={setSketch} onImage={setSketchImage} />
          </section>
        )}

        {(doc?.kind === 'image' || (doc?.kind === 'sketch' && sketchInfo?.has_image)) && (
          <>
            <section>
              <h2>Image</h2>
              <div className="row framing">
                <button
                  onClick={() => setImage((c) => ({ ...c, rotate: (c.rotate + 3) % 4 }))}
                  title="Quart de tour vers la gauche"
                >
                  ↺
                </button>
                <button
                  onClick={() => setImage((c) => ({ ...c, rotate: (c.rotate + 1) % 4 }))}
                  title="Quart de tour vers la droite"
                >
                  ↻
                </button>
                <Check label="Miroir ↔" checked={image.mirror_x} onChange={setImg('mirror_x')} />
                <Check label="Miroir ↕" checked={image.mirror_y} onChange={setImg('mirror_y')} />
              </div>
              <div className="crop">
                <NumberField label="Recadrer à gauche" unit="%" step={1} max={95} value={image.crop_left} onChange={setImg('crop_left')} />
                <NumberField label="à droite" unit="%" step={1} max={95} value={image.crop_right} onChange={setImg('crop_right')} />
                <NumberField label="en haut" unit="%" step={1} max={95} value={image.crop_top} onChange={setImg('crop_top')} />
                <NumberField label="en bas" unit="%" step={1} max={95} value={image.crop_bottom} onChange={setImg('crop_bottom')} />
              </div>
              <p className="help">
                ENT-5 : tourne par quart de tour, retourne en miroir et rogne chaque bord de l'image d'un pourcentage,
                avant tout autre réglage.
              </p>
              <NumberField
                label="Résolution"
                unit="px"
                step={100}
                min={200}
                max={2000}
                value={image.resolution}
                onChange={setImg('resolution')}
                help="Taille du grand côté pour le calcul. Plus elle est haute, plus il y a de détails, mais aussi de bruit et de petits tracés. L'ancienne chaîne agrandissait 04 à 1 500 px."
              />
              <NumberField
                label="Flou"
                unit="px"
                step={0.5}
                max={20}
                value={image.blur}
                onChange={setImg('blur')}
                help="Adoucit l'image avant le seuil : efface le grain et les artefacts JPEG, qui donnent sinon des poussières. 0 : désactivé."
              />
              <NumberField
                label="Luminosité"
                unit="%"
                step={5}
                min={-100}
                max={100}
                value={image.brightness}
                onChange={setImg('brightness')}
                help="Éclaircit (positif) ou assombrit (négatif) toute l'image : moins ou plus d'encre au même seuil."
              />
              <NumberField
                label="Contraste"
                unit="%"
                step={5}
                min={-100}
                max={100}
                value={image.contrast}
                onChange={setImg('contrast')}
                help="Écarte (positif) ou rapproche (négatif) les gris clairs et sombres du gris moyen."
              />
              <NumberField
                label="Gamma"
                step={0.1}
                min={0.1}
                max={5}
                value={image.gamma}
                onChange={setImg('gamma')}
                help="Agit sur les gris moyens seulement : au-dessus de 1 ils s'éclaircissent, en dessous ils s'assombrissent. 1 : sans effet."
              />
              <NumberField
                label="Contraste local"
                step={5}
                max={100}
                value={image.clahe}
                onChange={setImg('clahe')}
                help="PRE-2 (CLAHE) : relève le contraste zone par zone, pour une image terne ou mal éclairée. Plus la valeur est haute, plus l'effet est fort. 0 : désactivé."
              />
              <Check
                label="Inverser"
                checked={image.invert}
                onChange={setImg('invert')}
                help="Échange le clair et le sombre, pour un dessin blanc sur fond noir."
              />
            </section>

            {doc?.kind === 'image' && (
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
            )}
          </>
        )}

        <section>
          <h2>Placement</h2>
          <Check
            label="Ajuster à la feuille, centré"
            checked={cleanup.fit}
            onChange={set('fit')}
            help="Agrandit ou réduit le dessin pour qu'il remplisse la feuille, marge comprise, et le centre. Les réglages ci-dessous s'appliquent ensuite."
          />
          {cleanup.fit && <NumberField label="Marge" unit="mm" step={1} value={cleanup.margin} onChange={set('margin')} help="Espace laissé blanc sur chaque bord de la feuille quand le dessin est ajusté." />}
          <NumberField label="Taille" unit="%" step={5} min={1} value={cleanup.scale} onChange={set('scale')} help="Agrandit ou réduit le dessin autour de son centre. 100 % garde la taille actuelle." />
          <NumberField label="Décalage X (→)" unit="mm" step={1} min={-1000} value={cleanup.offset_x} onChange={set('offset_x')} help="Déplace le dessin vers la droite ; une valeur négative le déplace vers la gauche." />
          <NumberField label="Décalage Y (↑)" unit="mm" step={1} min={-1000} value={cleanup.offset_y} onChange={set('offset_y')} help="Déplace le dessin vers le haut de la machine ; une valeur négative le déplace vers le bas." />
          {result?.bounds && profile && (
            <Placement bounds={result.bounds} width={profile.width} height={profile.height} onShift={shiftBy} />
          )}
          <p className="muted small">Dans l'aperçu : « Déplacer le dessin », ou Maj + glisser.</p>
        </section>

        <section>
          <h2>Nettoyage</h2>
          <NumberField
            label="Regroupement"
            unit="mm"
            step={0.05}
            value={cleanup.group_tolerance}
            onChange={set('group_tolerance')}
            help="Relie deux tracés dont les extrémités sont plus proches que cette distance : le stylo trace un petit pont au lieu de se lever. Réduit les levées sans rien supprimer, mais ajoute du trait. 0 : désactivé."
          />
          <NumberField
            label="Longueur minimale"
            unit="mm"
            step={0.1}
            value={cleanup.min_length}
            onChange={set('min_length')}
            help="Supprime les tracés plus courts que cette longueur (poussières, points isolés). Passe après le regroupement : un petit tracé relié à un voisin est gardé. L'histogramme montre combien de tracés tombent sous ce seuil. 0 : désactivé."
          />
          <NumberField label="Lissage" unit="passes" step={1} max={5} value={cleanup.smooth} onChange={set('smooth')} help="Arrondit les angles et les escaliers de pixels. Chaque passe arrondit un peu plus. Une simplification d'au moins 0,02 mm suit, pour ne pas multiplier les points. 0 : désactivé." />
          <NumberField label="Simplification" unit="mm" step={0.01} value={cleanup.simplify} onChange={set('simplify')} help="Retire les points qui s'écartent du tracé de moins de cette distance. Allège le fichier et la machine ; invisible à l'œil jusqu'à 0,05 mm environ. 0 : désactivé." />
          <NumberField
            label="Superpositions"
            unit="mm"
            step={0.05}
            value={cleanup.overlap_tolerance}
            onChange={set('overlap_tolerance')}
            help="Efface les parties d'un tracé qui repassent à moins de cette distance d'un tracé déjà dessiné, pour ne pas charger l'encre deux fois. Peut couper des tracés en morceaux, donc ajouter des levées. Lent sur les gros fichiers. 0 : désactivé."
          />
        </section>

        <section>
          <h2>Optimisation</h2>
          <NumberField label="Fusion (linemerge)" unit="mm" step={0.01} value={cleanup.merge_tolerance} onChange={set('merge_tolerance')} help="Relie les tracés qui se touchent presque, comme le regroupement mais avec une distance minuscule qui ne change pas le dessin. 0 : désactivé." />
          <Check label="Ordonner les tracés (linesort)" checked={cleanup.sort} onChange={set('sort')} help="Après chaque tracé, passe au tracé le plus proche, en le parcourant à l'envers si son autre bout est plus près. Réduit les trajets à vide, pas les levées." />
          <Check label="Départ des boucles au plus près (reloop)" checked={cleanup.reloop} onChange={set('reloop')} help="Pour un contour fermé, commence au point le plus proche du stylo plutôt qu'à son point de départ d'origine." />
        </section>

        <section>
          <h2>Objectif de levées</h2>
          <div className="row">
            <NumberField label="Levées max" step={50} value={target} onChange={setTarget} />
            <button disabled={!doc || liftBusy} onClick={runLiftTarget}>
              {liftBusy ? 'Calcul…' : 'Proposer'}
            </button>
          </div>
          <p className="help">
            Nombre de levées de stylo visé. Pour chaque regroupement, l'app calcule la longueur minimale qui l'atteint, avec
            le trait supprimé (« Perdu ») et le trait ajouté par les ponts (« Ponts »). La ligne en surbrillance change le
            moins le dessin ; « appliquer » reprend ses deux valeurs.
          </p>
          {lift && (
            <div className="lift">
              <p className="small">
                Longueur min <strong>{lift.best.min_length} mm</strong>, regroupement{' '}
                <strong>{lift.best.group_tolerance} mm</strong> : {lift.best.lifts} levées,{' '}
                {lift.best.lost_length.toFixed(0)} mm de trait perdu,{' '}
                {lift.best.added_length.toFixed(0)} mm de ponts ajoutés.
              </p>
              <table className="candidates">
                <thead>
                  <tr>
                    <th title="Longueur minimale, mm">Min</th>
                    <th title="Regroupement, mm">Regr.</th>
                    <th>Levées</th>
                    <th>Perdu</th>
                    <th>Ponts</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {lift.candidates.map((c) => (
                    <tr key={`${c.min_length}-${c.group_tolerance}`} className={
                        lift.best.min_length === c.min_length && lift.best.group_tolerance === c.group_tolerance
                          ? 'best'
                          : ''
                      }>
                      <td>{c.min_length}</td>
                      <td>{c.group_tolerance}</td>
                      <td>{c.lifts}</td>
                      <td>{c.lost_length.toFixed(0)}</td>
                      <td>{c.added_length.toFixed(0)}</td>
                      <td>
                        <button
                          className="link"
                          onClick={() =>
                            setCleanup((p) => ({ ...p, min_length: c.min_length, group_tolerance: c.group_tolerance }))
                          }
                        >
                          appliquer
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="muted small">
                Une ligne par regroupement, longueurs en mm. « Perdu » : trait supprimé. « Ponts » : trait ajouté entre les extrémités reliées.
              </p>
            </div>
          )}
        </section>

        <section>
          <h2>Export</h2>
          <Check
            label="Un fichier par calque"
            checked={split}
            onChange={setSplit}
            help="Un G-code par calque, réunis dans un zip, pour changer de stylo entre deux fichiers."
          />
          <p className="help">
            Le G-code passe par le validateur : s'il sort de la feuille ou s'écarte du profil machine, l'export est refusé et
            rien n'est écrit. Le SVG garde un groupe par calque, relisible par vpype et Inkscape.
          </p>
          <div className="row">
            <button className="primary" disabled={!doc} onClick={() => doExport('gcode')}>
              G-code
            </button>
            <button disabled={!doc} onClick={() => doExport('svg')}>
              SVG
            </button>
          </div>
          {exportMsg && <p className="small ok-text">{exportMsg}</p>}
          {refused && (
            <div className="refused">
              <p>
                <strong>{refused.message}</strong> {refused.total} erreur{refused.total > 1 ? 's' : ''}, rien n'a été écrit.
              </p>
              <ul>
                {refused.issues.slice(0, 8).map((i, k) => (
                  <li key={k}>
                    ligne {i.line} · {i.rule} · {i.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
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
      </aside>

      <main>
        {error && <div className="error">{error}</div>}
        {!result && (
          <div className="empty">
            <RecentProjects projects={projects} onOpen={openProject} />
            <p>
              {busy
                ? `Calcul en cours${progress ? ` : ${progress.stage}, ${progress.elapsed.toFixed(0)} s` : '…'}`
                : 'Importez une image, un SVG ou un G-code pour voir ses tracés.'}
            </p>
          </div>
        )}
        {result && (
          <>
            <div className="toolbar">
              {result.layers.map((l, i) => (
                <Check
                  key={l.id}
                  label={l.name}
                  checked={preview.visible[l.id] !== false}
                  onChange={(v) => setPreview((p) => ({ ...p, visible: { ...p.visible, [l.id]: v } }))}
                  hint={`Couleur ${l.color ?? LAYER_COLORS[i % LAYER_COLORS.length]}`}
                />
              ))}
              <span className="sep" />
              <Check label="Trajets à vide" hint="Déplacements stylo levé, en pointillés bleus, dans l'ordre de tracé" checked={preview.showTravel} onChange={(v) => setPreview((p) => ({ ...p, showTravel: v }))} />
              <Check label={`Tracés < ${SMALL_LINE_MM} mm`} hint="Petits tracés surlignés en rouge : ce sont eux qui multiplient les levées" checked={preview.showSmall} onChange={(v) => setPreview((p) => ({ ...p, showSmall: v }))} />
              <Check label="Changements" hint="En orange, ce qui a été supprimé (longueur minimale, superpositions) ; en vert, les tracés obtenus en en reliant plusieurs (regroupement, fusion), dans la vue par étape" checked={preview.showRemoved} onChange={(v) => setPreview((p) => ({ ...p, showRemoved: v }))} />
              {result.image && (
                <Check
                  label="Originale"
                  hint="PRE-6 : montre l'image importée au lieu de l'image traitée"
                  checked={preview.originalImage}
                  onChange={(v) => setPreview((p) => ({ ...p, originalImage: v }))}
                />
              )}
              {result.image && (
                <label className="field" title="Transparence de l'image source sous les tracés">
                  <span>Image</span>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={preview.imageOpacity}
                    onChange={(e) => setPreview((p) => ({ ...p, imageOpacity: e.target.valueAsNumber }))}
                  />
                </label>
              )}
              <NumberField label="Trait" unit="mm" step={0.05} hint="Largeur du trait dans l'aperçu : mettez celle de votre stylo pour juger la densité" value={preview.penWidth} onChange={(v) => setPreview((p) => ({ ...p, penWidth: v }))} />
              <span className="sep" />
              <button
                disabled={!doc || busy}
                onClick={() => doc && setInstant({ docId: doc.doc_id, cleanup, image, layers, result })}
                title="APE-5 : garde ce réglage et son résultat pour les comparer côte à côte au réglage en cours"
              >
                Instantané
              </button>
              {shot && (
                <>
                  <Check label="Comparer" hint="Instantané à gauche, réglage en cours à droite" checked={compare} onChange={setCompare} />
                  <button onClick={() => applySettings(shot)} title="Revient aux réglages de l'instantané (Ctrl+Z pour annuler)">
                    Reprendre
                  </button>
                  <button className="danger" onClick={() => setInstant(null)} title="Oublier l'instantané">
                    ✕
                  </button>
                </>
              )}
              {busy && (
                <span className="progress">
                  {progress && progress.elapsed > 0.8 ? (
                    <>
                      <span>
                        {progress.stage}
                        {progress.fraction !== null && ` ${Math.round(progress.fraction * 100)} %`} ·{' '}
                        {progress.elapsed.toFixed(0)} s
                      </span>
                      {progress.fraction !== null && <progress value={progress.fraction} max={1} />}
                      <button onClick={cancelCompute}>Annuler</button>
                    </>
                  ) : (
                    <span className="muted">calcul…</span>
                  )}
                </span>
              )}
            </div>
            {shot && compare ? (
              <div className="compare">
                <Preview
                  result={shot.result}
                  options={preview}
                  timing={timing}
                  title={`Instantané · ${shot.result.after.total.lifts} levées · ${duration(shot.result.after.total.duration)}`}
                  role="snapshot"
                  fileName={`${stem}_instantane`}
                />
                <Preview
                  result={result}
                  options={{ ...preview, imageOnly: viewStep === 'image' }}
                  onMove={shiftBy}
                  timing={timing}
                  title={`En cours · ${result.after.total.lifts} levées · ${duration(result.after.total.duration)}`}
                  fileName={stem}
                />
              </div>
            ) : (
              <Preview
                result={result}
                options={{ ...preview, imageOnly: viewStep === 'image' }}
                onMove={shiftBy}
                timing={timing}
                fileName={stem}
              />
            )}
            <div className="bottom">
              <div>
                <div className={`small-counter${result.after.total.small > smallAlert ? ' alert' : ''}`}>
                  <strong>{result.after.total.small}</strong> tracés de moins de {SMALL_LINE_MM} mm
                  <NumberField label="alerte au-delà de" step={10} value={smallAlert} onChange={setSmallAlert} />
                </div>
                <StatsTable before={result.before} after={result.after} alert={smallAlert} feed={profile?.feed ?? 1500} />
                <StepsTable
                  steps={result.steps}
                  shown={viewStep === 'image' ? 'image' : result.step}
                  hasImage={result.image !== null}
                  onShow={(id) => setViewStep(id === 'result' ? null : id)}
                />
              </div>
              <Histogram before={result.before.lengths} after={result.after.lengths} minLength={cleanup.min_length} />
            </div>
          </>
        )}
      </main>
    </div>
  )
}
