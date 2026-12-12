// Picture of the preview, kept with a saved project (PRJ-5).

const THUMBNAIL_WIDTH = 320

/** Draws the whole sheet at a given width; set by the current preview. */
export const thumbnailSource: { draw: ((width: number) => HTMLCanvasElement | null) | null } = { draw: null }

/** A small PNG of the whole sheet, for the recent projects list. The sheet is drawn again
 * for it, so the zoom and pan of the preview do not matter. */
export function captureThumbnail(): string | null {
  return thumbnailSource.draw?.(THUMBNAIL_WIDTH)?.toDataURL('image/png') ?? null
}
