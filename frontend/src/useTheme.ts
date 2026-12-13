// Light or dark theme: follows the system (auto) or the user's choice, kept in localStorage.
// The page sets data-theme on <html> before the first paint (index.html); the tokens of
// index.css switch on it.
import { useCallback, useEffect, useState } from 'react'

export type ThemeChoice = 'auto' | 'light' | 'dark'
const KEY = 'og-theme'
const DARK = '(prefers-color-scheme: dark)'

function resolve(choice: ThemeChoice): 'light' | 'dark' {
  if (choice !== 'auto') return choice
  return window.matchMedia(DARK).matches ? 'dark' : 'light'
}

function stored(): ThemeChoice {
  const v = localStorage.getItem(KEY)
  return v === 'light' || v === 'dark' ? v : 'auto'
}

export function useTheme() {
  const [choice, setChoice] = useState<ThemeChoice>(stored)
  const [theme, setTheme] = useState<'light' | 'dark'>(() => resolve(stored()))

  useEffect(() => {
    const apply = () => {
      const t = resolve(choice)
      document.documentElement.dataset.theme = t
      setTheme(t)
    }
    apply()
    if (choice !== 'auto') return
    const media = window.matchMedia(DARK)
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [choice])

  const choose = useCallback((next: ThemeChoice) => {
    localStorage.setItem(KEY, next)
    setChoice(next)
  }, [])

  return { choice, theme, choose }
}
