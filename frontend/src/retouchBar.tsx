// CMP-10: the bar of the retouching tools, above the preview.
import type { RetouchTool } from './api'
import { NumberField, Segmented } from './fields'
import type { Brush } from './retouch'
import { Icon, type IconName } from './ui'

const TOOLS: { id: RetouchTool; label: string; icon: IconName; hint: string }[] = [
  { id: 'erase', label: 'Gomme', icon: 'eraser', hint: 'Efface ce que la gomme couvre, au millimètre' },
  { id: 'strokes', label: 'Traits', icon: 'strokes', hint: 'Retire en entier chaque trait touché' },
  { id: 'lasso', label: 'Lasso', icon: 'lasso', hint: 'Entourez une zone : tout ce qui est dedans disparaît' },
  { id: 'draw', label: 'Crayon', icon: 'pencil', hint: 'Trace à la main, dans une couche de dessin' },
]

export function RetouchBar(props: {
  brush: Brush
  onChange: (b: Brush) => void
  couche: string // name of the selected couche
  onClose: () => void
}) {
  const { brush } = props
  const rubs = brush.tool !== 'draw'
  return (
    <div className="preview-toolbar retouch-bar" role="toolbar" aria-label="Retouches">
      <Segmented
        label="Outil"
        value={brush.tool}
        options={TOOLS.map((t) => ({ id: t.id, label: t.label, icon: <Icon name={t.icon} />, hint: t.hint }))}
        onChange={(tool) => props.onChange({ ...brush, tool })}
      />
      {(brush.tool === 'erase' || brush.tool === 'strokes') && (
        <NumberField
          label="Taille"
          unit="mm"
          step={0.5}
          min={0.2}
          max={100}
          slider={false}
          value={brush.size}
          onChange={(size) => props.onChange({ ...brush, size })}
        />
      )}
      {rubs ? (
        <Segmented
          label="Sur"
          value={brush.all ? 'all' : 'one'}
          options={[
            { id: 'all', label: 'Tout', hint: 'Efface dans toutes les couches visibles' },
            { id: 'one', label: 'La couche choisie', hint: `Efface seulement dans « ${props.couche} »` },
          ]}
          onChange={(v) => props.onChange({ ...brush, all: v === 'all' })}
        />
      ) : (
        <span className="muted small">Les traits vont dans la couche de dessin choisie, ou dans une nouvelle.</span>
      )}
      <span className="spacer" />
      <span className="muted small retouch-hint">Espace ou clic du milieu : déplacer la vue</span>
      <button type="button" className="primary" onClick={props.onClose} title="Poser l'outil (G ou Échap)">
        Terminé
      </button>
    </div>
  )
}
