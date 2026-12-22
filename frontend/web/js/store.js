// Estado de la sesión: modelo, opciones de cálculo y resultados. Las vistas se suscriben a los cambios.
const listeners = new Map();

export const store = {
  points: [],          // apoyos: { x, y, Pu, disabled }
  layers: [],          // estratos (mismos campos que el backend)
  soil: { Df: 1.5, Nf: 9999, gamma_water: 9.81, q_mode: "calc" },
  dirty: false,        // hay cambios del modelo sin aplicar
  selected: null,      // { kind: "support" | "layer", index }
  treeList: "supports", // lista visible del árbol: "supports" | "layers"
  view: "3d",          // "3d" | "plan" | "front"
  tab: "model",        // pestaña de la cinta
  resultView: "capacity",
  sub: { settlement: "elastic", group: "elastic", differential: "simple" },  // modo de cada análisis
  footingSel: [],      // node_id de las zapatas marcadas en la tabla de capacidad
  waterLast: 2,        // última profundidad del nivel freático (para volver a marcarlo)
  dfGlobal: true,      // true: todas las zapatas usan el Df global; false: Df propio por zapata
  message: { text: "Ready.", error: false },
  pending: 0,          // peticiones al servidor en curso (bloquea los botones de cálculo)
  options: {
    method: "Meyerhof", fs: 3, condition: "drained", redimension: true,
    location: "centro", criterion: "clasico", threshold: 0.1, nB: 5, maxH: 3,
    preset: "marcos", inverse: 500, zMax: 8, resolution: 120
  },
  results: {
    capacity: null,
    settlement: { elastic: null, consolidation: null },
    group: { elastic: null, consolidation: null },
    differential: { simple: null, grupo: null },
    bulb: null
  }
};

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(fn);
}

export function emit(event) {
  (listeners.get(event) || []).forEach(fn => fn());
}

// Mensaje de la barra de estado. En errores: detail explica la causa y fix cómo resolverlo.
export function say(text, error = false, { detail = "", fix = "" } = {}) {
  store.message = { text, error, detail, fix };
  emit("message");
}

// Muestra un error recibido (ver ApiError en api.js) con su explicación y solución.
export function reportError(error) {
  say(error.message, true, { detail: error.detail, fix: error.fix });
}
