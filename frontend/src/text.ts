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
