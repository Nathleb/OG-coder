// Notebook (PRJ-4): every G-code or SVG export, with its settings, a note on how the plot
// came out and a photo of it.
import { useState } from 'react'
import { notebook, type NotebookEntry } from './api'
import { duration } from './geometry'

const SHOWN = 5 // entries listed before "show all"

function Entry(props: {
  entry: NotebookEntry
  onChange: (e: NotebookEntry) => void
  onRemove: () => void
  onApply: () => void
  onError: (msg: string) => void
}) {
  const { entry } = props
  const [note, setNote] = useState(entry.note)
  const date = new Date(entry.date).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
  const run = (p: Promise<NotebookEntry>) => p.then(props.onChange).catch((e: Error) => props.onError(e.message))
  return (
    <div className="notebook-entry">
      <div className="row">
        {entry.thumbnail && <img src={notebook.fileUrl(entry, 'thumbnail')} alt="" className="notebook-thumb" />}
        <div>
          <strong>{entry.document}</strong>
          <div className="muted">
            {date} · {entry.format === 'gcode' ? 'G-code' : 'SVG'} · {entry.traces} tracés · {duration(entry.duration)}
          </div>
        </div>
      </div>
      <textarea
        value={note}
        placeholder="Note sur le rendu : stylo, papier, ce qui a marché ou non…"
        onChange={(e) => setNote(e.target.value)}
        onBlur={() => note !== entry.note && run(notebook.setNote(entry.id, note))}
        rows={2}
      />
      <div className="row">
        {entry.photo && (
          <a href={notebook.fileUrl(entry, 'photo')} target="_blank" rel="noreferrer">
            Photo
          </a>
        )}
        <label className="button">
          {entry.photo ? 'Changer la photo' : 'Joindre une photo'}
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) run(notebook.setPhoto(entry.id, file))
              e.target.value = ''
            }}
          />
        </label>
        <button onClick={props.onApply} title="Applique les réglages de cet export au document ouvert">
          Reprendre les réglages
        </button>
        <button className="danger" onClick={props.onRemove} title="Supprimer cette entrée du carnet">
          ✕
        </button>
      </div>
    </div>
  )
}

export function NotebookPanel(props: {
  entries: NotebookEntry[]
  onEntries: (entries: NotebookEntry[]) => void
  onApply: (entry: NotebookEntry) => void
  onError: (msg: string) => void
}) {
  const [all, setAll] = useState(false)
  const { entries } = props
  const shown = all ? entries : entries.slice(0, SHOWN)
  return (
    <>
      {!entries.length && <p className="muted small">Chaque export G-code ou SVG s'inscrit ici avec ses réglages.</p>}
      {shown.map((entry) => (
        <Entry
          key={entry.id}
          entry={entry}
          onChange={(e) => props.onEntries(entries.map((x) => (x.id === e.id ? e : x)))}
          onRemove={() => {
            if (!confirm('Supprimer cette entrée du carnet ?')) return
            notebook
              .remove(entry.id)
              .then(props.onEntries)
              .catch((e: Error) => props.onError(e.message))
          }}
          onApply={() => props.onApply(entry)}
          onError={props.onError}
        />
      ))}
      {entries.length > SHOWN && (
        <button onClick={() => setAll((v) => !v)}>{all ? 'Réduire' : `Tout afficher (${entries.length})`}</button>
      )}
      <p className="help">
        Chaque export y est inscrit avec ses réglages et un aperçu ; ajoutez une note et une photo du tracé.
        « Reprendre les réglages » les applique au document ouvert.
      </p>
    </>
  )
}
