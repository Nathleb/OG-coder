// Export (EXP-1, EXP-3, EXP-5): a readiness checklist first, each problem with the button that
// fixes it; the G-code button waits until nothing would make the validator refuse the file.
// The backend validator stays the gate: a refused export still says why, in plain words.
import type { ExportCheck, ExportRefused, GcodeIssue, LayerGeometry, MachineProfile, ProcessResult } from './api'
import { Check } from './fields'
import { SMALL_LINE_MM } from './geometry'
import { shiftInside } from './placement'
import { fr } from './text'

/** The validator's issue in plain words: what the pen would do, on which line of the file. */
function plainIssue(issue: GcodeIssue): string {
  const out = /^([XY])(-?[\d.]+) hors de la zone utile \((.*)\)$/.exec(issue.message)
  if (out) {
    const axis = out[1] === 'X' ? 'horizontalement' : 'verticalement'
    const v = Number(out[2])
    return `le stylo irait à ${fr(v, Math.abs(v) < 1 ? 3 : 1)} mm ${axis}, hors de la zone utile (${out[3]})`
  }
  return issue.message
}

/** What a kind of issue means, said once above the list. */
function summary(issues: GcodeIssue[]): string {
  const rules = new Set(issues.map((i) => i.rule))
  const parts: string[] = []
  if (rules.has('MAC-1')) parts.push('le dessin sort de la zone utile de la machine')
  if (rules.has('MAC-2')) parts.push('le stylo serait baissé pendant un déplacement')
  if (rules.has('TST-1')) parts.push('le fichier sortirait du profil de la machine')
  const text = parts.join(' ; ')
  return text.charAt(0).toUpperCase() + text.slice(1) + '.'
}

const SHOWN_ISSUES = 3

function IssueList({ issues, total }: { issues: GcodeIssue[]; total: number }) {
  return (
    <>
      <p className="small">{summary(issues)}</p>
      <ul className="issue-list">
        {issues.slice(0, SHOWN_ISSUES).map((i, k) => (
          <li key={k}>
            <span className="issue-line">Ligne {fr(i.line, 0, false)} :</span> {plainIssue(i)}
          </li>
        ))}
      </ul>
      {total > SHOWN_ISSUES && (
        <p className="muted small">
          … et {fr(total - SHOWN_ISSUES, 0)} autre{total - SHOWN_ISSUES > 1 ? 's' : ''}.
        </p>
      )}
    </>
  )
}

type State = 'ok' | 'warn' | 'bad' | 'wait'

function Item(props: { state: State; title: string; children?: React.ReactNode }) {
  const mark = { ok: '✓', warn: '!', bad: '✗', wait: '…' }[props.state]
  return (
    <li className={`ready-item ${props.state}`}>
      <span className="ready-mark" aria-hidden="true">
        {mark}
      </span>
      <div className="ready-body">
        <strong>{props.title}</strong>
        {props.children}
      </div>
    </li>
  )
}

export function ExportPanel(props: {
  result: ProcessResult | null
  busy: boolean // a newer result is being computed
  profile: MachineProfile | undefined
  margin: number
  minLength: number
  smallAlert: number
  check: ExportCheck | null // null: being checked
  split: boolean
  setSplit: (v: boolean) => void
  onShift: (dx: number, dy: number) => void
  onFit: () => void
  onMinLength: (mm: number) => void
  onProfile: () => void
  hidden: LayerGeometry[] // APE-3: hidden in the preview, drawn all the same
  onShowLayers: (ids: number[]) => void
  doExport: (kind: 'gcode' | 'svg') => void
  exporting: boolean
  refused: ExportRefused | null
}) {
  const { result, profile, check } = props
  const total = result?.after.total
  const out = total?.out_of_sheet ?? 0 // never more than 0: the cleanup cuts at the edge
  const cut = result?.before.total.out_of_sheet ?? 0 // PLA-3: lines cut at the edge
  const small = total?.small ?? 0
  const shift = result?.bounds ? shiftInside(result.bounds, result.sheet, props.margin) : null
  const pending = props.busy || !result || check === null
  const invalid = check !== null && check.total > 0
  // nothing the pen would draw: the backend refuses both exports
  const empty = (!!result && total?.traces === 0) || (!pending && check?.empty === true)

  // what keeps the G-code button off, in order
  const blocker = !profile
    ? 'choisissez un profil machine'
    : !result
      ? 'le dessin est en cours de calcul'
      : empty
        ? 'le dessin est vide'
        : out > 0
          ? 'des tracés sortent de la feuille'
          : invalid
            ? 'le G-code ne passe pas la validation'
            : pending
              ? 'vérification en cours'
              : null

  return (
    <>
      <section>
        <h2 data-tip="Les vérifications faites sur le G-code avant de l’enregistrer.">Avant d'exporter</h2>
        <ul className="ready-list">
          {empty && (
            <Item state="bad" title="Dessin vide">
              <p className="small">
                Rien à tracer : le fichier ne contiendrait que son en-tête. Changez le document ou ses réglages ;
                l'export est refusé d'ici là.
              </p>
            </Item>
          )}
          <Item state={!result ? 'wait' : out > 0 ? 'bad' : cut > 0 ? 'warn' : 'ok'} title="Dans la feuille">
            {result && (out > 0 || cut > 0) ? (
              <>
                <p className="small">
                  {fr(cut, 0)} tracé{cut > 1 ? 's dépassent' : ' dépasse'} de la feuille : coupé{cut > 1 ? 's' : ''} à son
                  bord, ce qui dépasse ne sera pas tracé.
                </p>
                {shift ? (
                  <button onClick={() => props.onShift(shift[0], shift[1])}>Ramener dans la feuille</button>
                ) : (
                  <button onClick={props.onFit}>Ajuster à la feuille</button>
                )}
              </>
            ) : (
              <p className="small muted">Tous les tracés tiennent dans la zone utile.</p>
            )}
          </Item>
          <Item state={!result ? 'wait' : small > props.smallAlert ? 'warn' : 'ok'} title="Tracés courts">
            {result && small > props.smallAlert ? (
              <>
                <p className="small">
                  {fr(small, 0)} tracés de moins de {SMALL_LINE_MM} mm, au-delà du seuil d'alerte ({fr(props.smallAlert, 0)}) :
                  autant de levées de stylo pour presque rien. L'export reste possible.
                </p>
                <button onClick={() => props.onMinLength(Math.max(props.minLength, SMALL_LINE_MM))}>
                  Supprimer les tracés courts
                </button>
              </>
            ) : (
              <p className="small muted">
                {fr(small, 0)} tracé{small > 1 ? 's' : ''} de moins de {SMALL_LINE_MM} mm, sous le seuil d'alerte (
                {fr(props.smallAlert, 0)}).
              </p>
            )}
          </Item>
          {props.hidden.length > 0 && (
            <Item state="warn" title="Calques masqués">
              <p className="small">
                {props.hidden.length > 1 ? 'Ces calques sont masqués' : 'Ce calque est masqué'} dans l'aperçu, mais{' '}
                {props.hidden.length > 1 ? 'seront tracés' : 'sera tracé'} : {props.hidden.map((la) => la.name).join(', ')}.
                Pour ne pas {props.hidden.length > 1 ? 'les' : 'le'} tracer, exportez un fichier par calque et laissez{' '}
                {props.hidden.length > 1 ? 'les leurs' : 'le sien'} de côté.
              </p>
              <button onClick={() => props.onShowLayers(props.hidden.map((la) => la.id))}>
                {props.hidden.length > 1 ? 'Les afficher' : "L'afficher"}
              </button>
            </Item>
          )}
          {result?.warnings && result.warnings.length > 0 && (
            <Item state="warn" title="Optimisation">
              {result.warnings.map((w) => (
                <p key={w} className="small">
                  {w}
                </p>
              ))}
              <p className="small muted">
                Le dessin sur le papier est le même : seul le parcours du stylo est moins bon. L'export reste possible.
              </p>
            </Item>
          )}
          <Item state={profile ? 'ok' : 'bad'} title="Profil machine">
            <p className="small muted">
              {profile ? `${profile.name} · zone utile ${profile.width} × ${profile.height} mm` : 'Aucun profil choisi.'}{' '}
              <button className="link" onClick={props.onProfile}>
                {profile ? 'Changer' : 'Choisir un profil'}
              </button>
            </p>
          </Item>
          <Item state={pending ? 'wait' : invalid ? 'bad' : 'ok'} title="Validation du G-code">
            {pending ? (
              <p className="small muted">Vérification…</p>
            ) : invalid && check ? (
              <IssueList issues={check.issues} total={check.total} />
            ) : (
              <p className="small muted">Le fichier respecte la zone utile et le profil de la machine.</p>
            )}
          </Item>
        </ul>
      </section>
      <section>
        <h2 data-tip="G-code : les mouvements de la machine. SVG : le dessin, pour un autre logiciel.">Fichiers</h2>
        <Check
          label="Un fichier par calque"
          checked={props.split}
          onChange={props.setSplit}
          help="Un G-code par calque, réunis dans un zip, pour changer de stylo entre deux fichiers."
        />
        <div className="row export-buttons">
          <button
            className="primary"
            disabled={blocker !== null || props.exporting}
            onClick={() => props.doExport('gcode')}
            title={blocker ? `Export impossible : ${blocker}` : 'Télécharger le G-code validé'}
          >
            {props.exporting ? 'Export…' : 'Exporter le G-code'}
          </button>
          <button disabled={!result || empty || props.exporting} onClick={() => props.doExport('svg')}>
            SVG
          </button>
        </div>
        {blocker && blocker !== 'vérification en cours' && (
          <p className="small blocker">G-code bloqué : {blocker}.</p>
        )}
        <p className="muted small">
          Le SVG garde un groupe par calque, lisible par les logiciels de dessin vectoriel. Le PNG de l'aperçu est
          dans la barre d'outils.
        </p>
        {props.refused && (
          <div className="refused" role="alert">
            <p>
              <strong>Export refusé, rien n'a été écrit.</strong> {fr(props.refused.total, 0)} problème
              {props.refused.total > 1 ? 's' : ''} dans le G-code.
            </p>
            <IssueList issues={props.refused.issues} total={props.refused.total} />
          </div>
        )}
      </section>
    </>
  )
}
