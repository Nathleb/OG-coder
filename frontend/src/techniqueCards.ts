// The techniques of the image documents as picker cards: their thumbnail (rendered from a
// reference portrait), name and first sentence, in groups by the kind of line they draw.
// The list comes from /api/generators; a technique the groups do not know goes in "Autres".
import type { GeneratorSpec } from './api'
import type { PickItem, ThumbSource } from './picker'
import { firstSentence } from './text'
import { thumbSrcSet, thumbUrl } from './thumbs'

const GROUPS: [string, string[]][] = [
  ['Contours', ['centerline', 'contours', 'levels']],
  ['Remplissages', ['hatching', 'tonal', 'concentric', 'marker', 'cross_stitch']],
  ['Points et formes', ['stipple', 'halftone', 'shapes', 'mesh']],
  ['Lignes continues', ['tsp', 'spiral', 'scribble', 'darkest']],
  ['Textures', ['flow', 'waves', 'relief']],
]
const OTHER = 'Autres'

function groupOf(id: string): string {
  return GROUPS.find(([, ids]) => ids.includes(id))?.[0] ?? OTHER
}

/** The thumbnail of a technique; its file may not exist (a new technique): the card shows an
 * empty frame then. */
export function techniqueThumb(id: string): ThumbSource {
  return { src: thumbUrl('techniques', id), srcSet: thumbSrcSet('techniques', id) }
}

/** The techniques as cards, in the order of their groups. */
export function techniqueItems(generators: GeneratorSpec[]): PickItem[] {
  const order = [...GROUPS.map(([g]) => g), OTHER]
  return generators
    .map((g) => ({
      id: g.id,
      name: g.name,
      line: firstSentence(g.description),
      title: g.description,
      group: groupOf(g.id),
      thumb: techniqueThumb(g.id),
    }))
    .sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group))
}
