// Picture of the preview, kept with a saved project (PRJ-5).

const THUMBNAIL_WIDTH = 320

/** A small PNG of the preview, for the recent projects list. */
export function captureThumbnail(): string | null {
  const canvas = document.querySelector<HTMLCanvasElement>('[data-role="current"] .preview-canvas canvas')
  if (!canvas || !canvas.width) return null
  const out = document.createElement('canvas')
  out.width = THUMBNAIL_WIDTH
  out.height = Math.round((canvas.height / canvas.width) * THUMBNAIL_WIDTH)
  out.getContext('2d')?.drawImage(canvas, 0, 0, out.width, out.height)
  return out.toDataURL('image/png')
}
