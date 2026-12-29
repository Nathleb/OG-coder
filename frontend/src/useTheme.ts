// The paper the interface is drawn on, kept in localStorage. Each paper has its inks (the
// tokens of index.css switch on data-paper); a dark paper also sets data-theme="dark", which
// inverts the thumbnails and darkens the code editor. The page sets both before the first
// paint (index.html), so a dark paper never flashes light.
import { useCallback, useEffect, useState } from 'react'

export type Paper = 'bristol' | 'kraft' | 'canson' | 'saumon' | 'prusse' | 'sapin' | 'noir'

export const PAPERS: { id: Paper; label: string; swatch: string; dark: boolean }[] = [
  { id: 'noir', label: 'Noir (sombre)', swatch: '#161618', dark: true },
  { id: 'bristol', label: 'Bristol', swatch: '#f4f1e8', dark: false },
  { id: 'kraft', label: 'Kraft', swatch: '#c9a57a', dark: false },
  { id: 'canson', label: 'Gris Canson', swatch: '#d8d6cf', dark: false },
  { id: 'saumon', label: 'Saumon', swatch: '#e8a58e', dark: false },
  { id: 'prusse', label: 'Bleu de Prusse', swatch: '#1e2b47', dark: true },
  { id: 'sapin', label: 'Vert sapin', swatch: '#22433a', dark: true },
]

const KEY = 'og-paper'

function stored(): Paper {
  const v = localStorage.getItem(KEY)
  return PAPERS.find((p) => p.id === v)?.id ?? 'prusse'
}

export function useTheme() {
  const [paper, setPaper] = useState<Paper>(stored)
  const theme: 'light' | 'dark' = PAPERS.find((p) => p.id === paper)?.dark ? 'dark' : 'light'

  useEffect(() => {
    document.documentElement.dataset.paper = paper
    document.documentElement.dataset.theme = theme
  }, [paper, theme])

  const choose = useCallback((next: Paper) => {
    localStorage.setItem(KEY, next)
    setPaper(next)
  }, [])

  return { paper, theme, choose }
}
