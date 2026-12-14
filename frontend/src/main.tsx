import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// the plotter look: a monoline mono for numbers and labels, a plain grotesque for text,
// served with the app (no font from the network)
import '@fontsource/azeret-mono/latin-300.css'
import '@fontsource/azeret-mono/latin-400.css'
import '@fontsource/azeret-mono/latin-500.css'
import '@fontsource/hanken-grotesk/latin-400.css'
import '@fontsource/hanken-grotesk/latin-500.css'
import '@fontsource/hanken-grotesk/latin-600.css'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
