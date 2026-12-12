// Default settings of a technique and of a new layer.
import type { GeneratorChoice, GeneratorSpec, LayerSettings } from './api'

export function defaults(spec: GeneratorSpec): GeneratorChoice {
  return { id: spec.id, params: Object.fromEntries(spec.params.map((p) => [p.name, p.default])) }
}

export function newLayer(index: number, spec: GeneratorSpec | undefined): LayerSettings {
  return {
    name: `Calque ${index}`,
    darker_than: 100,
    lighter_than: 0,
    generators: spec ? [defaults(spec)] : [],
  }
}
