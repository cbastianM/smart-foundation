// Modelo: apoyos, cargas, estratos y nivel freático. Se edita aquí y se aplica al servidor.
import { request } from "./api.js";
import { emit, reportError, say, store } from "./store.js";

const MAX_SUPPORTS = 400;

function emptyResults() {
  store.results.capacity = null;
  store.results.settlement = { elastic: null, consolidation: null };
  store.results.group = { elastic: null, consolidation: null };
  store.results.differential = { simple: null, grupo: null };
  store.results.bulb = null;
}

// Apoyo de la sesión a partir de un nodo del servidor. own_Df: Df propio, o null si usa el global.
// name: nombre propio, o null si usa el automático. label: el nombre que se muestra.
function pointFromNode(n) {
  return { id: n.id, x: Number(n.x), y: Number(n.y), Pu: Number(n.Pu) || 0, disabled: Boolean(n.disabled), own_Df: n.own_Df ?? null, name: n.custom_name ?? null, label: n.name || n.id };
}

const MAX_NAME = 20;

// Nombre de un apoyo. Uno nuevo y sin nombre aún no lo tiene: lo recibe al calcular.
export const supportName = index => store.points[index]?.name ?? store.points[index]?.label ?? `in row ${index + 1}`;

// Nombre de una zapata a partir de su id. El de una combinada ("A1+A2") une los de sus miembros.
export function footingName(nodeId, results = store.results) {
  const footing = results?.capacity?.footings?.find(f => f.node_id === nodeId);
  if (footing?.name) return footing.name;
  return String(nodeId).split("+").map(id => store.points.find(p => p.id === id)?.label ?? id).join("+");
}

// Cambia el nombre en los resultados en pantalla y en las pestañas ya abiertas.
// Los nombres no se repiten, así que se reemplaza el anterior por el nuevo.
function renameInResults(before, after) {
  const swap = text => String(text).split("+").map(part => (part === before ? after : part)).join("+");
  const sets = [store.results, ...(store.viewTabs || []).map(tab => tab.results)].filter(Boolean);
  sets.forEach(r => {
    [r.capacity?.footings, r.settlement?.elastic?.results, r.settlement?.consolidation?.results,
      r.group?.elastic?.results, r.group?.consolidation?.results, r.bulb?.footings]
      .forEach(list => list?.forEach(item => { if (item.name) item.name = swap(item.name); }));
  });
  (store.viewTabs || []).forEach(tab => {
    if (tab.key === "bulb" && tab.label.endsWith(`· ${before}`)) tab.label = tab.label.slice(0, -before.length) + after;
  });
}

// Cambia el nombre de un apoyo y de su zapata. Vacío = vuelve al automático. No borra resultados.
export async function renameSupport(index, text) {
  const point = store.points[index];
  if (!point) return false;
  let name = String(text).trim() || null;
  if (name === point.id) name = null;
  if (name === (point.name ?? null)) return true;
  const reject = (title, detail, fix) => { say(title, true, { detail, fix }); return false; };
  if (name && (name.length > MAX_NAME || name.includes("+") || name.startsWith("="))) {
    return reject(`The name "${name}" cannot be used`,
      `A footing name can have up to ${MAX_NAME} characters. The sign + is reserved for combined footings (for example A1+A2), and a name cannot start with =.`,
      "Type a shorter name without those signs, or leave it empty to use the automatic one.");
  }
  const wanted = (name ?? point.id)?.toLowerCase();
  const other = store.points.findIndex((p, i) => i !== index && wanted && (p.name ?? p.label)?.toLowerCase() === wanted);
  if (other >= 0) {
    return reject(`The name "${name ?? point.id}" is already used`,
      "Two supports with the same name could not be told apart in the results.",
      "Type a different name, or rename the other support first.");
  }
  const before = point.label;
  if (point.id && !store.dirty) {
    try {
      const grid = await request(`/grid/nodes/${encodeURIComponent(point.id)}/name`, { method: "PUT", body: JSON.stringify({ name }) });
      grid.nodes.forEach(node => {
        const p = store.points.find(item => item.id === node.id);
        if (!p) return;
        if (p.label !== node.name) renameInResults(p.label, node.name);
        p.name = node.custom_name ?? null;
        p.label = node.name;
      });
    } catch (error) {
      reportError(error);
      return false;
    }
    say(`${before} is now ${point.label}.`);
  } else {
    // Hay cambios sin aplicar (o el apoyo es nuevo): el nombre viaja con el modelo en el próximo cálculo.
    point.name = name;
    point.label = name ?? point.id;
    if (before && point.label) renameInResults(before, point.label);
    store.dirty = true;
    say("Name changed. It is saved with the next calculation.");
  }
  emit("tabs");
  emit("results");
  return true;
}

// Trae el proyecto que tiene el servidor a la sesión.
export async function loadModel() {
  const ws = await request("/workspace");
  const nodes = ws.grid?.nodes || [];
  store.points = nodes.length
    ? nodes.map(pointFromNode)
    : [{ x: 0, y: 0, Pu: 800, disabled: false, own_Df: null }];
  // Si algún apoyo tiene Df propio, la casilla Global Df no puede quedar marcada.
  if (store.points.some(point => point.own_Df != null)) store.dfGlobal = false;
  setSoil(ws.soil);
  // Resultados guardados en el servidor: se muestran solo desde su pestaña (ver views.js).
  store.savedResults = {
    capacity: ws.capacity?.footings?.length ? ws.capacity : null,
    settlement: { elastic: ws.settlements?.elastic || null, consolidation: ws.settlements?.consolidation || null },
    group: { elastic: ws.group_analysis?.elastic || null, consolidation: ws.group_analysis?.consolidation || null },
    differential: { simple: ws.differential?.simple || null, grupo: ws.differential?.grupo || null },
    bulb: null,
  };
  // En la pestaña Model no hay resultados; con una pestaña de resultado activa se conserva su copia.
  if (!store.activeTab || store.activeTab === "model") emptyResults();
  // Sin apoyos en el servidor, el apoyo de partida solo existe en pantalla: hay que enviarlo antes de calcular.
  store.dirty = nodes.length === 0;
  // Al volver a la ventana se recarga el modelo: la fila seleccionada se conserva si sigue existiendo.
  const sel = store.selected;
  if (sel && !(sel.kind === "support" ? store.points : store.layers)[sel.index]) store.selected = null;
  emit("model");
}

export function setSoil(soil) {
  if (!soil) return;
  store.layers = (soil.layers?.length ? soil.layers : [defaultLayer(0)]).map(l => ({ ...l }));
  store.soil = { Df: soil.Df, Nf: soil.Nf, gamma_water: soil.gamma_water, q_mode: soil.q_mode };
}

// Nombres de estratos como A, B, C…: el primero libre según los que ya existen.
export function nextLayerName() {
  const used = new Set(store.layers.map(l => l.name));
  for (let i = 0; i < 26; i++) {
    const name = String.fromCharCode(65 + i);
    if (!used.has(name)) return name;
  }
  return "L" + (store.layers.length + 1);
}

export function defaultLayer(index, above = null) {
  const top = above ? Number(above.z_bot) : 0;
  return {
    name: nextLayerName(), soil_type: "Arena", uscs_code: "",
    z_top: top, z_bot: top + 3, gamma: 18, gamma_sat: 20, phi: 30, c: 0,
    E: 20000, nu: 0.3, Cc: 0.1, Cs: 0.02, e0: 0.7, OCR_val: 1, cv: null, phi_u: null, cu: null
  };
}

// Aplica apoyos y estratos al servidor. El servidor borra los resultados anteriores.
export async function applyModel() {
  const p = store.points;
  const reject = (title, detail, fix) => { say(title, true, { detail, fix }); return false; };
  const noPosition = p.findIndex(s => !Number.isFinite(s.x) || !Number.isFinite(s.y));
  if (noPosition >= 0) {
    return reject(`Support ${supportName(noPosition)} has no valid position`, "Every support needs a number in X and in Y, in metres.",
      "Complete X and Y in the Supports table.");
  }
  const badLoad = p.findIndex(s => !Number.isFinite(s.Pu) || s.Pu < 0);
  if (badLoad >= 0) {
    return reject(`Support ${supportName(badLoad)} has an invalid load`, `P = ${p[badLoad].Pu} kN. The service load must be zero or positive (downwards).`,
      "Enter the load in kN in the P column of the Supports table.");
  }
  const keys = p.map(s => s.x.toFixed(6) + "," + s.y.toFixed(6));
  const second = keys.findIndex((key, i) => keys.indexOf(key) !== i);
  if (second >= 0) {
    const first = keys.indexOf(keys[second]);
    return reject("Two supports share the same position",
      `Supports ${supportName(first)} and ${supportName(second)} are both at X = ${p[second].x.toFixed(2)} m, Y = ${p[second].y.toFixed(2)} m. Each footing needs its own location.`,
      "Change X or Y of one of them in the Supports table, or delete it.");
  }
  say("Applying model…");
  try {
    const grid = await request("/grid/coordinates", {
      method: "POST",
      body: JSON.stringify({ mode: p.length === 1 ? "single" : "group", points: p.map(s => ({ x: s.x, y: s.y, Pu: s.Pu, disabled: s.disabled, own_Df: s.own_Df ?? null, name: s.name ?? null, previous_id: s.id ?? null })) })
    });
    // El servidor ya tiene la nueva grilla: los apoyos toman sus ids aunque falle el suelo,
    // porque el próximo envío los usa para conservar las zapatas combinadas.
    grid.nodes.forEach(node => {
      const point = p.find(s => Math.abs(s.x - node.x) < 1e-5 && Math.abs(s.y - node.y) < 1e-5);
      if (point) { point.id = node.id; point.label = node.name; }
    });
    const soil = await request("/soil/profile", {
      method: "PUT",
      body: JSON.stringify({ layers: store.layers, Df: Number(store.soil.Df), Nf: Number(store.soil.Nf), gamma_water: Number(store.soil.gamma_water), q_mode: store.soil.q_mode })
    });
    store.points = grid.nodes.map(pointFromNode);
    setSoil(soil);
    emptyResults();
    store.dirty = false;
    say("Model applied. Run the analyses again to update the results.");
    emit("model");
    emit("results");
    return true;
  } catch (error) {
    reportError(error);
    return false;
  }
}

function markDirty() {
  store.dirty = true;
  emit("model");
}

function tooManySupports() {
  say(`The model already has ${MAX_SUPPORTS} supports`, true, {
    detail: `A project can contain up to ${MAX_SUPPORTS} supports.`,
    fix: "Delete supports you do not need, or split the structure into several projects.",
  });
}

export function addSupport(x, y) {
  if (store.points.length >= MAX_SUPPORTS) { tooManySupports(); return; }
  store.points.push({ x, y, Pu: 800, disabled: false });
  store.selected = { kind: "support", index: store.points.length - 1 };
  markDirty();
  say(`Support added at X ${x.toFixed(2)} m, Y ${y.toFixed(2)} m. Applied on the next calculation.`);
}

export function deleteSelected() {
  if (store.selected?.kind !== "support") return say("No support is selected", true, { fix: "Click a row in the Supports table and press Delete support." });
  if (store.points.length === 1) return say("The last support cannot be deleted", true, { detail: "A model needs at least one support.", fix: "Edit its values, or add another support before deleting this one." });
  store.points.splice(store.selected.index, 1);
  store.selected = null;
  markDirty();
  say("Support deleted. Applied on the next calculation.");
}

// Añade una zapata junto a la última, con carga por defecto, y la deja seleccionada para editarla.
export function addSupportNext() {
  if (store.points.length >= MAX_SUPPORTS) { tooManySupports(); return; }
  const last = store.points[store.points.length - 1] || { x: 0, y: 0 };
  addSupport(Number(last.x) + 4.5, Number(last.y));
}

export function gridTwoByTwo() {
  store.points = [[0, 0], [4.5, 0], [0, 4.5], [4.5, 4.5]].map(([x, y]) => ({ x, y, Pu: 800, disabled: false }));
  store.selected = null;
  markDirty();
  say("Grid created: four supports 4.5 m apart. Applied on the next calculation.");
}

export function addLayer() {
  const last = store.layers[store.layers.length - 1];
  store.layers.push(defaultLayer(store.layers.length, last));
  store.selected = { kind: "layer", index: store.layers.length - 1 };
  markDirty();
  say("Layer added. Set its depths and apply the model.");
}

export function deleteLayer() {
  if (store.selected?.kind !== "layer") return say("No soil layer is selected", true, { fix: "Click a row in the Soil layers table and press Delete layer." });
  if (store.layers.length === 1) return say("The last soil layer cannot be deleted", true, { detail: "The profile needs at least one layer.", fix: "Edit its values, or add another layer before deleting this one." });
  store.layers.splice(store.selected.index, 1);
  store.selected = null;
  markDirty();
  say("Layer deleted. Applied on the next calculation.");
}
