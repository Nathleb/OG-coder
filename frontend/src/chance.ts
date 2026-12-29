// Chance setting by setting: a value drawn anywhere in a setting's range, by the dice of one
// setting or of a whole block (an effect, a technique, a modifier), and the locks that keep
// settings from chance. A lock changes nothing that is drawn.
import type { ParamSpec, ParamValue } from './api'

/** Settings that place what is drawn rather than shape it: the dice of a block leaves them
 * (a fractal's centre and zoom, drawn anywhere, would look at nothing). Their own dice
 * draws them all the same. */
const FRAMING = new Set(['margin', 'field', 'zoom', 'x', 'y', 'c_re', 'c_im'])

function decimals(step: number): number {
  const text = String(step)
  return text.includes('.') ? text.length - text.indexOf('.') - 1 : 0
}

/** Whether a setting acts, given the others: one surface of an effect has settings that
 * another does not. */
export function acts(p: ParamSpec, values: Record<string, ParamValue>, all: ParamSpec[]): boolean {
  return Object.entries(p.when ?? {}).every(([name, wanted]) =>
    wanted.includes(Number(values[name] ?? all.find((q) => q.name === name)?.default)),
  )
}

/** A value of the setting drawn anywhere between its min and max, on its step; undefined
 * for a text, which chance leaves alone. */
export function drawValue(p: ParamSpec): ParamValue | undefined {
  if (p.type === 'text') return undefined
  if (p.type === 'bool') return Math.random() < 0.5
  if (p.choices?.length) {
    const first = p.min ?? 1
    return first + Math.floor(Math.random() * p.choices.length)
  }
  const near = Math.abs(Number(p.default)) || 1 // an open end: as far again as the default
  const min = p.min ?? Number(p.default) - 2 * near
  const max = p.max ?? Number(p.default) + 2 * near
  const step = p.step ?? (p.type === 'int' ? 1 : 0.01)
  const steps = Math.floor((max - min) / step + 1e-9)
  const value = Math.min(max, min + Math.floor(Math.random() * (steps + 1)) * step)
  return p.type === 'int' ? Math.round(value) : Number(value.toFixed(Math.max(decimals(step), 2)))
}

/** New values for every setting of a block that is not locked, a text or a framing. */
export function drawAll(
  params: ParamSpec[],
  locks: string[] = [],
  values: Record<string, ParamValue> = {},
): Record<string, ParamValue> {
  const drawn: Record<string, ParamValue> = {}
  for (const p of params) {
    if (locks.includes(p.name) || FRAMING.has(p.name)) continue
    if (!acts(p, { ...values, ...drawn }, params)) continue // of what was just drawn
    const v = drawValue(p)
    if (v !== undefined) drawn[p.name] = v
  }
  return drawn
}

/** Drawn values without those of the locked settings. */
export function unlocked(drawn: Record<string, ParamValue>, locks: string[] = []): Record<string, ParamValue> {
  return Object.fromEntries(Object.entries(drawn).filter(([name]) => !locks.includes(name)))
}

/** The locks with this setting's turned over. */
export function toggled(locks: string[] = [], name: string): string[] {
  return locks.includes(name) ? locks.filter((n) => n !== name) : [...locks, name]
}

/** What the server computes from: the settings without the locks, so that locking a
 * setting or a couche computes nothing again. */
export function withoutLocks(key: string, value: unknown): unknown {
  return key === 'locks' || key === 'locked' ? undefined : value
}
