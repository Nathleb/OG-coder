// Default settings of a technique and of a new layer.
import type { GeneratorChoice, GeneratorSpec, LayerSettings } from './api'
import { LAYER_COLORS } from './geometry'

export function defaults(spec: GeneratorSpec): GeneratorChoice {
  return { id: spec.id, params: Object.fromEntries(spec.params.map((p) => [p.name, p.default])) }
}

export function newLayer(index: number, spec: GeneratorSpec | undefined): LayerSettings {
  return {
    name: `Calque ${index}`,
    darker_than: 100,
    lighter_than: 0,
    generators: spec ? [defaults(spec)] : [],
    pen: { color: LAYER_COLORS[(index - 1) % LAYER_COLORS.length] }, // the colour follows the layer
  }
}
