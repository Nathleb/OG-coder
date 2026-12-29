// CMP-12: the pattern composer. A tile made of elements, each set one by one (its shape, ink,
// place, fill and the tiles it is on); the preview beside it draws the real lines.
import { useRef, useState, type PointerEvent } from 'react'
import type { BoxPen, Pen } from './api'
import { Check, ChoiceField, DiceButton, NumberField } from './fields'
import { MoreMenu } from './floating'
import { LAYER_COLORS } from './geometry'
import { BASE, drawElement, el, FILLS, MAX_ELEMENTS, ON, SHAPES, stripes, type Element } from './motif'
import { somePens, withPens } from './penBox'
import { PenPicker, PenSwatch } from './penPicker'
import { Icon } from './ui'

const nameOf = (list: [string, string][], id: string) => list.find(([k]) => k === id)?.[1] ?? id

interface Start {
  name: string
  tile: [number, number]
  lattice: number
  elements: Element[]
}

/** What to start from: each is a list of elements like the user's own. */
const STARTS: Start[] = [
  { name: 'Vide', tile: [20, 20], lattice: 1, elements: [] },
  {
    name: 'Tartan', tile: [60, 60], lattice: 1,
    elements: stripes([[1, 25, 34], [2, 48, 10], [2, 70, 6], [3, 88, 3]], 0.8),
  },
  { name: 'Vichy', tile: [20, 20], lattice: 1, elements: stripes([[1, 50, 50]], 0.8) },
  {
    name: 'Patchwork', tile: [20, 20], lattice: 1,
    elements: [
      el({ ink: 1, w: 94, h: 94, fill: 'weave', pitch: 1.2, on: 'even' }),
      el({ ink: 2, w: 94, h: 94, fill: 'weave', pitch: 1.2, fill_angle: 90, on: 'odd' }),
      el({ shape: 'flower', ink: 3, x: 100, y: 100, w: 56, h: 56, fill: 'nested', covers: true }),
    ],
  },
  {
    name: 'Pois', tile: [16, 14], lattice: 2,
    elements: [el({ shape: 'ellipse', w: 50, h: 57, fill: 'hatch', fill_angle: 45 })],
  },
  {
    name: 'Étoiles et bandes', tile: [35, 35], lattice: 1,
    elements: [
      el({ shape: 'band_h', ink: 2, y: 0, h: 20, fill: 'hatch', fill_angle: 60, pitch: 1.2 }),
      el({ shape: 'star', ink: 3, w: 60, h: 60, fill: 'cross' }),
    ],
  },
  {
    name: 'Triangles tournants', tile: [20, 20], lattice: 5,
    elements: [
      el({ shape: 'triangle', w: 90, h: 90, fill: 'hatch', fill_angle: 30, pitch: 1.2, on: 'even' }),
      el({ shape: 'triangle', ink: 2, w: 70, h: 70, angle: 90, fill: 'nested', pitch: 1.5, on: 'odd' }),
    ],
  },
]

function parse(text: string): Element[] {
  try {
    const found: unknown = JSON.parse(text)
    return Array.isArray(found) ? found.map((e) => ({ ...BASE, ...(e as Partial<Element>) })) : []
  } catch {
    return []
  }
}

/** The outline of a shape in a square of side 2 about 0, as the server draws it. */
function outline(shape: string): string {
  const poly = (pts: number[][]) => `M${pts.map((p) => p.map((v) => v.toFixed(3)).join(' ')).join('L')}Z`
  const round = (n: number, at: (t: number) => number[]) => poly(Array.from({ length: n }, (_, k) => at((2 * Math.PI * k) / n)))
  const soft = (v: number) => Math.sign(v) * Math.abs(v) ** 0.45
  const a = 0.34
  switch (shape) {
    case 'ellipse':
      return round(48, (t) => [Math.cos(t), Math.sin(t)])
    case 'round':
      return round(64, (t) => [soft(Math.cos(t)), soft(Math.sin(t))])
    case 'diamond':
      return poly([[0, -1], [1, 0], [0, 1], [-1, 0]])
    case 'triangle':
      return poly([[0, -1], [1, 1], [-1, 1]])
    case 'hexagon':
      return poly([[-1, 0], [-0.5, -1], [0.5, -1], [1, 0], [0.5, 1], [-0.5, 1]])
    case 'star':
      return poly(
        Array.from({ length: 10 }, (_, k) => {
          const r = k % 2 ? 0.4 : 1
          const t = (Math.PI * k) / 5 - Math.PI / 2
          return [r * Math.cos(t), r * Math.sin(t)]
        }),
      )
    case 'cross':
      return poly([[-a, -1], [a, -1], [a, -a], [1, -a], [1, a], [a, a], [a, 1], [-a, 1], [-a, a], [-1, a], [-1, -a], [-a, -a]])
    case 'flower':
      return [0, 1, 2, 3]
        .map((k) => {
          const side = Array.from({ length: 13 }, (_, i) => [i / 12, 0.27 * Math.sin(Math.PI * (i / 12) ** 0.8)])
          const petal = [...side.map(([x, y]) => [x, -y]), ...side.toReversed()]
          const [c, s] = [Math.cos((Math.PI * k) / 2), Math.sin((Math.PI * k) / 2)]
          return poly(petal.map(([x, y]) => [x * c - y * s, x * s + y * c]))
        })
        .join('')
    case 'heart':
      return round(64, (t) => [
        Math.sin(t) ** 3,
        (-(13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t)) - 2.5) / 14.5,
      ])
    default:
      return poly([[-1, -1], [1, -1], [1, 1], [-1, 1]])
  }
}

const HELP = {
  x: 'Place du centre dans la tuile, de gauche (0 %) à droite (100 %).',
  y: 'Place du centre dans la tuile, de haut (0 %) en bas (100 %).',
  w: 'Largeur, en % de celle de la tuile. Au-delà de 100, l’élément déborde sur les voisines.',
  h: 'Hauteur, en % de celle de la tuile. Au-delà de 100, l’élément déborde sur les voisines.',
  angle: 'Tourne l’élément sur lui-même.',
  pitch: 'Distance entre deux traits du remplissage. Au moins la largeur du stylo.',
  fill_angle: 'Direction des traits du remplissage.',
}

const isBand = (e: Element) => e.shape === 'band_v' || e.shape === 'band_h'

export function MotifEditor(props: {
  value: string
  tile: [number, number]
  pens: Record<string, Pen>
  box: BoxPen[]
  onBox: (box: BoxPen[]) => void
  onInks: (pens: string[]) => number[] // the output layers of pens of the box
  onChange: (elements: string) => void
  onStart: (start: { elements: string; tile_w: number; tile_h: number; lattice: number }) => void
}) {
  const elements = parse(props.value)
  const [chosen, setChosen] = useState(0)
  const [drag, setDrag] = useState<{ i: number; dx: number; dy: number } | null>(null)
  const from = useRef<{ x: number; y: number; scale: number } | null>(null)
  const at = Math.min(chosen, elements.length - 1)
  const e = elements[at]
  const [tw, th] = props.tile
  // an ink not drawn yet shows the pen it is about to get
  const pens = withPens(props.pens, elements.map((x) => x.ink), props.box)
  const [picking, setPicking] = useState<HTMLElement | null>(null)
  const color = (ink: number) => pens[ink]?.color || LAYER_COLORS[(ink - 1) % LAYER_COLORS.length]
  const save = (next: Element[]) => props.onChange(JSON.stringify(next))
  const set = (patch: Partial<Element>) => save(elements.map((x, i) => (i === at ? { ...x, ...patch } : x)))
  const swap = (i: number, j: number) => {
    const next = [...elements]
    ;[next[i], next[j]] = [next[j], next[i]]
    save(next)
    setChosen(j)
  }
  const add = (extra: Element) => {
    save([...elements, extra])
    setChosen(elements.length)
  }
  const choice = (list: [string, string][], label: string, key: 'shape' | 'fill' | 'on', help?: string) => (
    <ChoiceField
      label={label}
      value={list.findIndex(([id]) => id === e[key]) + 1}
      min={1}
      choices={list.map(([, name]) => name)}
      onChange={(v) => set({ [key]: list[v - 1][0] })}
      help={help}
    />
  )
  const number = (label: string, key: keyof typeof HELP, min: number, max: number, unit = '%', step = 1) => (
    <NumberField label={label} help={HELP[key]} value={e[key]} min={min} max={max} step={step} unit={unit} onChange={(v) => set({ [key]: v })} />
  )

  const down = (ev: PointerEvent<SVGElement>, i: number) => {
    const svg = ev.currentTarget.ownerSVGElement
    if (!svg) return
    ev.currentTarget.setPointerCapture(ev.pointerId)
    from.current = { x: ev.clientX, y: ev.clientY, scale: (2 * tw) / svg.getBoundingClientRect().width }
    setChosen(i)
    setDrag({ i, dx: 0, dy: 0 })
  }
  const move = (ev: PointerEvent<SVGElement>) => {
    const f = from.current
    if (!f || !drag) return
    const dx = (((ev.clientX - f.x) * f.scale) / tw) * 100
    const dy = (((ev.clientY - f.y) * f.scale) / th) * 100
    setDrag({ i: drag.i, dx, dy })
  }
  const up = () => {
    if (drag && (drag.dx || drag.dy)) {
      const near = (v: number) => Math.max(-100, Math.min(200, Math.round(v)))
      save(elements.map((x, i) => (i === drag.i ? { ...x, x: near(x.x + drag.dx), y: near(x.y + drag.dy) } : x)))
    }
    from.current = null
    setDrag(null)
  }
  const drawn = (x: Element, i: number) => {
    const moved = drag?.i === i ? drag : { dx: 0, dy: 0 }
    const cx = ((x.x + moved.dx) / 100) * tw
    const cy = ((x.y + moved.dy) / 100) * th
    const wide = x.shape === 'band_h' ? 20 : x.w / 200
    const high = x.shape === 'band_v' ? 20 : x.h / 200
    const place = isBand(x)
      ? `translate(${x.shape === 'band_h' ? tw / 2 : cx} ${x.shape === 'band_v' ? th / 2 : cy})`
      : `translate(${cx} ${cy}) rotate(${x.angle})`
    return (
      <path
        key={i}
        d={outline(isBand(x) ? 'rect' : x.shape)}
        transform={`${place} scale(${wide * tw} ${high * th})`}
        fill={color(x.ink)}
        fillOpacity={x.fill === 'none' ? 0.06 : 0.35}
        stroke={color(x.ink)}
        strokeWidth={i === at ? 2.5 : 1}
        strokeDasharray={x.on === 'all' ? undefined : '4 3'}
        vectorEffect="non-scaling-stroke"
        className="motif-element"
        onPointerDown={(ev) => down(ev, i)}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
      >
        <title>{`${nameOf(SHAPES, x.shape)} : cliquer pour le régler, glisser pour le déplacer`}</title>
      </path>
    )
  }

  return (
    <div className="motif">
      <div className="motif-starts" role="group" aria-label="Partir d’un motif">
        <span className="muted small" data-tip="Des motifs tout faits, à modifier ensuite. Ils remplacent les éléments de la tuile.">Partir de</span>
        {STARTS.map((s) => (
          <button
            key={s.name}
            type="button"
            className="chip"
            onClick={() => {
              setChosen(0)
              props.onStart({ elements: JSON.stringify(s.elements), tile_w: s.tile[0], tile_h: s.tile[1], lattice: s.lattice })
            }}
            title="Remplace les éléments de la tuile (Ctrl+Z revient en arrière)"
          >
            {s.name}
          </button>
        ))}
      </div>
      <svg className="motif-tile" viewBox={`${-tw / 2} ${-th / 2} ${2 * tw} ${2 * th}`} role="group" aria-label="La tuile et ses éléments">
        {elements.map(drawn)}
        <rect x={0} y={0} width={tw} height={th} className="motif-edge" />
      </svg>
      <div className="outline motif-list" role="listbox" aria-label="Éléments de la tuile">
        {elements.map((x, i) => (
          <div
            key={i}
            role="option"
            aria-selected={i === at}
            tabIndex={0}
            className={`outline-row${i === at ? ' selected' : ''}`}
            onClick={() => setChosen(i)}
            onKeyDown={(ev) => {
              if (ev.target === ev.currentTarget && (ev.key === 'Enter' || ev.key === ' ')) setChosen(i)
            }}
          >
            <span className="layer-dot" style={{ background: color(x.ink) }} aria-hidden="true" />
            <span className="row-text">
              <span className="row-name">{nameOf(SHAPES, x.shape)}</span>
              <span className="row-sub">{[nameOf(FILLS, x.fill), ...(x.on === 'all' ? [] : [nameOf(ON, x.on)])].join(' · ')}</span>
            </span>
            <MoreMenu
              title="Actions de l’élément"
              actions={[
                { label: 'Dupliquer', disabled: elements.length >= MAX_ELEMENTS, onClick: () => add({ ...x }) },
                { label: 'Monter (dessous)', disabled: i === 0, onClick: () => swap(i, i - 1) },
                { label: 'Descendre (par-dessus)', disabled: i === elements.length - 1, onClick: () => swap(i, i + 1) },
                { label: 'Supprimer', danger: true, onClick: () => save(elements.filter((_, k) => k !== i)) },
              ]}
            />
          </div>
        ))}
      </div>
      <div className="add-couche" role="group" aria-label="Ajouter un élément">
        <button type="button" disabled={elements.length >= MAX_ELEMENTS} onClick={() => add(el({ fill: 'hatch', ink: e?.ink ?? 1 }))}>
          <Icon name="plus" /> Forme
        </button>
        <button
          type="button"
          disabled={elements.length >= MAX_ELEMENTS}
          onClick={() => add(el({ shape: 'band_v', w: 20, fill: 'thread', outline: false, ink: e?.ink ?? 1 }))}
        >
          <Icon name="plus" /> Bande
        </button>
      </div>
      {e && (
        <>
          <div className="chance-head group-head">
            <h4 data-tip="Les réglages de la forme ou de la bande sélectionnée dans la liste.">Élément choisi</h4>
            <DiceButton
              className="ghost dice"
              text="Élément au hasard"
              label="Tirer au hasard tous les réglages de cet élément (Ctrl+Z revient en arrière)"
              onClick={() => {
                const [ink = e.ink] = props.onInks(somePens(props.box, 1))
                save(elements.map((x, i) => (i === at ? drawElement(ink) : x)))
              }}
            />
          </div>
          {choice(SHAPES, 'Forme', 'shape', 'Une bande traverse toute la feuille ; une forme se répète dans chaque tuile.')}
          <div className="field pen-field">
            <span data-tip="Le stylo de cet élément, pris dans votre boîte.">Stylo</span>
            <button
              type="button"
              className="pen-button"
              onClick={(ev) => setPicking(ev.currentTarget)}
              title="Le stylo de cet élément, pris dans votre boîte"
            >
              <PenSwatch color={color(e.ink)} width={pens[e.ink]?.width} />
              <span className="pen-name">{pens[e.ink]?.name || `Encre ${e.ink}`}</span>
              <span className="chevron" aria-hidden="true" />
            </button>
          </div>
          {picking && (
            <PenPicker
              anchor={picking}
              box={props.box}
              current={pens[e.ink]?.box ?? null}
              onPick={(pen) => {
                const [ink] = props.onInks([pen])
                if (ink) set({ ink })
                setPicking(null)
              }}
              onBox={props.onBox}
              onClose={() => setPicking(null)}
            />
          )}
          {e.shape !== 'band_h' && number('Position x', 'x', -50, 150)}
          {e.shape !== 'band_v' && number('Position y', 'y', -50, 150)}
          {e.shape !== 'band_h' && number('Largeur', 'w', 0.5, 200)}
          {e.shape !== 'band_v' && number('Hauteur', 'h', 0.5, 200)}
          {!isBand(e) && number('Rotation', 'angle', -180, 180, '°')}
          {choice(FILLS, 'Remplissage', 'fill', 'Fil de tartan : des diagonales qui s’alternent entre bandes verticales et horizontales, les encres se mêlent aux croisements.')}
          {e.fill !== 'none' && number('Pas', 'pitch', 0.3, 10, 'mm', 0.1)}
          {e.fill !== 'none' && e.fill !== 'nested' && !(isBand(e) && e.fill === 'thread') && number('Angle du remplissage', 'fill_angle', -180, 180, '°')}
          {choice(ON, 'Tuiles', 'on', '« Une sur deux » et « Les autres » se complètent : un damier de deux éléments.')}
          <Check label="Contour" checked={e.outline} onChange={(outline) => set({ outline })} help="Trace le bord de l’élément." />
          <Check
            label="Cache ce qui est dessous"
            checked={e.covers}
            onChange={(covers) => set({ covers })}
            help="Efface, dans sa forme, les éléments placés avant lui dans la liste."
          />
        </>
      )}
    </div>
  )
}
