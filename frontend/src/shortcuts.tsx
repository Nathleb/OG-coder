// The help sheet (key ?): the keyboard shortcuts, which act in useShortcuts.ts, and the switch
// that shows the help under every setting.

function Keys({ keys }: { keys: string[] }) {
  return (
    <>
      {keys.map((k, i) => (
        <kbd key={i}>{k}</kbd>
      ))}
    </>
  )
}

const SHORTCUTS: [string[], string][] = [
  [['Ctrl', 'Z'], 'Annuler le dernier réglage'],
  [['Ctrl', 'Y'], 'Rétablir'],
  [['Ctrl', 'O'], 'Ouvrir une image, un SVG ou un G-code dans une nouvelle feuille'],
  [['Ctrl', 'S'], "Enregistrer le projet tout de suite (il s'enregistre aussi tout seul)"],
  [['F'], 'Aperçu en plein écran, et retour (Échap aussi)'],
  [['D'], 'Afficher ou replier les détails sous l’aperçu'],
  [['E'], "Sketch : ouvrir ou fermer l'éditeur de code"],
  [['G'], 'Prendre ou poser la gomme, sur la couche choisie'],
  [['V'], 'Image : calculer en taille réelle ce que montre l’aperçu rapide'],
  [['R'], 'Relancer le hasard : les effets non verrouillés, ou la graine d’un sketch'],
  [['Maj', 'R'], 'Relancer seulement les réglages des effets non verrouillés'],
  [['Ctrl', 'Entrée'], "Dans l'éditeur : enregistrer et exécuter le sketch"],
  [['H'], "Afficher ou replier l'aide sous chaque réglage"],
  [['Échap'], 'Fermer une fenêtre, quitter le plein écran'],
  [['?'], 'Cette aide'],
]

export function Shortcuts(props: {
  steps: string[]
  showHelp: boolean
  onShowHelp: (on: boolean) => void
  onClose: () => void
}) {
  const { steps } = props
  return (
    <div className="modal-backdrop" onClick={props.onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Aide et raccourcis">
        <div className="row modal-head">
          <h2>Aide et raccourcis</h2>
          <button className="icon" onClick={props.onClose} title="Fermer (Échap)" aria-label="Fermer">
            ✕
          </button>
        </div>
        <label className="check help-switch">
          <input type="checkbox" checked={props.showHelp} onChange={(e) => props.onShowHelp(e.target.checked)} />
          <span>Afficher l'aide sous chaque réglage (touche H)</span>
        </label>
        <p className="muted small">
          Sinon, le bouton ? à côté d'un réglage déplie son aide. Chaque document est un projet enregistré tout seul ;
          le logo revient à l'accueil, où se trouvent les projets récents.
        </p>
        <dl className="shortcuts">
          {steps.length > 0 && (
            <>
              <dt>
                <kbd>1</kbd>…<kbd>{steps.length}</kbd>
              </dt>
              <dd>Aller à une étape : {steps.join(', ')}</dd>
            </>
          )}
          {SHORTCUTS.map(([keys, text]) => (
            <div key={text} className="shortcut-row">
              <dt>
                <Keys keys={keys} />
              </dt>
              <dd>{text}</dd>
            </div>
          ))}
          <dt>
            <kbd>Maj</kbd>+ glisser
          </dt>
          <dd>Déplacer le dessin dans l'aperçu</dd>
          <dt>
            <kbd>Alt</kbd>+ glisser
          </dt>
          <dd>Déplacer la couche choisie dans l'aperçu ; le reste de la composition ne bouge pas</dd>
          <dt>molette</dt>
          <dd>Zoomer dans l'aperçu, autour du pointeur</dd>
        </dl>
      </div>
    </div>
  )
}
