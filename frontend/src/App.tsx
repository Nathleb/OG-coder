import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  DEFAULT_CLEANUP,
  exportFile,
  type CleanupParams,
  type ExportRefused,
  type ImportResult,
  type LiftTargetResult,
  type MachineProfile,
  type ProcessResult,
  type Stats,
} from './api'
import { Histogram } from './Histogram'
import { LAYER_COLORS, SMALL_LINE_MM } from './geometry'
import { Preview, type PreviewOptions } from './Preview'

const ACCEPT = '.svg,.gcode,.nc,.ngc,.gc,.tap,.txt'

function mm(v: number): string {
  return v >= 1000 ? `${(v / 1000).toFixed(2)} m` : `${v.toFixed(0)} mm`
}

function duration(s: number): string {
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return h ? `${h} h ${m.toString().padStart(2, '0')}` : `${m} min`
}

function NumberField(props: {
  label: string
  value: number
  onChange: (v: number) => void
  step?: number
  min?: number
  max?: number
  unit?: string
  hint?: string
}) {
  return (
    <label className="field" title={props.hint}>
      <span>{props.label}</span>
      <span className="input-unit">
        <input
          type="number"
          value={props.value}
          step={props.step ?? 0.1}
          min={props.min ?? 0}
          max={props.max}
          onChange={(e) => {
            const v = e.target.valueAsNumber
            if (!Number.isNaN(v)) props.onChange(v)
          }}
        />
        {props.unit && <small>{props.unit}</small>}
      </span>
    </label>
  )
}

function Check(props: { label: string; checked: boolean; onChange: (v: boolean) => void; hint?: string }) {
  return (
    <label className="check" title={props.hint}>
      <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} />
      {props.label}
    </label>
  )
}

function StatsTable({ before, after, alert }: { before: Stats; after: Stats; alert: number }) {
  const rows: [string, (s: Stats['total']) => string, boolean?][] = [
    ['Tracés et levées', (s) => s.lifts.toString()],
    [`Tracés < ${SMALL_LINE_MM} mm`, (s) => s.small.toString(), true],
    ['Longueur tracée', (s) => mm(s.draw_length)],
    ['Longueur à vide', (s) => mm(s.travel_length)],
    ['Durée estimée', (s) => duration(s.duration)],
    ['Tracés hors feuille', (s) => s.out_of_sheet.toString()],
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

export default function App() {
  const [profiles, setProfiles] = useState<MachineProfile[]>([])
  const [profileId, setProfileId] = useState<string>('')
  const [editProfile, setEditProfile] = useState<MachineProfile | null>(null)
  const [doc, setDoc] = useState<ImportResult | null>(null)
  const [cleanup, setCleanup] = useState<CleanupParams>(DEFAULT_CLEANUP)
  const [result, setResult] = useState<ProcessResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const [smallAlert, setSmallAlert] = useState(100)
  const [preview, setPreview] = useState<PreviewOptions>({
    visible: {},
    penWidth: 0.3,
    showTravel: false,
    showSmall: true,
    showRemoved: true,
  })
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

  useEffect(() => {
    api
      .profiles()
      .then((p) => {
        setProfiles(p)
        setProfileId(p[0]?.id ?? '')
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  const profile = profiles.find((p) => p.id === profileId)

  // Every change of a setting recomputes the cleanup, debounced, cancelling the previous call.
  useEffect(() => {
    if (!doc || !profileId) return
    const timer = setTimeout(() => {
      abort.current?.abort()
      const ctrl = new AbortController()
      abort.current = ctrl
      setBusy(true)
      api
        .process(doc.doc_id, profileId, cleanup, ctrl.signal)
        .then((r) => {
          setResult(r)
          setError(null)
          setRefused(null)
        })
        .catch((e: Error) => {
          if (e.name !== 'AbortError') setError(e.message)
        })
        .finally(() => {
          if (abort.current === ctrl) setBusy(false)
        })
    }, 200)
    return () => clearTimeout(timer)
  }, [doc, profileId, cleanup])

  const importFile = useCallback(
    async (file: File) => {
      setError(null)
      setLift(null)
      setResult(null)
      setExportMsg(null)
      try {
        const res = await api.importFile(file, profileId)
        const sheet = profile ?? { width: 300, height: 210 }
        const b = res.bounds
        const outside = b !== null && (b[0] < 0 || b[1] < 0 || b[2] > sheet.width || b[3] > sheet.height)
        setCleanup((c) => ({ ...c, fit: res.kind === 'svg' && outside }))
        setPreview((p) => ({ ...p, visible: {} }))
        setDoc(res)
      } catch (e) {
        setError((e as Error).message)
      }
    },
    [profileId, profile],
  )

  const runLiftTarget = async () => {
    if (!doc) return
    setLiftBusy(true)
    try {
      setLift(await api.liftTarget(doc.doc_id, profileId, cleanup, target))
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
      profile_id: profileId,
      cleanup,
      split_layers: split,
    })
    if (out.ok) setExportMsg(kind === 'gcode' ? 'G-code validé et téléchargé.' : 'SVG téléchargé.')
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
        if (file) void importFile(file)
      }}
    >
      <aside className="sidebar">
        <header>
          <h1>OG-coder</h1>
        </header>

        <section>
          <h2>Entrée</h2>
          <label className="file-button">
            Importer un SVG ou un G-code
            <input
              type="file"
              accept={ACCEPT}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) void importFile(file)
                e.target.value = ''
              }}
            />
          </label>
          <p className="muted small">ou glisser-déposer le fichier dans la fenêtre</p>
          {doc && (
            <p className="small">
              <strong>{doc.name}</strong> · {doc.kind === 'svg' ? 'SVG' : 'G-code'} · {doc.layers}{' '}
              calque{doc.layers > 1 ? 's' : ''}
            </p>
          )}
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
          <h2>Placement</h2>
          <Check label="Ajuster à la feuille, centré" checked={cleanup.fit} onChange={set('fit')} />
          {cleanup.fit && <NumberField label="Marge" unit="mm" step={1} value={cleanup.margin} onChange={set('margin')} />}
          <NumberField label="Taille" unit="%" step={5} min={1} value={cleanup.scale} onChange={set('scale')} hint="PLA-1 : autour du centre du dessin" />
          <NumberField label="Décalage X (→)" unit="mm" step={1} min={-1000} value={cleanup.offset_x} onChange={set('offset_x')} />
          <NumberField label="Décalage Y (↑)" unit="mm" step={1} min={-1000} value={cleanup.offset_y} onChange={set('offset_y')} />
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
            hint="NET-7 : relie en un seul trait les tracés dont les extrémités sont plus proches que cette distance"
          />
          <NumberField
            label="Longueur minimale"
            unit="mm"
            step={0.1}
            value={cleanup.min_length}
            onChange={set('min_length')}
            hint="NET-2 : supprime les tracés plus courts"
          />
          <NumberField label="Lissage" unit="passes" step={1} max={5} value={cleanup.smooth} onChange={set('smooth')} hint="NET-3 : arrondit les angles. Une simplification d'au moins 0,02 mm suit, pour ne pas multiplier les points." />
          <NumberField label="Simplification" unit="mm" step={0.01} value={cleanup.simplify} onChange={set('simplify')} hint="NET-3 : tolérance de simplification" />
          <NumberField
            label="Superpositions"
            unit="mm"
            step={0.05}
            value={cleanup.overlap_tolerance}
            onChange={set('overlap_tolerance')}
            hint="NET-4 : retire les parties de tracé qui repassent à moins de cette distance d'un tracé déjà dessiné. 0 désactive."
          />
        </section>

        <section>
          <h2>Optimisation</h2>
          <NumberField label="Fusion (linemerge)" unit="mm" step={0.01} value={cleanup.merge_tolerance} onChange={set('merge_tolerance')} hint="OPT-1" />
          <Check label="Ordonner les tracés (linesort)" checked={cleanup.sort} onChange={set('sort')} hint="OPT-2" />
          <Check label="Départ des boucles au plus près (reloop)" checked={cleanup.reloop} onChange={set('reloop')} hint="OPT-3" />
        </section>

        <section>
          <h2>Objectif de levées</h2>
          <div className="row">
            <NumberField label="Levées max" step={50} value={target} onChange={setTarget} />
            <button disabled={!doc || liftBusy} onClick={runLiftTarget}>
              {liftBusy ? 'Calcul…' : 'Proposer'}
            </button>
          </div>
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
          <Check label="Un fichier par calque" checked={split} onChange={setSplit} />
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
      </aside>

      <main>
        {error && <div className="error">{error}</div>}
        {!result && (
          <div className="empty">
            <p>Importez un SVG ou un G-code pour voir ses tracés.</p>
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
                  hint={`Couleur ${LAYER_COLORS[i % LAYER_COLORS.length]}`}
                />
              ))}
              <span className="sep" />
              <Check label="Trajets à vide" checked={preview.showTravel} onChange={(v) => setPreview((p) => ({ ...p, showTravel: v }))} />
              <Check label={`Tracés < ${SMALL_LINE_MM} mm`} checked={preview.showSmall} onChange={(v) => setPreview((p) => ({ ...p, showSmall: v }))} />
              <Check label="Supprimés" checked={preview.showRemoved} onChange={(v) => setPreview((p) => ({ ...p, showRemoved: v }))} />
              <NumberField label="Trait" unit="mm" step={0.05} value={preview.penWidth} onChange={(v) => setPreview((p) => ({ ...p, penWidth: v }))} />
              {busy && <span className="muted">calcul…</span>}
            </div>
            <Preview result={result} options={preview} onMove={shiftBy} />
            <div className="bottom">
              <div>
                <div className={`small-counter${result.after.total.small > smallAlert ? ' alert' : ''}`}>
                  <strong>{result.after.total.small}</strong> tracés de moins de {SMALL_LINE_MM} mm
                  <NumberField label="alerte au-delà de" step={10} value={smallAlert} onChange={setSmallAlert} />
                </div>
                <StatsTable before={result.before} after={result.after} alert={smallAlert} />
              </div>
              <Histogram before={result.before.lengths} after={result.after.lengths} minLength={cleanup.min_length} />
            </div>
          </>
        )}
      </main>
    </div>
  )
}
