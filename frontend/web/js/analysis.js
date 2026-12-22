// Análisis: cada botón calcula en el servidor y guarda el resultado en la sesión.
import { request } from "./api.js";
import { applyModel, footingName } from "./model.js";
import { emit, reportError, say, store } from "./store.js";
import { openResultTab } from "./views.js";

const footings = () => store.results.capacity?.footings || [];

// Antes de calcular, el modelo del panel debe estar aplicado en el servidor.
async function ready() {
  if (!store.dirty) return true;
  return applyModel();
}

function settingsPayload() {
  const o = store.options;
  return {
    location: o.location, elastic_overburden_mode: "efectivo", threshold: Number(o.threshold),
    criterio: o.criterion, nB: Number(o.nB), max_H: Number(o.maxH)
  };
}

function invalidateAfterCapacity() {
  store.results.settlement = { elastic: null, consolidation: null };
  store.results.group = { elastic: null, consolidation: null };
  store.results.differential = { simple: null, grupo: null };
  store.results.bulb = null;
}

export async function runCapacity() {
  if (!(await ready())) return null;
  const o = store.options;
  const payload = {
    found_type: "Zapata aislada cuadrada", LB_ratio: 1, FS: Number(o.fs), hz: 0.5,
    bearing_method: o.method, analysis_mode: o.condition, redimensionar: Boolean(o.redimension)
  };
  say(`Bearing capacity (${o.method}) …`);
  try {
    store.results.capacity = await request("/capacity/calculate", { method: "POST", body: JSON.stringify(payload) });
    invalidateAfterCapacity();
    store.resultView = "capacity";
    const included = store.results.capacity.included || [];
    say(`Bearing capacity calculated for ${footings().length} footings.` +
      (included.length ? ` Now part of a combined footing because it covers them: ${included.join(", ")}.` : ""));
    openResultTab("capacity", `Bearing capacity · ${o.method}`);
    emit("results");
    return store.results.capacity;
  } catch (error) {
    reportError(error);
    return null;
  }
}

async function ensureFootings() {
  if (footings().length) return true;
  return Boolean(await runCapacity());
}

export async function runSettlement(mode) {
  if (!(await ensureFootings())) return null;
  say(`${mode === "elastic" ? "Elastic" : "Consolidation"} settlement …`);
  try {
    store.results.settlement[mode] = await request(mode === "elastic" ? "/settlement/elastic" : "/settlement/consolidation", { method: "POST", body: JSON.stringify(settingsPayload()) });
    store.results.differential.simple = null;
    store.resultView = "settlement";
    say(`${mode === "elastic" ? "Elastic" : "Consolidation"} settlement calculated.`);
    openResultTab(`settlement-${mode}`, `Settlement · ${mode}`);
    emit("results");
    return store.results.settlement[mode];
  } catch (error) {
    reportError(error);
    return null;
  }
}

export async function runGroup(mode) {
  if (!(await ensureFootings())) return null;
  if (footings().length < 2) {
    say("The group analysis needs at least two footings", true, {
      detail: `The last capacity calculation has ${footings().length} footing. A single footing has no neighbour that adds settlement.`,
      fix: "Add another support with a load (or separate a combined footing) and calculate capacity again.",
    });
    return null;
  }
  say(`Group ${mode} …`);
  try {
    store.results.group[mode] = await request(mode === "elastic" ? "/group/elastic" : "/group/consolidation", { method: "POST", body: JSON.stringify(settingsPayload()) });
    if (mode === "consolidation") store.results.differential.grupo = null;
    store.resultView = "group";
    say(`Group ${mode} calculated.`);
    openResultTab(`group-${mode}`, `Group · ${mode}`);
    emit("results");
    return store.results.group[mode];
  } catch (error) {
    reportError(error);
    return null;
  }
}

export async function runDifferential(mode = "simple") {
  if (!(await ensureFootings())) return null;
  // El servidor comprueba qué asentamientos faltan y lo explica.
  say("Differential settlement …");
  try {
    store.results.differential[mode === "simple" ? "simple" : "grupo"] = await request("/differential/calculate", {
      method: "POST", body: JSON.stringify({ mode, preset: store.options.preset, inverse: Number(store.options.inverse) })
    });
    store.resultView = "differential";
    say("Differential settlement calculated.");
    openResultTab(`differential-${mode}`, `Differential · ${mode}`);
    emit("results");
    return store.results.differential[mode === "simple" ? "simple" : "grupo"];
  } catch (error) {
    reportError(error);
    return null;
  }
}

// Presión bajo la zapata seleccionada (o la primera).
export async function runBulb(nodeId = null) {
  if (!(await ensureFootings())) return null;
  const id = nodeId || footings()[0].node_id;
  say("Pressure bulb …");
  try {
    store.results.bulb = await request("/bulbs/calculate", {
      method: "POST",
      body: JSON.stringify({ node_id: id, combined: false, section_direction: "auto", z_max: Number(store.options.zMax), threshold: Number(store.options.threshold), nx_mesh: Number(store.options.resolution), nz_mesh: Number(store.options.resolution), nx_zap: 40, ny_zap: 40 })
    });
    store.resultView = "bulb";
    say(`Pressure bulb for ${footingName(id)} calculated.`);
    openResultTab("bulb", `Pressure bulb · ${footingName(id)}`);
    emit("results");
    return store.results.bulb;
  } catch (error) {
    reportError(error);
    return null;
  }
}

// Zapatas combinadas: el servidor une (o separa) las zapatas y recalcula la capacidad.
async function changeFootings(path, nodeIds, doneText) {
  if (!(await ready())) return null;
  try {
    store.results.capacity = await request(path, { method: "POST", body: JSON.stringify({ node_ids: nodeIds }) });
    invalidateAfterCapacity();
    store.footingSel = [];
    store.resultView = "capacity";
    say(typeof doneText === "function" ? doneText() : doneText);
    openResultTab("capacity", path.endsWith("combine") ? "Bearing capacity · combined" : "Bearing capacity · separated");
    emit("results");
    return store.results.capacity;
  } catch (error) {
    reportError(error);
    return null;
  }
}

function invalidDf(nodeId, df) {
  say(`Invalid foundation depth for footing ${footingName(nodeId)}`, true, {
    detail: `Df must be a depth greater than 0 m below the ground surface (received ${df}).`,
    fix: "Type a positive value in metres, for example 1.50.",
  });
}

// Df propio de una zapata: el servidor la recalcula con ese Df y lo recuerda en los cálculos siguientes.
// manual = true: Df propio de la zapata. manual = false: vuelve al Df global.
export async function setFootingDf(nodeId, df, manual = true) {
  const f = footings().find(x => x.node_id === nodeId);
  if (!f) return null;
  if (!(df > 0)) { invalidDf(nodeId, df); return null; }
  if (!(await ready())) return null;
  try {
    store.results.capacity = await request(`/capacity/footings/${encodeURIComponent(nodeId)}`, {
      method: "PATCH", body: JSON.stringify({ B: Number(f.B), L: Number(f.L), Df: df, manual })
    });
    invalidateAfterCapacity();
    store.resultView = "capacity";
    say(manual
      ? `${footingName(nodeId)} uses its own Df of ${df.toFixed(2)} m. Capacity recalculated.`
      : `${footingName(nodeId)} uses the global Df. Capacity recalculated.`);
    openResultTab("capacity", `Bearing capacity · ${store.options.method}`);
    emit("results");
    return store.results.capacity;
  } catch (error) {
    reportError(error);
    return null;
  }
}

// Df de un apoyo. El valor se guarda en el apoyo y viaja con el modelo, para que no se pierda al editarlo.
// Con resultados recalcula su zapata; sin resultados, o con cambios sin aplicar, rige en el próximo cálculo.
export async function setNodeDf(nodeId, df, manual = true) {
  if (manual && !(df > 0)) { invalidDf(nodeId, df); emit("results"); return null; }
  const point = store.points.find(p => p.id === nodeId);
  const previous = point?.own_Df ?? null;
  if (point) point.own_Df = manual ? df : null;
  const done = manual ? `${footingName(nodeId)} uses its own Df of ${df.toFixed(2)} m.` : `${footingName(nodeId)} uses the global Df.`;
  if (store.dirty) {
    say(`${done} Applied on the next calculation.`);
    emit("results");
    return true;
  }
  let saved;
  if (footings().some(f => f.node_id === nodeId)) {
    saved = await setFootingDf(nodeId, df, manual);
  } else {
    try {
      await request(`/capacity/footing-df/${encodeURIComponent(nodeId)}`, {
        method: "PUT", body: JSON.stringify({ Df: manual ? df : null, manual })
      });
      say(done);
      saved = true;
    } catch (error) {
      reportError(error);
      saved = null;
    }
  }
  // Si el servidor no lo aceptó, la pantalla vuelve al valor anterior.
  if (!saved && point) point.own_Df = previous;
  emit("results");
  return saved;
}

// Aviso tras combinar: nombra las zapatas intermedias que el servidor sumó a las marcadas.
function combinedText(selected) {
  const chosen = new Set(selected.flatMap(id => id.split("+")));
  const group = footings().find(f => f.node_id.split("+").some(id => chosen.has(id)));
  const extra = (group?.node_id.split("+") || []).filter(id => !chosen.has(id)).map(id => footingName(id, null));
  if (!extra.length) return "Footings combined. Capacity recalculated.";
  return `Footings combined into ${group.name}. Also included because the combined footing covers them: ${extra.join(", ")}.`;
}

export function combineFootings(nodeIds) {
  if (nodeIds.length < 2) {
    say("Select at least two footings to combine", true, {
      detail: `${nodeIds.length} footing is ticked, and a combined footing joins two or more.`,
      fix: "Tick two or more footings in the Capacity table and press Combine selected.",
    });
    return Promise.resolve(null);
  }
  const selected = [...nodeIds];
  return changeFootings("/capacity/combine", selected, () => combinedText(selected));
}

export function separateFootings(nodeIds) {
  if (!nodeIds.length) {
    say("No footing is selected to separate", true, {
      detail: "Only combined footings (their name contains +) can be separated.",
      fix: "Tick a combined footing, for example A1+A2, and press Separate.",
    });
    return Promise.resolve(null);
  }
  return changeFootings("/capacity/separate", nodeIds, "Footings separated. Capacity recalculated.");
}

// Calcula todo lo que se puede, en orden.
export async function runAll() {
  if (!(await runCapacity())) return;
  // Cada fallo se anota para mostrarlo al final; los mensajes siguientes no lo ocultan.
  const problems = [];
  const skipped = [];
  const step = async (name, task) => {
    const result = await task();
    if (!result) problems.push({ name, ...store.message });
    return result;
  };
  const elastic = await step("Elastic settlement", () => runSettlement("elastic"));
  const consolidation = await step("Consolidation", () => runSettlement("consolidation"));
  if (footings().length >= 2) {
    await step("Group elastic", () => runGroup("elastic"));
    // Los análisis que dependen de uno que falló no se intentan: darían el mismo error.
    const groupConsolidation = consolidation ? await step("Group consolidation", () => runGroup("consolidation")) : null;
    if (!consolidation) skipped.push("group consolidation");
    if (elastic && consolidation) await step("Individual differential", () => runDifferential("simple"));
    else skipped.push("individual differential");
    if (groupConsolidation) await step("Group differential", () => runDifferential("grupo"));
    else skipped.push("group differential");
  }
  if (!problems.length) { say("All analyses are done."); return; }
  const done = skipped.length ? ` Not run because they depend on it: ${skipped.join(", ")}.` : "";
  say(`Calculate all finished, but ${problems.map(p => p.name).join(" and ")} could not be calculated`, true, {
    detail: problems.map(p => `${p.name}: ${p.text}. ${p.detail || ""}`.trim()).join(" ") + done,
    fix: [...new Set(problems.map(p => p.fix).filter(Boolean))].join(" "),
  });
}
