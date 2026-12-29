// PAP-1, PAP-2: the paper on the machine. The sheet is the whole work area until one is
// chosen; a paper lies at the origin of the machine, its bottom left corner, and never
// leaves the work area.
import { useState } from 'react'
import type { MachineProfile, Paper } from './api'
import { NumberField, Segmented } from './fields'
import { fr } from './text'

type Way = 'portrait' | 'landscape'

/** Usual formats, short side first, mm. */
const FORMATS: [string, number, number][] = [
  ['A2', 420, 594],
  ['A3', 297, 420],
  ['A4', 210, 297],
  ['A5', 148, 210],
  ['A6', 105, 148],
  ['A7', 74, 105],
  ['B3', 353, 500],
  ['B4', 250, 353],
  ['B5', 176, 250],
  ['B6', 125, 176],
  ['Carré', 200, 200],
]
const MACHINE = 'machine'
const FREE = 'free'

const laid = (short: number, long: number, way: Way): Paper =>
  way === 'portrait' ? { width: short, height: long } : { width: long, height: short }
const fits = (p: Paper, m: MachineProfile) => p.width <= m.width && p.height <= m.height
const wayOf = (p: Paper): Way => (p.width < p.height ? 'portrait' : 'landscape')

export function PaperField(props: {
  paper: Paper | null
  machine: MachineProfile
  onChange: (paper: Paper | null) => void
}) {
  const { paper, machine } = props
  const known = paper
    ? FORMATS.find(([, a, b]) => a === Math.min(paper.width, paper.height) && b === Math.max(paper.width, paper.height))
    : undefined
  const [free, setFree] = useState(false) // a free size that happens to be a known format
  const value = !paper ? MACHINE : free || !known ? FREE : known[0]
  const ways = (short: number, long: number) =>
    (['landscape', 'portrait'] as Way[]).filter((w) => fits(laid(short, long, w), machine))
  const pick = (id: string) => {
    setFree(id === FREE)
    if (id === MACHINE) return props.onChange(null)
    if (id === FREE) return props.onChange(paper ?? { width: machine.width, height: machine.height })
    const [, short, long] = FORMATS.find(([name]) => name === id)!
    const possible = ways(short, long)
    const way = paper && possible.includes(wayOf(paper)) ? wayOf(paper) : possible[0]
    if (way) props.onChange(laid(short, long, way))
  }
  const turns = known && !free && known[1] !== known[2] ? ways(known[1], known[2]) : []
  return (
    <section>
      <h2 data-tip="Le format de la feuille posée sur la machine. Le dessin et le G-code s’y tiennent.">Papier</h2>
      <label className="field">
        <span data-tip="Un format plus grand que la zone utile de la machine ne peut pas être choisi.">Format</span>
        <select className="choice" value={value} onChange={(e) => pick(e.target.value)}>
          <option value={MACHINE}>
            Toute la machine ({fr(machine.width, 0)} × {fr(machine.height, 0)})
          </option>
          {FORMATS.map(([name, a, b]) => {
            const ok = ways(a, b).length > 0
            return (
              <option key={name} value={name} disabled={!ok}>
                {name} ({a} × {b}){ok ? '' : ' : trop grand pour la machine'}
              </option>
            )
          })}
          <option value={FREE}>Format libre</option>
        </select>
      </label>
      {paper && turns.length > 1 && (
        <Segmented
          label="Sens"
          help="Paysage : le grand côté en largeur. Portrait : le grand côté en hauteur."
          value={wayOf(paper)}
          options={[
            { id: 'landscape', label: 'Paysage' },
            { id: 'portrait', label: 'Portrait' },
          ]}
          onChange={(way) => known && props.onChange(laid(known[1], known[2], way))}
        />
      )}
      {turns.length === 1 && (
        <p className="muted small">
          En {turns[0] === 'portrait' ? 'portrait' : 'paysage'} seulement : l’autre sens dépasse la zone utile de la machine.
        </p>
      )}
      {paper && value === FREE && (
        <>
          <NumberField
            label="Largeur du papier"
            unit="mm"
            step={1}
            min={10}
            max={machine.width}
            value={paper.width}
            onChange={(width) => props.onChange({ ...paper, width })}
          />
          <NumberField
            label="Hauteur du papier"
            unit="mm"
            step={1}
            min={10}
            max={machine.height}
            value={paper.height}
            onChange={(height) => props.onChange({ ...paper, height })}
          />
        </>
      )}
      {paper && !fits(paper, machine) && (
        <p className="error">
          Ce papier dépasse la zone utile de la machine ({fr(machine.width, 0)} × {fr(machine.height, 0)} mm).
        </p>
      )}
      {paper && (
        <p className="muted small">
          Posez le papier dans le coin en bas à gauche de la zone de tracé, au point zéro de la machine.
        </p>
      )}
    </section>
  )
}
