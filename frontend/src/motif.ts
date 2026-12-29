// CMP-12: the elements of a composed pattern, and the chance that draws one or a whole tile.
import type { ParamValue } from './api'

export interface Element {
  shape: string
  ink: number
  x: number // centre and size, % of the tile
  y: number
  w: number
  h: number
  angle: number
  fill: string
  pitch: number
  fill_angle: number
  outline: boolean
  on: string
  covers: boolean
}

export const INKS = 8
export const MAX_ELEMENTS = 60
export const SHAPES: [string, string][] = [
  ['band_v', 'Bande verticale'],
  ['band_h', 'Bande horizontale'],
  ['rect', 'Rectangle'],
  ['round', 'Carré arrondi'],
  ['ellipse', 'Ellipse'],
  ['diamond', 'Losange'],
  ['triangle', 'Triangle'],
  ['hexagon', 'Hexagone'],
  ['star', 'Étoile'],
  ['flower', 'Fleur'],
  ['cross', 'Croix'],
  ['heart', 'Cœur'],
]
export const FILLS: [string, string][] = [
  ['none', 'Vide'],
  ['hatch', 'Hachures'],
  ['cross', 'Hachures croisées'],
  ['weave', 'Toile'],
  ['nested', 'Contours emboîtés'],
  ['thread', 'Fil de tartan'],
]
export const ON: [string, string][] = [
  ['all', 'Toutes'],
  ['even', 'Une sur deux'],
  ['odd', 'Les autres'],
  ['random', 'Au hasard'],
]

export const BASE: Element = {
  shape: 'round', ink: 1, x: 50, y: 50, w: 50, h: 50, angle: 0,
  fill: 'none', pitch: 1, fill_angle: 0, outline: true, on: 'all', covers: false,
}
export const el = (part: Partial<Element>): Element => ({ ...BASE, ...part })

/** Stripes as a tartan has them: the same in both directions. */
export const stripes = (list: [ink: number, at: number, width: number][], pitch: number): Element[] =>
  ['band_v', 'band_h'].flatMap((shape) =>
    list.map(([ink, at, width]) => el({ shape, ink, x: at, y: at, w: width, h: width, fill: 'thread', pitch, outline: false })),
  )

const between = (min: number, max: number, step = 1) =>
  Number((min + Math.floor(Math.random() * (Math.floor((max - min) / step) + 1)) * step).toFixed(2))
const pick = <T>(list: T[]): T => list[Math.floor(Math.random() * list.length)]
const often = (chance: number) => Math.random() < chance

/** How many inks chance picks among: those the tile uses, three at least. */
export const inksOf = (elements: Element[]) => Math.min(INKS, Math.max(3, ...elements.map((e) => e.ink)))

/** An element whose every setting is drawn, within what shows on the tile: never one that
 * draws nothing (no fill and no outline), nor a fill too tight for a pen. */
export function drawElement(inks: number): Element {
  const shape = pick(SHAPES)[0]
  const band = shape === 'band_v' || shape === 'band_h'
  const fill = pick(FILLS)[0]
  const w = band ? between(4, 50) : between(20, 110)
  return el({
    shape,
    ink: between(1, inks),
    x: between(0, 100, 5),
    y: between(0, 100, 5),
    w,
    h: band || often(0.6) ? w : between(20, 110),
    angle: often(0.5) ? 0 : between(-180, 180, 15),
    fill,
    pitch: between(0.8, 3, 0.1),
    fill_angle: between(-90, 90, 15),
    outline: fill === 'none' || often(0.5),
    on: often(0.5) ? 'all' : pick(ON)[0],
    covers: often(0.3),
  })
}

/** A whole pattern: its elements, its tile and how it repeats. One in four is woven like a
 * tartan. The tile keeps to sizes a sheet shows several of, without too many to draw. */
export function drawMotif(): Record<string, ParamValue> {
  const tile = between(15, 60)
  const elements = often(0.25)
    ? stripes(
        Array.from({ length: between(2, 4) }, () => [between(1, 3), between(0, 100, 5), between(4, 40)]),
        between(0.8, 1.6, 0.1),
      )
    : Array.from({ length: between(2, 5) }, () => drawElement(3))
  return {
    elements: JSON.stringify(elements),
    tile_w: tile,
    tile_h: often(0.6) ? tile : between(15, 60),
    lattice: between(1, 5),
    rotation: often(0.5) ? 0 : between(-90, 90, 15),
  }
}
