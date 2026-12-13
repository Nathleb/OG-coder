// Display helpers shared by the panels: names and lengths as the interface writes them.

/** File name to a readable title: champ_de_flux.py becomes Champ de flux. */
export function sketchTitle(file: string): string {
  const words = file.replace(/\.py$/, '').replaceAll('_', ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** A length in mm or m, French decimals. */
export function mm(v: number): string {
  return v >= 1000
    ? `${(v / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} m`
    : `${Math.round(v).toLocaleString('fr-FR')} mm`
}

/** A number as the interface writes it: French decimal comma, at most `digits` decimals. */
export function fr(v: number, digits = 2, grouping = true): string {
  return v.toLocaleString('fr-FR', { maximumFractionDigits: digits, useGrouping: grouping })
}

/** A typed number, with a decimal comma or point; null while it is not one yet. */
export function parseNumber(text: string): number | null {
  const clean = text.replace(/\s/g, '').replace(',', '.')
  if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(clean)) return null
  const v = Number(clean)
  return Number.isFinite(v) ? v : null
}

/** First sentence of a description, for the line under a name. */
export function firstSentence(description: string): string {
  const end = description.search(/[.:;](\s|$)/)
  const first = end > 0 ? description.slice(0, end) : description
  return first.charAt(0).toUpperCase() + first.slice(1)
}
