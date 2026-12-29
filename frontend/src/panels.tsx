// Settings of each step of the workflow, shown one at a time in the sidebar.
import type { CleanupParams, ImageParams, LiftTargetResult, MachineProfile } from './api'
import { pressureTest } from './api'
import { Check, NumberField } from './fields'
import { fr } from './text'
import { useState } from 'react'

type Setter<T> = <K extends keyof T>(key: K) => (v: T[K]) => void

/** Framing and preprocessing of the image (ENT-5, PRE-1 to PRE-4). */
function cropText(p: ImageParams): string {
  const sides = [
    [p.crop_left, 'à gauche'],
    [p.crop_right, 'à droite'],
    [p.crop_top, 'en haut'],
    [p.crop_bottom, 'en bas'],
  ] as const
  const cut = sides.filter(([v]) => v > 0)
  return cut.length ? `Rogné ${cut.map(([v, side]) => `${fr(v, 1)} % ${side}`).join(', ')}` : 'Image entière'
}

export function ImageSettings({
  image,
  setImage,
  setImg,
  onCrop,
  cropping = false,
}: {
  image: ImageParams
  setImage: (f: (c: ImageParams) => ImageParams) => void
  setImg: Setter<ImageParams>
  onCrop?: () => void // opens the crop editor in the preview area (ENT-5)
  cropping?: boolean
}) {
  return (
    <>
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
        <Check label="Miroir ↔" help="Retourne l’image de gauche à droite." checked={image.mirror_x} onChange={setImg('mirror_x')} />
        <Check label="Miroir ↕" help="Retourne l’image de haut en bas." checked={image.mirror_y} onChange={setImg('mirror_y')} />
      </div>
      {onCrop && (
        <div className="crop-summary">
          <button className={cropping ? 'on' : ''} aria-pressed={cropping} onClick={onCrop}>
            Recadrer dans l'aperçu
          </button>
          <span className="muted small">{cropText(image)}</span>
        </div>
      )}
      <p className="help">
        Tourne par quart de tour et retourne en miroir l'image ; le recadrage se trace à la souris sur l'image entière,
        avant tout autre réglage.
      </p>
      <NumberField
        label="Résolution"
        unit="px"
        step={100}
        integer
        min={200}
        max={2000}
        value={image.resolution}
        onChange={setImg('resolution')}
        help="Taille du grand côté pour le calcul. Plus elle est haute, plus il y a de détails, mais aussi de bruit et de petits tracés."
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
        help="Relève le contraste zone par zone, pour une image terne ou mal éclairée. Plus la valeur est haute, plus l'effet est fort. 0 : désactivé."
      />
      <Check
        label="Inverser"
        checked={image.invert}
        onChange={setImg('invert')}
        help="Échange le clair et le sombre, pour un dessin blanc sur fond noir."
      />

    </>
  )
}

/** Cleanup, in groups by what it does to the lines. */
export function CleanupSettings({ cleanup, set }: { cleanup: CleanupParams; set: Setter<CleanupParams> }) {
  return (
    <>
      <section>
        <h2 data-tip="Enlève les traits inutiles : trop courts, ou repassés deux fois.">Supprimer</h2>
        <NumberField
          label="Longueur minimale"
          unit="mm"
          step={0.1}
          max={5}
          value={cleanup.min_length}
          onChange={set('min_length')}
          help="Supprime les tracés plus courts que cette longueur (poussières, points isolés). Passe après le regroupement : un petit tracé relié à un voisin est gardé. L'histogramme des détails montre combien de tracés tombent sous ce seuil. 0 : désactivé."
        />
        <NumberField
          label="Superpositions"
          unit="mm"
          step={0.05}
          max={1}
          value={cleanup.overlap_tolerance}
          onChange={set('overlap_tolerance')}
          help="Efface les parties d'un tracé qui repassent à moins de cette distance d'un tracé déjà dessiné, pour ne pas charger l'encre deux fois. Peut couper des tracés en morceaux, donc ajouter des levées. Lent sur les gros fichiers. 0 : désactivé."
        />
      </section>
      <section>
        <h2 data-tip="Joint des traits proches pour que le stylo se lève moins.">Relier</h2>
        <NumberField
          label="Regroupement"
          unit="mm"
          step={0.05}
          max={3}
          value={cleanup.group_tolerance}
          onChange={set('group_tolerance')}
          help="Relie deux tracés dont les extrémités sont plus proches que cette distance : le stylo trace un petit pont au lieu de se lever. Réduit les levées sans rien supprimer, mais ajoute du trait. 0 : désactivé."
        />
        <NumberField
          label="Fusion"
          unit="mm"
          step={0.01}
          max={0.5}
          value={cleanup.merge_tolerance}
          onChange={set('merge_tolerance')}
          help="Relie les tracés qui se touchent presque, comme le regroupement mais avec une distance minuscule qui ne change pas le dessin. 0 : désactivé."
        />
      </section>
      <section>
        <h2 data-tip="Adoucit les traits et allège le fichier.">Simplifier</h2>
        <NumberField
          label="Lissage"
          unit="passes"
          step={1}
          integer
          max={5}
          value={cleanup.smooth}
          onChange={set('smooth')}
          help="Arrondit les angles et les escaliers de pixels. Chaque passe arrondit un peu plus. Une simplification d'au moins 0,02 mm suit, pour ne pas multiplier les points. 0 : désactivé."
        />
        <NumberField
          label="Tolérance"
          unit="mm"
          step={0.01}
          max={0.5}
          value={cleanup.simplify}
          onChange={set('simplify')}
          help="Retire les points qui s'écartent du tracé de moins de cette distance. Allège le fichier et la machine ; invisible à l'œil jusqu'à 0,05 mm environ. 0 : désactivé."
        />
      </section>
      <section>
        <h2 data-tip="Dans quel ordre la machine trace les traits, pour moins de trajets à vide.">Ordre</h2>
        <Check
          label="Ordonner les tracés"
          checked={cleanup.sort}
          onChange={set('sort')}
          help="Après chaque tracé, passe au tracé le plus proche, en le parcourant à l'envers si son autre bout est plus près. Réduit les trajets à vide, pas les levées."
        />
        <Check
          label="Départ des boucles au plus près"
          checked={cleanup.reloop}
          onChange={set('reloop')}
          help="Pour un contour fermé, commence au point le plus proche du stylo plutôt qu'à son point de départ d'origine."
        />
      </section>
    </>
  )
}

/** Lift target (NET-8): the cleanup values that reach a number of pen lifts. */
export function LiftTarget({
  target,
  setTarget,
  doc,
  liftBusy,
  runLiftTarget,
  lift,
  setCleanup,
}: {
  target: number
  setTarget: (v: number) => void
  doc: unknown
  liftBusy: boolean
  runLiftTarget: () => void
  lift: LiftTargetResult | null
  setCleanup: (f: (c: CleanupParams) => CleanupParams) => void
}) {
  return (
    <>
      <div className="lift-row">
        <NumberField
          label="Levées visées"
          step={50}
          integer
          slider={false}
          value={target}
          onChange={setTarget}
          help="Nombre de levées de stylo visé. Pour chaque regroupement, l'app calcule la longueur minimale qui l'atteint, avec le trait supprimé (« Perdu ») et le trait ajouté par les ponts (« Ponts »). La ligne en surbrillance change le moins le dessin ; « appliquer » reprend ses deux valeurs."
        />
        <button className="primary" disabled={!doc || liftBusy} onClick={runLiftTarget}>
          {liftBusy ? 'Calcul…' : 'Proposer'}
        </button>
      </div>
      {lift && (
        <div className="lift">
          <p className="small">
            Longueur min <strong>{fr(lift.best.min_length)} mm</strong>, regroupement{' '}
            <strong>{fr(lift.best.group_tolerance)} mm</strong> : {fr(lift.best.lifts, 0)} levées,{' '}
            {fr(lift.best.lost_length, 0)} mm de trait perdu, {fr(lift.best.added_length, 0)} mm de ponts ajoutés.{' '}
            <button
              className="link"
              onClick={() =>
                setCleanup((p) => ({ ...p, min_length: lift.best.min_length, group_tolerance: lift.best.group_tolerance }))
              }
            >
              appliquer
            </button>
          </p>
          <table className="candidates">
            <thead>
              <tr>
                <th title="Longueur minimale, mm">Min</th>
                <th title="Regroupement, mm">Regr.</th>
                <th title="Nombre de levées de stylo obtenu">Levées</th>
                <th title="Longueur de trait supprimée, mm">Perdu</th>
                <th title="Longueur de trait ajoutée entre les extrémités reliées, mm">Ponts</th>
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
                  <td>{fr(c.min_length)}</td>
                  <td>{fr(c.group_tolerance)}</td>
                  <td>{fr(c.lifts, 0)}</td>
                  <td>{fr(c.lost_length, 0)}</td>
                  <td>{fr(c.added_length, 0)}</td>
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

    </>
  )
}

/** Machine profile (MAC-1 to MAC-3), in a dialog opened from the top bar. */
export function MachineSettings({
  profileId,
  setProfileId,
  profiles,
  profile,
  editProfile,
  setEditProfile,
  saveProfile,
  deleteProfile,
}: {
  profileId: string
  setProfileId: (id: string) => void
  profiles: MachineProfile[]
  profile: MachineProfile | undefined
  editProfile: MachineProfile | null
  setEditProfile: (p: MachineProfile | null) => void
  saveProfile: () => void
  deleteProfile: () => void
}) {
  return (
    <>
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
      {profile && (
        <p className="muted small">
          Zone utile {profile.width} × {profile.height} mm · servo jusqu'à S{profile.servo_max} · tracé à{' '}
          {profile.feed} mm/min, à vide à {profile.travel_speed} mm/min
        </p>
      )}
      {profile && <PressureTest key={profile.id} profile={profile} />}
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
          <NumberField label="Zone utile X" help="Largeur que le stylo peut atteindre ($130 de Grbl)." unit="mm" step={1} min={1} value={editProfile.width} onChange={(v) => setEditProfile({ ...editProfile, width: v })} />
          <NumberField label="Zone utile Y" help="Hauteur que le stylo peut atteindre ($131 de Grbl)." unit="mm" step={1} min={1} value={editProfile.height} onChange={(v) => setEditProfile({ ...editProfile, height: v })} />
          <label className="field">
            <span>Stylo baissé</span>
            <input value={editProfile.pen_down} onChange={(e) => setEditProfile({ ...editProfile, pen_down: e.target.value })} />
          </label>
          <label className="field">
            <span>Stylo levé</span>
            <input value={editProfile.pen_up} onChange={(e) => setEditProfile({ ...editProfile, pen_up: e.target.value })} />
          </label>
          <NumberField label="S maximal du servo ($30)" step={10} min={1} integer slider={false} help="Valeur S la plus haute du M3 ; un G-code qui la dépasse est refusé à l'export." value={editProfile.servo_max} onChange={(v) => setEditProfile({ ...editProfile, servo_max: v })} />
          <NumberField label="Temporisation servo" help="Attente après chaque montée ou descente du stylo, le temps que le servo arrive." unit="s" step={0.05} value={editProfile.servo_dwell} onChange={(v) => setEditProfile({ ...editProfile, servo_dwell: v })} />
          <NumberField label="Vitesse de tracé" help="Vitesse stylo baissé. Trop vite, l’encre manque ; trop lent, elle bave." unit="mm/min" step={100} min={1} value={editProfile.feed} onChange={(v) => setEditProfile({ ...editProfile, feed: v })} />
          <NumberField label="Vitesse à vide ($110)" help="Vitesse des déplacements stylo levé. Sert à estimer la durée." unit="mm/min" step={100} min={1} value={editProfile.travel_speed} onChange={(v) => setEditProfile({ ...editProfile, travel_speed: v })} />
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

    </>
  )
}

/** A test file for the machine: can the servo change the pressure within one stroke? */
function PressureTest({ profile }: { profile: MachineProfile }) {
  const [sMin, setSMin] = useState(100)
  const [sMax, setSMax] = useState(Math.min(1000, profile.servo_max))
  const [feed, setFeed] = useState(profile.feed)
  const [message, setMessage] = useState<string | null>(null)
  const run = async () => {
    setMessage(null)
    const out = await pressureTest({ profile_id: profile.id, s_min: sMin, s_max: sMax, feed })
    if (!out.ok) setMessage(out.refused ? out.refused.issues.map((i) => i.message).join(' ; ') : (out.error ?? 'Erreur'))
  }
  return (
    <details className="more">
      <summary>Essai de pression dans un trait</summary>
      <p className="muted small">
        Trois traits : A gonfle en continu (mode laser $32=1), B monte par paliers, C sert de référence. Regardez si A
        s'élargit en douceur et si B fait une tache à chaque palier.
      </p>
      <NumberField label="S min" help="La pression la plus faible de l’essai : la valeur S envoyée au servo." step={10} min={0} integer max={profile.servo_max} slider={false} value={sMin} onChange={setSMin} />
      <NumberField label="S max" help="La pression la plus forte de l’essai : la valeur S envoyée au servo." step={10} min={0} integer max={profile.servo_max} slider={false} value={sMax} onChange={setSMax} />
      <NumberField label="Vitesse" help="Vitesse de tracé pendant l’essai." unit="mm/min" step={100} min={1} slider={false} value={feed} onChange={setFeed} />
      <button onClick={run}>Télécharger le G-code d'essai</button>
      {message && <p className="error small">{message}</p>}
    </details>
  )
}
