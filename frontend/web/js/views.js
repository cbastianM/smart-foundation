// Pestañas de vista: la pestaña "Model" del modelo original y una pestaña por cada resultado calculado.
// Cada pestaña guarda una copia de los resultados de ese momento, para volver a verlos al activarla.
import { emit, store } from "./store.js";

const MODEL_TAB = "model";
let seq = 0;

export function emptyResults() {
  return {
    capacity: null,
    settlement: { elastic: null, consolidation: null },
    group: { elastic: null, consolidation: null },
    differential: { simple: null, grupo: null },
    bulb: null,
  };
}

export function initViewTabs() {
  store.viewTabs = [{ id: MODEL_TAB, label: "Model", closable: false }];
  store.activeTab = MODEL_TAB;
}

// Al cargar la página, el servidor puede tener resultados de una sesión anterior.
// Se abren en su propia pestaña, para que nunca aparezcan dentro de "Model".
export function adoptSavedResults() {
  const saved = store.savedResults;
  if (!saved?.capacity) return;
  store.results = structuredClone(saved);
  openResultTab("capacity", "Bearing capacity · saved");
  emit("results");
}

// Muestra los resultados actuales en la pestaña de su tipo (key). Si ya existe una pestaña de ese
// tipo, se actualiza; no se crea otra. Así hay una sola pestaña por tipo de resultado.
export function openResultTab(key, label) {
  const snapshot = {
    resultView: store.resultView,
    sub: { ...store.sub },
    results: structuredClone(store.results),
  };
  let tab = store.viewTabs.find(t => t.key === key);
  if (tab) {
    Object.assign(tab, { label, ...snapshot });
  } else {
    tab = { id: `r${++seq}`, key, label, closable: true, ...snapshot };
    store.viewTabs.push(tab);
  }
  store.activeTab = tab.id;
  emit("tabs");
}

// Activa una pestaña: el modelo sin resultados, o el resultado guardado en ella.
export function activateTab(id) {
  const tab = store.viewTabs.find(t => t.id === id);
  if (!tab || store.activeTab === id) return;
  if (id === MODEL_TAB) {
    store.results = emptyResults();
  } else {
    store.results = structuredClone(tab.results);
    store.resultView = tab.resultView;
    store.sub = { ...tab.sub };
  }
  store.activeTab = id;
  emit("tabs");
  emit("results");
}

// Cierra una pestaña de resultado. Si era la activa, se activa la anterior.
export function closeTab(id) {
  const index = store.viewTabs.findIndex(t => t.id === id);
  if (index < 0 || !store.viewTabs[index].closable) return;
  store.viewTabs.splice(index, 1);
  if (store.activeTab === id) {
    store.activeTab = null;
    activateTab(store.viewTabs[Math.max(0, index - 1)].id);
  } else {
    emit("tabs");
  }
}

// Al abrir o crear un proyecto se conservan solo la pestaña del modelo.
export function resetResultTabs() {
  store.viewTabs = store.viewTabs.filter(t => t.id === MODEL_TAB);
  if (store.activeTab !== MODEL_TAB) {
    store.activeTab = null;
    activateTab(MODEL_TAB);
  } else {
    emit("tabs");
  }
}
