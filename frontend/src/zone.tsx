// The zone of an image a couche keeps (GEN-4, GEN-12, CMP-11): a band of grey chosen on the
// histogram of the image, a colour, both picked on the image with the pipette, and the part of
// the image they keep, shown over it in the preview.
import { useEffect, useState } from 'react'
import { api, type Shade, type Zone, type ZoneView } from './api'
import type { PickMode } from './couches'
import { Check, NumberField, RangeField } from './fields'
import { fr } from './text'
import { Icon } from './ui'

/** What the zone editors share with the preview. */
export interface ZoneTools {
  picking: { couche: string; mode: PickMode } | null // the pipette in hand
  onPick: (couche: string, mode: PickMode | null) => void
  shown: boolean // the zone over the image in the preview
  onShown: (shown: boolean) => void
  onView: (couche: string, view: ZoneView | null) => void
}

export function ZoneEditor(props: {
  couche: string // uid
  zone: Zone
  onChange: (zone: Zone) => void
  shade: Shade | null // the image of the couche, as it sees it
  tones: boolean // the band is of the image's grey (not of a computed one)
  colors: string[] // the colours the couches of the image share out
  tools: ZoneTools
  help: string
}) {
  const { zone, shade, tools } = props
  const [view, setView] = useState<ZoneView | null>(null)
  const request = shade ? JSON.stringify([shade, zone, props.colors]) : ''
  const { onView } = tools
  const uid = props.couche
  useEffect(() => {
    if (!request) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      const [s, z, c] = JSON.parse(request) as [Shade, Zone, string[]]
      api
        .zone(s, z, c, ctrl.signal)
        .then((v) => {
          setView(v)
          onView(uid, v)
        })
        .catch(() => undefined)
    }, 120)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [request, uid, onView])
  useEffect(() => () => onView(uid, null), [uid, onView])

  const set = (patch: Partial<Zone>) => props.onChange({ ...zone, ...patch })
  const pipette = (mode: PickMode) => {
    const on = tools.picking?.couche === props.couche && tools.picking.mode === mode
    return (
      <button
        type="button"
        className={`icon${on ? ' on' : ''}`}
        disabled={!shade}
        aria-pressed={on}
        onClick={() => tools.onPick(props.couche, on ? null : mode)}
        title={
          mode === 'grey'
            ? 'Pipette : cliquez sur l’image pour garder les gris autour de celui-ci'
            : 'Pipette : cliquez sur l’image pour garder sa couleur'
        }
        aria-label={mode === 'grey' ? 'Pipette de gris' : 'Pipette de couleur'}
      >
        <Icon name="pipette" />
      </button>
    )
  }

  return (
    <>
      <RangeField
        label="Tons gardés"
        unit="%"
        low={zone.lighter_than}
        high={zone.darker_than}
        step={1}
        track="linear-gradient(to right, #111, #fff)"
        histogram={shade && props.tones ? view?.histogram : undefined}
        onChange={(low, high) => set({ lighter_than: low, darker_than: high })}
        help={props.help}
      />
      {shade && (
        <div className="zone-tools">
          {props.tones && pipette('grey')}
          <button
            type="button"
            className={tools.shown ? 'on' : ''}
            aria-pressed={tools.shown}
            onClick={() => tools.onShown(!tools.shown)}
            title="Montrer sur l’image ce que la zone garde (clair) et ce qu’elle laisse (sombre)"
          >
            Voir la zone
          </button>
          {view && <span className="muted small share">{fr(view.share * 100, 0)} % de l’image</span>}
        </div>
      )}
      {shade && (
        <>
          <div className="zone-color">
            <Check
              label="Couleur" help="Ne dessine que les parties de l’image proches de cette couleur."
              checked={Boolean(zone.color)}
              onChange={(v) => set({ color: v ? '#000000' : null })}
              hint="Ne garder que les points de l’image de cette couleur"
            />
            {zone.color && (
              <input
                type="color"
                value={zone.color}
                onChange={(e) => set({ color: e.target.value })}
                aria-label="Couleur de la zone"
              />
            )}
            {pipette('color')}
          </div>
          {zone.color && (
            <NumberField
              label="Écart de couleur"
              step={1}
              min={0}
              max={100}
              value={zone.tolerance ?? 0}
              onChange={(v) => set({ tolerance: v > 0 ? v : null })}
              help="Les points dont la couleur s’écarte de moins de cette distance sont gardés (environ 2 : à peine visible ; 20 : la même teinte ; 50 : large). 0 : chaque point va à la couleur la plus proche parmi celles des couches de l’image et le papier."
            />
          )}
        </>
      )}
    </>
  )
}
