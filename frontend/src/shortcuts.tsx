// The sheet that lists the keyboard shortcuts (key ?); they act in useShortcuts.ts.

export function Shortcuts({ steps, onClose }: { steps: string[]; onClose: () => void }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Raccourcis clavier">
        <div className="row modal-head">
          <h2>Raccourcis clavier</h2>
          <button className="icon" onClick={onClose} title="Fermer (Échap)">
            ✕
          </button>
        </div>
        <dl className="shortcuts">
          <dt>
            <kbd>1</kbd>…<kbd>{steps.length}</kbd>
          </dt>
          <dd>Aller à une étape : {steps.join(', ')}</dd>
          <dt>
            <kbd>Ctrl</kbd>
            <kbd>Z</kbd>
          </dt>
          <dd>Annuler le dernier réglage</dd>
          <dt>
            <kbd>Ctrl</kbd>
            <kbd>Y</kbd>
          </dt>
          <dd>Rétablir</dd>
          <dt>
            <kbd>Ctrl</kbd>
            <kbd>O</kbd>
          </dt>
          <dd>Importer un fichier</dd>
          <dt>
            <kbd>Ctrl</kbd>
            <kbd>S</kbd>
          </dt>
          <dd>Enregistrer le projet</dd>
          <dt>
            <kbd>H</kbd>
          </dt>
          <dd>Afficher ou replier l'aide sous chaque réglage</dd>
          <dt>
            <kbd>F</kbd>
          </dt>
          <dd>Aperçu en plein écran, et retour (Échap aussi)</dd>
          <dt>
            <kbd>E</kbd>
          </dt>
          <dd>Atelier : ouvrir ou fermer l'éditeur de code du sketch</dd>
          <dt>
            <kbd>Ctrl</kbd>
            <kbd>Entrée</kbd>
          </dt>
          <dd>Dans l'éditeur : enregistrer et exécuter le sketch (Ctrl+S aussi)</dd>
          <dt>
            <kbd>Maj</kbd>+ glisser
          </dt>
          <dd>Déplacer le dessin dans l'aperçu</dd>
          <dt>molette</dt>
          <dd>Zoomer dans l'aperçu, autour du pointeur</dd>
          <dt>
            <kbd>?</kbd>
          </dt>
          <dd>Cette liste</dd>
        </dl>
      </div>
    </div>
  )
}
