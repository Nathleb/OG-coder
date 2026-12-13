// Static thumbnails of frontend/public/thumbs/, rendered by backend/scripts/thumbnails.py:
// dark ink on a transparent background (invert them in the dark theme with a CSS filter).
// The sketches of the user's folder have dynamic ones: api.sketches.thumbnailUrl.
import { useEffect, useState } from 'react'

export type ThumbCategory = 'techniques' | 'effects' | 'modifiers' | 'examples'

/** thumbs/index.json: the ids per category; examples are listed by name, their file is
 * their position in the list. */
export interface ThumbIndex {
  size: [number, number]
  techniques: string[]
  effects: string[]
  modifiers: string[]
  examples: string[]
}

const BASE = `${import.meta.env.BASE_URL}thumbs`

/** The 1x picture (240 x 170 px). */
export function thumbUrl(category: ThumbCategory, id: string): string {
  return `${BASE}/${category}/${encodeURIComponent(id)}.png`
}

/** For <img srcSet>: the 1x picture and the 2x one (480 x 340 px). */
export function thumbSrcSet(category: ThumbCategory, id: string): string {
  return `${thumbUrl(category, id)} 1x, ${BASE}/${category}/${encodeURIComponent(id)}@2x.png 2x`
}

let index: Promise<ThumbIndex | null> | null = null

/** The index, fetched once; null when the thumbnails were never rendered. */
export function loadThumbIndex(): Promise<ThumbIndex | null> {
  index ??= fetch(`${BASE}/index.json`)
    .then((res) => (res.ok ? (res.json() as Promise<ThumbIndex>) : null))
    .catch(() => null)
  return index
}

/** The id of the thumbnail of an item, or null when it has none. */
export function thumbId(idx: ThumbIndex, category: ThumbCategory, item: string): string | null {
  if (category === 'examples') {
    const position = idx.examples.indexOf(item)
    return position < 0 ? null : String(position)
  }
  return idx[category].includes(item) ? item : null
}

/** The thumbnail index, once loaded; null until then or when there is none. */
export function useThumbIndex(): ThumbIndex | null {
  const [idx, setIdx] = useState<ThumbIndex | null>(null)
  useEffect(() => {
    let live = true
    void loadThumbIndex().then((i) => live && setIdx(i))
    return () => {
      live = false
    }
  }, [])
  return idx
}
